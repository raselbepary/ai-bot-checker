#!/usr/bin/env python3
"""
Clay Visibility Studio
-------------------
See any page the way AI crawlers fetch it (raw HTML, no JavaScript), then ask
several AI models through OpenRouter what they understand from that view.

Local:   python3 app.py            -> http://localhost:8765 (opens automatically)
Server:  see README.md / Dockerfile (HOST=0.0.0.0, APP_PASSWORD required)

Environment variables
  HOST                 Interface to listen on (default 127.0.0.1)
  PORT                 Port (default 8765)
  APP_USERNAME         Login user name (default admin)
  APP_PASSWORD         Login password. Required when HOST is not localhost.
  OPENROUTER_API_KEY   Optional server-side OpenRouter key
  ALLOW_PRIVATE_URLS   Set to 1 to allow checking private/internal addresses (off by default)
  ALLOW_NO_AUTH        Set to 1 to run on a public interface without a password (not recommended)
  DATA_DIR             Folder for saved settings (default ./data, /data in Docker)
  SESSION_DAYS         How long a login lasts (default 30)

No extra packages needed: uses only Python's standard library.
"""
import base64
import datetime
import glob
from html import escape as _he
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import gzip
import io
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import select
import shutil
import smtplib
import socketserver
import subprocess
import tempfile
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
import contextvars

_COST_CTX = contextvars.ContextVar("cost_ctx", default=None)


class _CtxExecutor(ThreadPoolExecutor):
    """Thread pool that carries the cost context (client and feature) into its worker threads."""

    def submit(self, fn, /, *args, **kwargs):
        ctx = contextvars.copy_context()
        return super().submit(ctx.run, fn, *args, **kwargs)


ThreadPoolExecutor = _CtxExecutor
from html import unescape as html_unescape
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT") or (sys.argv[1] if len(sys.argv) > 1 else 8765))
APP_USERNAME = os.environ.get("APP_USERNAME", "admin")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
ALLOW_PRIVATE = os.environ.get("ALLOW_PRIVATE_URLS", "") == "1"
ALLOW_NO_AUTH = os.environ.get("ALLOW_NO_AUTH", "") == "1"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
MAX_BODY = 5 * 1024 * 1024
DATA_DIR = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
SESSION_COOKIE = "abvc_session"
SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "30"))
_SETTINGS_LOCK = threading.Lock()
_LOGIN_FAILS = {}
TIMEOUT = 25
MAX_BYTES = 6 * 1024 * 1024
MAX_TEXT_FOR_AI = 40000

CHROME_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# id, label, robots.txt token, user agent, who uses it, checked by default
BOTS = [
    ("browser", "Browser (reference)", None, CHROME_UA, "Normal Chrome request, no JavaScript run", True),
    ("gptbot", "GPTBot", "GPTBot",
     "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.1; +https://openai.com/gptbot",
     "OpenAI training crawler", True),
    ("oai-search", "OAI-SearchBot", "OAI-SearchBot",
     "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; OAI-SearchBot/1.0; +https://openai.com/searchbot",
     "ChatGPT search index", True),
    ("chatgpt-user", "ChatGPT-User", "ChatGPT-User",
     "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; ChatGPT-User/1.0; +https://openai.com/bot",
     "ChatGPT fetching a page for a user", True),
    ("claudebot", "ClaudeBot", "ClaudeBot",
     "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)",
     "Anthropic training crawler", True),
    ("claude-search", "Claude-SearchBot", "Claude-SearchBot",
     "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-SearchBot/1.0; +Claude-SearchBot@anthropic.com)",
     "Claude search index", True),
    ("claude-user", "Claude-User", "Claude-User",
     "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-User/1.0; +Claude-User@anthropic.com)",
     "Claude fetching a page for a user", True),
    ("perplexitybot", "PerplexityBot", "PerplexityBot",
     "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)",
     "Perplexity search index", True),
    ("perplexity-user", "Perplexity-User", "Perplexity-User",
     "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Perplexity-User/1.0; +https://perplexity.ai/perplexity-user)",
     "Perplexity fetching a page for a user", False),
    ("googlebot", "Googlebot (raw HTML)", "Googlebot",
     "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
     "Google's first fetch; Google renders JS later", True),
    ("bingbot", "Bingbot", "bingbot",
     "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
     "Bing, also feeds Copilot and ChatGPT search", True),
    ("applebot", "Applebot", "Applebot",
     "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
     "Version/17.0 Safari/605.1.15 (Applebot/0.1; +http://www.apple.com/go/applebot)",
     "Siri and Apple Intelligence", False),
    ("ccbot", "CCBot", "CCBot", "CCBot/2.0 (https://commoncrawl.org/faq/)",
     "Common Crawl, used by many AI labs", False),
    ("meta", "Meta-ExternalAgent", "meta-externalagent",
     "meta-externalagent/1.1 (+https://developers.facebook.com/docs/sharing/webmasters/crawler)",
     "Meta AI crawler", False),
    ("bytespider", "Bytespider", "Bytespider",
     "Mozilla/5.0 (Linux; Android 5.0) AppleWebKit/537.36 (KHTML, like Gecko) Mobile Safari/537.36 "
     "(compatible; Bytespider; spider-feedback@bytedance.com)",
     "ByteDance crawler", False),
]
BOT_BY_ID = {b[0]: b for b in BOTS}

_UNVERIFIED_SSL = ssl._create_unverified_context()


# ---------------------------------------------------------------- safety
class BlockedURL(Exception):
    pass


def check_public_url(url):
    """Refuse URLs that resolve to private, loopback, link-local or reserved addresses."""
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https"):
        raise BlockedURL("Only http and https URLs can be checked.")
    if ALLOW_PRIVATE:
        return
    host = p.hostname
    if not host:
        raise BlockedURL("The URL has no host name.")
    try:
        infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise BlockedURL(f"Could not resolve {host}. Check the domain name.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped:
            ip = mapped
        if not ip.is_global:
            raise BlockedURL(f"{host} points to a private or reserved address ({ip}), which this tool blocks.")


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(SafeRedirect())
_OPENER_INSECURE = urllib.request.build_opener(SafeRedirect(), urllib.request.HTTPSHandler(context=_UNVERIFIED_SSL))


# ---------------------------------------------------------------- fetching
FIREFOX_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0"
REFUSED = (401, 403, 429, 503)
FIREWALL_ADVICE = "In Cloudflare, open AI Crawl Control and check that GPTBot, ClaudeBot, PerplexityBot and the Google crawlers are allowed; also check Security, Bots (Bot Fight Mode) and any WAF rules. Other hosts: ask them to allow verified AI crawlers."


_SERVER_IP = {"ip": "", "t": 0}


def server_public_ip():
    """This server's public IP address, for clients to allow in their firewall. SERVER_PUBLIC_IP overrides the lookup."""
    env = os.environ.get("SERVER_PUBLIC_IP", "").strip()
    if env:
        return env
    if _SERVER_IP["ip"] and time.time() - _SERVER_IP["t"] < 6 * 3600:
        return _SERVER_IP["ip"]
    for u in ("https://api.ipify.org", "https://ifconfig.me/ip", "https://icanhazip.com"):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "curl/8.5.0"}), timeout=5) as r:
                ip = r.read(100).decode("ascii", "ignore").strip()
            if re.fullmatch(r"[0-9a-fA-F:.]{3,45}", ip):
                _SERVER_IP.update(ip=ip, t=time.time())
                return ip
        except Exception:
            pass
    return ""


def firewall_advice():
    ip = server_public_ip()
    return FIREWALL_ADVICE + (f" To let this tool check the site, ask the owner to allow our server's IP address {ip} (Settings shows the steps)."
                              if ip else " To let this tool check the site, ask the owner to allow our server's IP address (Settings shows it).")


def _firewall_name(headers):
    """Name the firewall or CDN in front of a site from its response headers, if it is a known one."""
    h = {k.lower(): str(v).lower() for k, v in (headers or {}).items()}
    server = h.get("server", "")
    if "cloudflare" in server or "cf-ray" in h:
        return "Cloudflare"
    if "x-sucuri-id" in h or "sucuri" in server:
        return "Sucuri"
    if "akamai" in server or "x-akamai-transformed" in h:
        return "Akamai"
    if "imunify" in server or "x-imunify" in " ".join(h):
        return "Imunify360"
    if "x-iinfo" in h or "incapsula" in server:
        return "Imperva"
    return ""


def http_get(url, ua, timeout=TIMEOUT, accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"):
    """Fetch a URL. Some firewalls refuse anything that claims to be Chrome but is not a real Chrome (they check the
    connection, not just the headers), so a refused browser request is asked again as Firefox before giving up."""
    out = _http_get_once(url, ua, timeout, accept)
    if ua == CHROME_UA and out["status"] in (403, 429, 503):
        alt = _http_get_once(url, FIREFOX_UA, timeout, accept)
        if alt["status"] and alt["status"] < 400:
            alt["ua_fallback"] = "Firefox"
            return alt
    return out


def _http_get_once(url, ua, timeout=TIMEOUT, accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"):
    req = urllib.request.Request(url, headers={
        "User-Agent": ua,
        "Accept": accept,
        "Accept-Language": "en-US,en;q=0.9",
    })
    out = {"status": None, "final_url": url, "ms": None, "bytes": 0, "html": "",
           "error": None, "insecure_ssl": False, "headers": {}}
    t0 = time.time()
    resp = None
    try:
        check_public_url(url)
        try:
            resp = _OPENER.open(req, timeout=timeout)
        except urllib.error.HTTPError:
            raise
        except urllib.error.URLError as e:
            if isinstance(e.reason, ssl.SSLError) or "CERTIFICATE" in str(e.reason).upper():
                out["insecure_ssl"] = True
                resp = _OPENER_INSECURE.open(req, timeout=timeout)
            else:
                raise
    except urllib.error.HTTPError as e:
        resp = e
    except BlockedURL as e:
        out["error"] = str(e)
        out["ms"] = int((time.time() - t0) * 1000)
        return out
    except Exception as e:  # network error, timeout, DNS...
        out["error"] = f"{type(e).__name__}: {e}"
        out["ms"] = int((time.time() - t0) * 1000)
        return out

    try:
        out["status"] = resp.getcode() if hasattr(resp, "getcode") else resp.code
        out["final_url"] = resp.geturl() if hasattr(resp, "geturl") else url
        out["headers"] = {k.lower(): v for k, v in resp.headers.items()} if resp.headers else {}
        raw = resp.read(MAX_BYTES)
        if raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        out["bytes"] = len(raw)
        charset = None
        try:
            charset = resp.headers.get_content_charset()
        except Exception:
            pass
        out["html"] = raw.decode(charset or "utf-8", errors="replace")
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
    out["ms"] = int((time.time() - t0) * 1000)
    return out


# ---------------------------------------------------------------- parsing
class PageExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "head", "object", "canvas"}
    BLOCK = {"p", "div", "section", "article", "header", "footer", "nav", "main", "aside", "li", "ul", "ol",
             "h1", "h2", "h3", "h4", "h5", "h6", "tr", "table", "br", "hr", "blockquote", "pre", "figure",
             "figcaption", "form", "dt", "dd", "td", "th", "label", "button"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.parts = []
        self.title = ""
        self.in_title = False
        self.meta = {}
        self.canonical = ""
        self.headings = []
        self.cur_heading = None
        self.links = 0
        self.images = 0
        self.images_no_alt = 0

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title":
            self.in_title = True
        elif tag == "meta":
            name = (a.get("name") or a.get("property") or "").lower()
            if name in ("description", "robots", "og:title", "og:description", "og:site_name", "og:image"):
                self.meta[name] = a.get("content", "")
        elif tag == "link" and "canonical" in a.get("rel", "").lower():
            self.canonical = a.get("href", "")
        if tag in self.SKIP:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag == "a" and a.get("href"):
            self.links += 1
        if tag == "img":
            self.images += 1
            alt = a.get("alt", "").strip()
            if not alt:
                self.images_no_alt += 1
            else:
                self.parts.append(f" [image: {alt}] ")
        if tag in ("h1", "h2", "h3"):
            self.cur_heading = [tag, ""]
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag in self.SKIP:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return
        if self.cur_heading and tag == self.cur_heading[0]:
            txt = re.sub(r"\s+", " ", self.cur_heading[1]).strip()
            if txt:
                self.headings.append({"level": tag, "text": txt})
            self.cur_heading = None
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self.skip_depth:
            return
        self.parts.append(data)
        if self.cur_heading is not None:
            self.cur_heading[1] += data

    def text(self):
        raw = "".join(self.parts)
        lines = [re.sub(r"[ \t\r\f\v\u00a0]+", " ", ln).strip() for ln in raw.split("\n")]
        out, blank = [], False
        for ln in lines:
            if ln:
                out.append(ln)
                blank = False
            elif not blank and out:
                out.append("")
                blank = True
        return "\n".join(out).strip()


COUNTER_RE = re.compile(r'(<span\b[^>]*class="[^"]*\bcounter-number\b(?!-)[^"]*"[^>]*>)([^<]*)<', re.I)
TO_RE = re.compile(r'data-to-value="([^"]*)"', re.I)
FROM_RE = re.compile(r'data-from-value="([^"]*)"', re.I)

CHALLENGE_MARKERS = ("just a moment...", "cf-chl", "attention required! | cloudflare",
                     "checking your browser", "captcha", "access denied", "request unsuccessful")


def find_counters(html):
    found = []
    for m in COUNTER_RE.finditer(html):
        tag, shown = m.group(1), m.group(2).strip()
        to = TO_RE.search(tag)
        frm = FROM_RE.search(tag)
        found.append({"shown": shown, "to": to.group(1) if to else None,
                      "from": frm.group(1) if frm else None})
    return found


# ---------------------------------------------------------------- structured data
JSONLD_RE = re.compile(r'<script\b[^>]*type\s*=\s*["\']?application/ld\+json["\']?[^>]*>(.*?)</script\s*>', re.I | re.S)
MICRODATA_RE = re.compile(r'itemtype\s*=\s*["\']https?://schema\.org/([A-Za-z]+)', re.I)

LOCAL_BUSINESS_TYPES = {
    "LocalBusiness", "HVACBusiness", "Plumber", "Electrician", "RoofingContractor", "GeneralContractor",
    "HomeAndConstructionBusiness", "Locksmith", "MovingCompany", "HousePainter", "AutoRepair", "AutomotiveBusiness",
    "Dentist", "MedicalBusiness", "MedicalClinic", "Physician", "Pharmacy", "Optician", "LegalService", "Attorney",
    "Notary", "RealEstateAgent", "Restaurant", "FoodEstablishment", "CafeOrCoffeeShop", "Bakery", "BarOrPub",
    "Store", "ProfessionalService", "FinancialService", "AccountingService", "InsuranceAgency", "BankOrCreditUnion",
    "HealthAndBeautyBusiness", "BeautySalon", "HairSalon", "DaySpa", "LodgingBusiness", "Hotel",
    "SportsActivityLocation", "ExerciseGym", "EntertainmentBusiness", "EmergencyService", "ChildCare",
    "DryCleaningOrLaundry", "EmploymentAgency", "SelfStorage", "TravelAgency", "AnimalShelter", "VeterinaryCare",
}
ORG_TYPES = {
    "Organization", "Corporation", "NGO", "EducationalOrganization", "GovernmentOrganization", "MedicalOrganization",
    "NewsMediaOrganization", "OnlineBusiness", "OnlineStore", "SportsOrganization", "PerformingGroup", "Airline",
    "Consortium", "ResearchOrganization", "Cooperative", "Project",
}
ARTICLE_TYPES = {"Article", "BlogPosting", "NewsArticle", "TechArticle", "Report", "ScholarlyArticle",
                 "SocialMediaPosting", "AnalysisNewsArticle", "OpinionNewsArticle", "LiveBlogPosting"}
WEBPAGE_TYPES = {"WebPage", "AboutPage", "ContactPage", "CollectionPage", "ItemPage", "ProfilePage",
                 "SearchResultsPage", "CheckoutPage", "MedicalWebPage", "RealEstateListing", "QAPage"}

SCHEMA_RULES = {
    "Organization": {"required": ["name", "url"], "recommended": ["logo", "sameAs", "description", "contactPoint"]},
    "LocalBusiness": {"required": ["name", "address"],
                      "recommended": ["url", "telephone", "image", "openingHoursSpecification", "geo", "areaServed", "sameAs"]},
    "WebSite": {"required": ["name", "url"], "recommended": ["publisher", "inLanguage"]},
    "WebPage": {"required": ["name", "url"], "recommended": ["description", "isPartOf", "dateModified", "inLanguage"]},
    "Article": {"required": ["headline", "author", "datePublished"],
                "recommended": ["image", "dateModified", "publisher", "description"]},
    "Product": {"required": ["name", "offers"], "recommended": ["image", "description", "brand", "sku", "aggregateRating"]},
    "Service": {"required": ["name"], "recommended": ["description", "provider", "areaServed", "serviceType"]},
    "FAQPage": {"required": ["mainEntity"], "recommended": []},
    "BreadcrumbList": {"required": ["itemListElement"], "recommended": []},
    "Person": {"required": ["name"], "recommended": ["url", "jobTitle", "sameAs", "image", "worksFor"]},
    "Event": {"required": ["name", "startDate", "location"], "recommended": ["endDate", "image", "description", "offers", "organizer"]},
    "VideoObject": {"required": ["name", "thumbnailUrl", "uploadDate"], "recommended": ["description", "contentUrl", "duration"]},
    "HowTo": {"required": ["name", "step"], "recommended": ["image", "totalTime"]},
}
DATE_PROPS = ("datePublished", "dateModified", "uploadDate", "startDate", "endDate", "foundingDate")
URL_PROPS = ("url", "logo", "image", "thumbnailUrl", "contentUrl")
PLACEHOLDER_RE = re.compile(r"lorem ipsum|example\.com|\{\{|\}\}|\byour company\b|\breplace\b|\btbd\b|\bxxx+\b", re.I)


def schema_family(t):
    if t in LOCAL_BUSINESS_TYPES:
        return "LocalBusiness"
    if t in ORG_TYPES:
        return "Organization"
    if t in ARTICLE_TYPES:
        return "Article"
    if t in WEBPAGE_TYPES:
        return "WebPage"
    return t


def _types(node):
    t = node.get("@type")
    items = t if isinstance(t, list) else [t]
    out = []
    for x in items:
        if isinstance(x, str) and x.strip():
            x = re.sub(r"^(https?://schema\.org/|schema:)", "", x.strip())
            out.append(x)
    return out


def _has(node, prop):
    v = node.get(prop)
    return v not in (None, "", [], {})


def _walk(obj, fn, depth=0):
    if depth > 12:
        return
    if isinstance(obj, dict):
        fn(obj)
        for v in obj.values():
            _walk(v, fn, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _walk(v, fn, depth + 1)


def _strings(obj, depth=0):
    if depth > 12:
        return
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if not k.startswith("@"):
                yield from _strings(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v, depth + 1)


def _short_id(i):
    if not isinstance(i, str):
        return ""
    return "#" + i.split("#", 1)[1] if "#" in i else i[-40:]


def _format_address(d):
    if not isinstance(d, dict):
        return str(d)
    country = d.get("addressCountry")
    if isinstance(country, dict):
        country = country.get("name", "")
    parts = [d.get("streetAddress"), d.get("addressLocality"), d.get("addressRegion"), d.get("postalCode"), country]
    return ", ".join(str(p) for p in parts if p)


def analyze_structured(html, page_text, page_url, meta, headings, title):
    issues, items, blocks = [], [], []

    def add(level, msg, where="Page"):
        issues.append({"level": level, "msg": msg, "where": where})

    for i, m in enumerate(JSONLD_RE.finditer(html), 1):
        raw = m.group(1).strip()
        raw = re.sub(r"^\s*(<!--|//\s*<!\[CDATA\[)", "", raw)
        raw = re.sub(r"(-->|//\s*\]\]>)\s*$", "", raw).strip()
        if not raw:
            add("warning", f"JSON-LD block {i} is empty.", f"Block {i}")
            continue
        try:
            data = json.loads(raw, strict=False)
        except Exception as e:
            where = f" ({getattr(e, 'msg', 'parse error')} at line {getattr(e, 'lineno', '?')})"
            add("error", f"JSON-LD block {i} is not valid JSON{where}, so AI tools and search engines ignore it completely.",
                f"Block {i}")
            blocks.append({"valid": False})
            continue
        blocks.append({"valid": True, "data": data})
        for root in (data if isinstance(data, list) else [data]):
            if not isinstance(root, dict):
                continue
            ctx = root.get("@context", "")
            ctx_s = ctx if isinstance(ctx, str) else json.dumps(ctx)
            if not ctx:
                add("error", "Missing @context, so parsers can't tell this is schema.org data.", f"Block {i}")
            elif "schema.org" not in ctx_s:
                add("warning", f"@context is {ctx_s[:60]}, not schema.org.", f"Block {i}")
            graph = root.get("@graph")
            for n in (graph if isinstance(graph, list) else [root]):
                if isinstance(n, dict):
                    items.append(n)

    id_index = {}
    for b in blocks:
        if b["valid"]:
            _walk(b["data"], lambda n: id_index.setdefault(n["@id"], n) if isinstance(n.get("@id"), str) and len(n) > 2 else None)

    def resolve(v):
        if isinstance(v, dict) and set(v.keys()) <= {"@id", "@type"} and v.get("@id") in id_index:
            return id_index[v["@id"]]
        return v

    evaluated = []
    for n in items:
        types = _types(n)
        sid = _short_id(n.get("@id"))
        if not types:
            add("warning", "An item has no @type, so its meaning is unclear.", sid or "Untyped item")
            continue
        label = " / ".join(types)
        where = f"{label} {sid}".strip()
        fam = next((schema_family(t) for t in types if schema_family(t) in SCHEMA_RULES), None)
        req = SCHEMA_RULES[fam]["required"] if fam else []
        rec = SCHEMA_RULES[fam]["recommended"] if fam else []
        missing_req = [p for p in req if not _has(n, p)]
        missing_rec = [p for p in rec if not _has(n, p)]
        for p in missing_req:
            add("error", f'{label} is missing "{p}", a required property.', where)
        if missing_rec:
            add("suggestion", f"{label} could add: {', '.join(missing_rec)}.", where)

        if fam == "LocalBusiness" and _has(n, "address"):
            addr = resolve(n["address"])
            if isinstance(addr, str):
                add("warning", "The address is plain text. Use a PostalAddress with separate street, city, postal code and country.", where)
            elif isinstance(addr, dict):
                miss = [p for p in ("streetAddress", "addressLocality", "postalCode", "addressCountry") if not _has(addr, p)]
                if miss:
                    add("warning", f"The address is missing {', '.join(miss)}.", where)
        if fam == "FAQPage" and _has(n, "mainEntity"):
            qs = n["mainEntity"] if isinstance(n["mainEntity"], list) else [n["mainEntity"]]
            bad = 0
            for q in qs:
                q = resolve(q)
                ans = resolve(q.get("acceptedAnswer")) if isinstance(q, dict) else None
                if not (isinstance(q, dict) and q.get("name") and isinstance(ans, dict) and ans.get("text")):
                    bad += 1
            if bad:
                add("error", f"{bad} of {len(qs)} FAQ questions {'is' if bad == 1 else 'are'} missing a question name or an answer text.", where)
        if fam == "BreadcrumbList" and _has(n, "itemListElement"):
            els = n["itemListElement"] if isinstance(n["itemListElement"], list) else [n["itemListElement"]]
            bad = sum(1 for e in els if not (isinstance(e, dict) and "position" in e and (e.get("name") or isinstance(e.get("item"), dict))))
            if bad:
                add("warning", f"{bad} breadcrumb {'entry is' if bad == 1 else 'entries are'} missing a position or name.", where)
        if fam == "Product" and _has(n, "offers"):
            offers = n["offers"] if isinstance(n["offers"], list) else [n["offers"]]
            for o in offers:
                o = resolve(o)
                if isinstance(o, dict) and not ((o.get("price") or o.get("lowPrice")) and o.get("priceCurrency")):
                    add("warning", "An offer is missing price or priceCurrency.", where)
                    break
        for p in DATE_PROPS:
            v = n.get(p)
            if isinstance(v, str) and v and not re.match(r"^\d{4}-\d{2}-\d{2}", v):
                add("warning", f'"{p}" is "{v[:40]}", not an ISO date like 2026-05-31.', where)
        for p in URL_PROPS:
            v = n.get(p)
            if isinstance(v, str) and v and not v.startswith(("http://", "https://")):
                add("warning", f'"{p}" is a relative or invalid URL ("{v[:60]}"). Use a full https:// address.', where)
        same = n.get("sameAs")
        if same:
            links = same if isinstance(same, list) else [same]
            bad_links = [x for x in links if not (isinstance(x, str) and x.startswith(("http://", "https://")))]
            if bad_links:
                add("warning", f"{len(bad_links)} sameAs {'link is' if len(bad_links) == 1 else 'links are'} not a full URL: {', '.join(str(x)[:40] for x in bad_links[:3])}.", where)
        for sv in _strings(n):
            if PLACEHOLDER_RE.search(sv):
                add("warning", f'Possible placeholder text: "{sv[:60]}".', where)
                break
        if fam in ("Organization", "LocalBusiness"):
            nm = n.get("name")
            if isinstance(nm, str) and nm.strip() and nm.strip().lower() not in page_text.lower():
                add("suggestion", f'The name "{nm[:60]}" does not appear in the page text. AI tools trust facts more when the page and the structured data agree.', where)
            tel = n.get("telephone")
            if isinstance(tel, str):
                digits = re.sub(r"\D", "", tel)[-7:]
                if len(digits) == 7 and digits not in re.sub(r"\D", "", page_text):
                    add("suggestion", f'The phone number "{tel}" does not appear in the page text.', where)
        evaluated.append({"types": types, "id": sid, "family": fam,
                          "present": [p for p in req + rec if _has(n, p)],
                          "missing_required": missing_req, "missing_recommended": missing_rec,
                          "props": len([k for k in n if not k.startswith("@")])})

    fams = {e["family"] for e in evaluated}
    path_depth = len([x for x in urllib.parse.urlsplit(page_url).path.split("/") if x])
    if not blocks:
        add("error", "No JSON-LD structured data found. AI tools and search engines use it to confirm facts like your company name, address and services.")
    elif evaluated:
        if not ({"Organization", "LocalBusiness"} & fams):
            add("warning", "No Organization or LocalBusiness item. Add one (usually site-wide) so AI tools can confirm your name, logo, contact details and profiles.")
        if "WebSite" not in fams:
            add("suggestion", "No WebSite item. It tells AI tools your site's name and main address.")
        if "BreadcrumbList" not in fams and path_depth > 0:
            add("suggestion", "No BreadcrumbList item. Breadcrumbs show where this page sits in your site.")
    question_heads = [h for h in headings if h["text"].rstrip().endswith("?")]
    if len(question_heads) >= 2 and "FAQPage" not in fams:
        add("suggestion", f"{len(question_heads)} headings are questions, but there is no FAQPage item. Marking them up may help AI answer engines quote your answers.")

    facts = []

    def fact(label, v, src):
        v = resolve(v)
        if v in (None, "", [], {}):
            return
        if isinstance(v, dict):
            if v.get("@type") == "PostalAddress" or "streetAddress" in v:
                v = _format_address(v)
            else:
                v = v.get("name") or v.get("url") or v.get("contentUrl") or v.get("@id") or ""
        elif isinstance(v, list):
            vals = []
            for x in v[:10]:
                x = resolve(x)
                vals.append(str(x.get("name") or x.get("@id") or "") if isinstance(x, dict) else str(x))
            v = ", ".join(x for x in vals if x)
        if v:
            facts.append({"label": label, "value": str(v)[:300], "source": src})

    for n in items:
        types = _types(n)
        fam = next((schema_family(t) for t in types if schema_family(t) in SCHEMA_RULES), None)
        src = " / ".join(types)
        if fam in ("Organization", "LocalBusiness"):
            for prop, label in (("name", "Name"), ("legalName", "Legal name"), ("description", "Description"),
                                ("url", "Website"), ("logo", "Logo"), ("telephone", "Phone"), ("email", "Email"),
                                ("address", "Address"), ("areaServed", "Area served"), ("foundingDate", "Founded"),
                                ("priceRange", "Price range"), ("openingHours", "Opening hours"), ("sameAs", "Profiles")):
                fact(label, n.get(prop), src)
        elif fam == "WebSite":
            fact("Site name", n.get("name"), src)
        elif fam == "Article":
            fact("Headline", n.get("headline"), src)
            fact("Author", n.get("author"), src)
            fact("Published", n.get("datePublished"), src)
        elif fam == "Product":
            fact("Product", n.get("name"), src)
            fact("Brand", n.get("brand"), src)
            off = resolve(n.get("offers"))
            if isinstance(off, list) and off:
                off = resolve(off[0])
            if isinstance(off, dict):
                fact("Price", f"{off.get('price') or off.get('lowPrice') or ''} {off.get('priceCurrency') or ''}".strip(), src)
        elif fam == "Service":
            fact("Service", n.get("name"), src)
            fact("Service area", n.get("areaServed"), src)
        elif fam == "FAQPage":
            q = n.get("mainEntity")
            fact("FAQ questions", len(q) if isinstance(q, list) else (1 if q else 0), src)
    seen, uniq = set(), []
    for f in facts:
        k = (f["label"], f["value"])
        if k not in seen:
            seen.add(k)
            uniq.append(f)

    suggested = ""
    if not ({"Organization", "LocalBusiness"} & fams):
        parts = urllib.parse.urlsplit(page_url)
        home = f"{parts.scheme}://{parts.netloc}/"
        name = meta.get("og:site_name") or (re.split(r"\s+[|\-–—]\s+", title)[-1].strip() if title else parts.netloc)
        snippet = {"@context": "https://schema.org", "@type": "Organization", "@id": home + "#organization",
                   "name": name, "url": home, "logo": "REPLACE with your logo URL"}
        if meta.get("og:image"):
            snippet["image"] = meta["og:image"]
        if meta.get("description"):
            snippet["description"] = meta["description"]
        snippet["sameAs"] = ["REPLACE with your LinkedIn URL", "REPLACE with your Facebook URL"]
        snippet["contactPoint"] = {"@type": "ContactPoint", "telephone": "REPLACE with your phone",
                                   "contactType": "customer service"}
        suggested = json.dumps(snippet, indent=2, ensure_ascii=False)

    jsonld = [b["data"] for b in blocks if b["valid"]]
    if len(json.dumps(jsonld)) > 80000:
        jsonld = []
    counts = {lvl: sum(1 for x in issues if x["level"] == lvl) for lvl in ("error", "warning", "suggestion")}
    order = {"error": 0, "warning": 1, "suggestion": 2}
    issues.sort(key=lambda x: order[x["level"]])
    return {"blocks": len(blocks), "items": evaluated, "types": sorted({t for e in evaluated for t in e["types"]}),
            "issues": issues, "counts": counts, "facts": uniq[:40], "suggested": suggested,
            "microdata_types": sorted(set(MICRODATA_RE.findall(html))), "jsonld": jsonld}


def analyze(url, bot, rp):
    bid, label, token, ua, note, _ = bot
    r = http_get(url, ua)
    res = {"id": bid, "label": label, "note": note, "ua": ua, "status": r["status"],
           "final_url": r["final_url"], "ms": r["ms"], "bytes": r["bytes"], "error": r["error"],
           "insecure_ssl": r["insecure_ssl"], "x_robots_tag": r["headers"].get("x-robots-tag", ""),
           "server": r["headers"].get("server", ""), "cf_cache": r["headers"].get("cf-cache-status", ""),
           "title": "", "meta": {}, "canonical": "", "headings": [], "words": 0, "text": "",
           "links": 0, "images": 0, "images_no_alt": 0, "counters": [], "challenge": False, "structured": None}
    html = r["html"]
    if html:
        p = PageExtractor()
        try:
            p.feed(html)
            p.close()
        except Exception:
            pass
        text = p.text()
        res.update({"title": re.sub(r"\s+", " ", p.title).strip(), "meta": p.meta, "canonical": p.canonical,
                    "headings": p.headings[:60], "text": text[:300000],
                    "words": len(re.findall(r"\w+", text)), "links": p.links,
                    "images": p.images, "images_no_alt": p.images_no_alt,
                    "counters": find_counters(html)})
        try:
            res["structured"] = analyze_structured(html, text, url, p.meta, p.headings, res["title"])
        except Exception as e:
            res["structured"] = {"error": f"{type(e).__name__}: {e}", "blocks": 0, "items": [], "types": [],
                                 "issues": [], "counts": {"error": 0, "warning": 0, "suggestion": 0},
                                 "facts": [], "suggested": "", "microdata_types": [], "jsonld": []}
        low = html[:20000].lower()
        res["challenge"] = any(mk in low for mk in CHALLENGE_MARKERS) and res["words"] < 400
    if token is None:
        res["robots_allowed"] = None
    elif rp is None:
        res["robots_allowed"] = True
    else:
        try:
            res["robots_allowed"] = rp.can_fetch(token, url)
        except Exception:
            res["robots_allowed"] = None
    return res


def _robots_pattern_match(pattern, path):
    """robots.txt path pattern with * (any characters) and a trailing $ (end of URL), matched from the start."""
    end = pattern.endswith("$")
    body = pattern[:-1] if end else pattern
    rx = ".*".join(re.escape(part) for part in body.split("*"))
    return re.match(rx + ("$" if end else ""), path) is not None


class RobotsRules:
    """robots.txt rules read the way Google and RFC 9309 read them: the group for the crawler's own name wins over *,
    groups with the same name are merged, the longest matching rule wins, Allow wins a tie, and * and $ work.
    (Python's urllib.robotparser uses the first matching rule and has no wildcards, which gives wrong answers.)"""

    def __init__(self, text="", allow_all=False, disallow_all=False):
        self.allow_all, self.disallow_all = allow_all, disallow_all
        self.groups = {}
        agents, in_agents = [], False
        for raw in (text or "").splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, val = (x.strip() for x in line.split(":", 1))
            key = key.lower()
            if key in ("user-agent", "useragent"):
                if not in_agents:
                    agents = []
                agents.append(val.lower())
                self.groups.setdefault(val.lower(), [])
                in_agents = True
            elif key in ("allow", "disallow"):
                in_agents = False
                if agents and val:
                    for a in agents:
                        self.groups[a].append((key == "allow", val))

    def can_fetch(self, token, url):
        if self.disallow_all:
            return False
        if self.allow_all:
            return True
        rules = self.groups.get((token or "").lower())
        if rules is None:
            rules = self.groups.get("*")
        if not rules:
            return True
        p = urllib.parse.urlsplit(url)
        path = (p.path or "/") + (f"?{p.query}" if p.query else "")
        best = None
        for allow, pat in rules:
            if _robots_pattern_match(pat, path):
                n = len(pat)
                if best is None or n > best[0] or (n == best[0] and allow):
                    best = (n, allow)
        return True if best is None else best[1]


ROBOTS_RETRY_UAS = ["Mozilla/5.0 (compatible; ClayVisibilityStudio/1.0; robots.txt check)", "Mozilla/5.0"]


def load_robots(url):
    parts = urllib.parse.urlsplit(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    r = http_get(robots_url, CHROME_UA, accept="text/plain,*/*")
    first = r["status"]
    # Some firewalls refuse a browser-looking request for robots.txt; ask again the way crawlers do before concluding anything.
    for ua in ROBOTS_RETRY_UAS:
        if r["status"] == 200 or r["status"] in (404, 410):
            break
        r = http_get(robots_url, ua, accept="text/plain,*/*")
    info = {"url": robots_url, "status": r["status"], "error": r["error"], "text": ""}
    if r["status"] == 200 and first != 200:
        info["note"] = f"The site's firewall refused our first request for robots.txt (HTTP {first or 'error'}); a second request read it."
    if r["status"] == 200 and r["html"]:
        rp = RobotsRules(r["html"])
        info["text"] = r["html"][:20000]
    elif r["status"] in (401, 403):
        # Google treats a robots.txt it may not read (401/403) as no robots.txt: crawling is allowed.
        rp = RobotsRules(allow_all=True)
        info["refused"] = True
        info["note"] = (f"robots.txt refused our check (HTTP {r['status']}). Google treats that as no robots.txt, so robots rules "
                        "don't block crawlers, but the site's firewall may be refusing some bots.")
    else:
        rp = RobotsRules(allow_all=True)
    return rp, info


def run_check(url, bot_ids):
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    try:
        check_public_url(url)
    except BlockedURL as e:
        return {"error": str(e)}
    selected = [b for b in BOTS if b[0] == "browser" or b[0] in bot_ids]
    rp, robots_info = load_robots(url)
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(lambda b: analyze(url, b, rp), selected))
    return {"url": url, "robots": robots_info, "results": results, "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}


# ---------------------------------------------------------------- AI access
AI_AGENTS = [
    ("GPTBot", "OpenAI", "Collects training data for OpenAI models", "gptbot"),
    ("OAI-SearchBot", "OpenAI", "Builds ChatGPT search results", "oai-search"),
    ("ChatGPT-User", "OpenAI", "Opens pages when a ChatGPT user asks", "chatgpt-user"),
    ("ClaudeBot", "Anthropic", "Collects training data for Claude", "claudebot"),
    ("Claude-SearchBot", "Anthropic", "Builds Claude search results", "claude-search"),
    ("Claude-User", "Anthropic", "Opens pages when a Claude user asks", "claude-user"),
    ("PerplexityBot", "Perplexity", "Builds Perplexity search results", "perplexitybot"),
    ("Perplexity-User", "Perplexity", "Opens pages when a Perplexity user asks", "perplexity-user"),
    ("Googlebot", "Google", "Google Search, including AI Overviews", "googlebot"),
    ("Google-Extended", "Google", "Controls use in Gemini models; a robots.txt rule only, not a separate crawler", None),
    ("Bingbot", "Microsoft", "Bing search and Microsoft Copilot", "bingbot"),
    ("Applebot", "Apple", "Siri and Spotlight search", "applebot"),
    ("Applebot-Extended", "Apple", "Controls use in Apple's AI training; a robots.txt rule only", None),
    ("CCBot", "Common Crawl", "Open web dataset used by many AI labs", "ccbot"),
    ("meta-externalagent", "Meta", "Meta AI training and features", "meta"),
    ("Bytespider", "ByteDance", "ByteDance crawler", "bytespider"),
    ("Amazonbot", "Amazon", "Alexa and other Amazon services; robots.txt rule checked only", None),
]
META_ROBOTS_RE = re.compile(r'<meta\b[^>]*name\s*=\s*["\']robots["\'][^>]*content\s*=\s*["\']([^"\']*)', re.I)


def _normalize_url(url):
    url = (url or "").strip()
    if not url:
        raise BlockedURL("Enter a URL.")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    check_public_url(url)
    return url


def _is_challenge(html_text):
    low = (html_text or "")[:20000].lower()
    return "cf-chl" in low or "just a moment..." in low or "attention required! | cloudflare" in low


def check_access(url):
    try:
        url = _normalize_url(url)
    except BlockedURL as e:
        return {"error": str(e)}, 400
    rp, robots = load_robots(url)
    browser = http_get(url, CHROME_UA)
    # Our live tests only imitate each crawler from our own server. If the firewall refuses even a normal browser from
    # here, it is blocking our server, and a refused imitation says nothing about the real, IP-verified crawler.
    shielded = browser["status"] in REFUSED or _is_challenge(browser["html"])
    firewall = _firewall_name(browser["headers"])
    page_robots = " ".join(x for x in [", ".join(META_ROBOTS_RE.findall(browser["html"] or "")),
                                       browser["headers"].get("x-robots-tag", "")] if x)

    def test(agent):
        token, company, purpose, bid = agent
        try:
            allowed = rp.can_fetch(token, url)
        except Exception:
            allowed = None
        live = None
        if bid:
            r = http_get(url, BOT_BY_ID[bid][3])
            live = {"status": r["status"], "error": r["error"], "challenge": _is_challenge(r["html"]), "ms": r["ms"]}
        if allowed is False:
            verdict = "blocked_robots"
        elif live and (live["error"] or live["challenge"] or (live["status"] or 0) >= 400):
            verdict = "unverified" if shielded else "blocked_server"
        else:
            verdict = "allowed"
        return {"token": token, "company": company, "purpose": purpose, "robots_allowed": allowed,
                "live": live, "verdict": verdict}

    with ThreadPoolExecutor(max_workers=6) as ex:
        agents = list(ex.map(test, AI_AGENTS))
    return {"url": url, "robots": robots, "browser_status": browser["status"], "browser_error": browser["error"],
            "shielded": shielded, "firewall": firewall, "server_ip": server_public_ip() if shielded else "", "page_robots": page_robots, "agents": agents, "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}, 200


# ---------------------------------------------------------------- llms.txt
LLMS_LINK_RE = re.compile(r"^\s*[-*]\s*\[([^\]]+)\]\(([^)\s]+)\)\s*(?::\s*(.*))?$")
LLMS_SKIP_SEGMENTS = {"category", "tag", "author", "page", "feed", "wp-content", "wp-json", "cart", "checkout", "my-account"}
LLMS_OPTIONAL_SEGMENTS = {"blog", "news", "post", "posts", "article", "articles", "insights", "updates", "press"}


def check_llms(url):
    try:
        url = _normalize_url(url)
    except BlockedURL as e:
        return {"error": str(e)}, 400
    parts = urllib.parse.urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    files = []
    for name in ("llms.txt", "llms-full.txt"):
        r = http_get(f"{origin}/{name}", CHROME_UA, accept="text/plain,text/markdown,*/*")
        body = r["html"] or ""
        looks_html = "<html" in body[:3000].lower() or "<!doctype html" in body[:300].lower()
        f = {"name": name, "url": f"{origin}/{name}", "status": r["status"], "error": r["error"],
             "content_type": r["headers"].get("content-type", ""), "bytes": r["bytes"], "exists": False, "text": "", "note": ""}
        if r["status"] == 200 and body.strip() and not looks_html:
            f["exists"] = True
            f["text"] = body[:200000]
        elif r["status"] == 200 and looks_html:
            f["note"] = "This address returns a web page, not a text file (often a page or a 'not found' page that still answers 200)."
        files.append(f)

    issues, sections, links = [], [], []

    def add(level, msg):
        issues.append({"level": level, "msg": msg, "where": "llms.txt"})

    main = files[0]
    if main["exists"]:
        lines = main["text"].replace("\r", "").split("\n")
        nonempty = [l for l in lines if l.strip()]
        if not nonempty or not re.match(r"^#\s+\S", nonempty[0]):
            add("error", "The file should start with one H1 title, like '# Company name'.")
        h1s = [l for l in lines if re.match(r"^#\s", l)]
        if len(h1s) > 1:
            add("warning", f"The file has {len(h1s)} H1 titles; the format expects exactly one.")
        if not any(l.lstrip().startswith(">") for l in nonempty[:6]):
            add("suggestion", "Add a short summary of the site as a quote right after the title (a line starting with '> ').")
        cur = None
        for l in lines:
            m = re.match(r"^##\s+(.+)", l)
            if m:
                cur = {"name": m.group(1).strip(), "links": 0}
                sections.append(cur)
                continue
            lm = LLMS_LINK_RE.match(l)
            if lm:
                links.append({"title": lm.group(1).strip(), "url": lm.group(2).strip(), "notes": (lm.group(3) or "").strip(),
                              "section": cur["name"] if cur else ""})
                if cur:
                    cur["links"] += 1
        if not sections:
            add("warning", "No '## Section' headings. The format groups links under H2 sections.")
        if not links:
            add("warning", "No links in the expected '- [Name](https://...): description' format.")
        rel = [l for l in links if not l["url"].startswith(("http://", "https://"))]
        if rel:
            add("warning", f"{len(rel)} link{' is' if len(rel) == 1 else 's are'} relative. Use full https:// addresses.")
        if links and sum(1 for l in links if not l["notes"]) > len(links) / 2:
            add("suggestion", "Most links have no description after the colon. A short note helps AI tools pick the right page.")
        ct = main["content_type"].lower()
        if ct and "text/plain" not in ct and "markdown" not in ct:
            add("suggestion", f"The file is served as '{main['content_type']}'. text/plain or text/markdown is expected.")
        to_check = [l for l in links if l["url"].startswith(("http://", "https://"))][:25]

        def chk(l):
            r = http_get(l["url"], CHROME_UA, timeout=15)
            l["status"] = r["status"]
            l["error"] = r["error"]

        with ThreadPoolExecutor(max_workers=6) as ex:
            list(ex.map(chk, to_check))
        broken = [l for l in to_check if l.get("error") or (l.get("status") or 0) >= 400]
        if broken:
            add("error", f"{len(broken)} of {len(to_check)} checked links are broken or unreachable.")
        if len(links) > 25:
            add("suggestion", f"Only the first 25 of {len(links)} links were checked.")
    else:
        add("suggestion", "No llms.txt found. You can draft one from the site's pages below.")
    order = {"error": 0, "warning": 1, "suggestion": 2}
    issues.sort(key=lambda x: order[x["level"]])
    return {"origin": origin, "files": files, "issues": issues, "sections": sections, "links": links,
            "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}, 200


def _clean(s, n=200):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n - 1].rsplit(" ", 1)[0] + "…"


def generate_llms(url):
    try:
        url = _normalize_url(url)
    except BlockedURL as e:
        return {"error": str(e)}, 400
    parts = urllib.parse.urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    urls, info = discover_urls(origin + "/", 40)
    home = http_get(origin + "/", CHROME_UA)
    hp = PageExtractor()
    try:
        hp.feed(home["html"] or "")
    except Exception:
        pass
    title = re.sub(r"\s+", " ", hp.title).strip()
    site_name = hp.meta.get("og:site_name") or (re.split(r"\s+[|\-–—]\s+", title)[-1].strip() if title else parts.hostname)
    summary = _clean(hp.meta.get("description") or hp.meta.get("og:description") or "", 300)

    def page_info(u):
        segs = [x for x in urllib.parse.urlsplit(u).path.split("/") if x]
        if segs and segs[0].lower() in LLMS_SKIP_SEGMENTS:
            return None
        r = http_get(u, CHROME_UA, timeout=15)
        if r["error"] or (r["status"] or 0) >= 400 or not r["html"]:
            return None
        p = PageExtractor()
        try:
            p.feed(r["html"])
        except Exception:
            pass
        if "noindex" in (p.meta.get("robots", "") + " " + r["headers"].get("x-robots-tag", "")).lower():
            return None
        t = re.sub(r"\s+", " ", p.title).strip()
        for sep in (" | ", " - ", " – ", " — "):
            if sep in t:
                head, tail = t.rsplit(sep, 1)
                if site_name and tail.strip().lower() == site_name.lower():
                    t = head.strip()
                    break
        return {"url": r["final_url"] or u, "title": t or u, "desc": _clean(p.meta.get("description") or p.meta.get("og:description") or ""),
                "segs": segs}

    with ThreadPoolExecutor(max_workers=6) as ex:
        pages = [p for p in ex.map(page_info, urls) if p]
    seen, uniq = set(), []
    for p in pages:
        if p["url"] not in seen:
            seen.add(p["url"])
            uniq.append(p)
    groups, optional = {}, []
    for p in uniq:
        segs = p["segs"]
        if segs and segs[0].lower() in LLMS_OPTIONAL_SEGMENTS:
            optional.append(p)
        elif len(segs) <= 1:
            groups.setdefault("Main pages", []).append(p)
        else:
            groups.setdefault(segs[0].replace("-", " ").replace("_", " ").title(), []).append(p)

    def line(p):
        return f"- [{p['title']}]({p['url']})" + (f": {p['desc']}" if p["desc"] else "")

    out = [f"# {site_name}", ""]
    if summary:
        out += [f"> {summary}", ""]
    for name in sorted(groups, key=lambda n: (n != "Main pages", n)):
        out += [f"## {name}", ""] + [line(p) for p in groups[name]] + [""]
    if optional:
        out += ["## Optional", ""] + [line(p) for p in optional] + [""]
    return {"markdown": "\n".join(out).strip() + "\n", "pages": len(uniq), "source": info["source"]}, 200


# ---------------------------------------------------------------- crawler visits (server logs)
LOG_MAX_BYTES = 150 * 1024 * 1024
LOG_MAX_LINES = 3000000
# UA token (lowercase), label, company, IP list key
LOG_BOTS = [
    ("gptbot", "GPTBot", "OpenAI", "openai-gptbot"),
    ("oai-searchbot", "OAI-SearchBot", "OpenAI", "openai-searchbot"),
    ("chatgpt-user", "ChatGPT-User", "OpenAI", "openai-chatgpt-user"),
    ("oai-adsbot", "OAI-AdsBot", "OpenAI", "openai-adsbot"),
    ("claudebot", "ClaudeBot", "Anthropic", None),
    ("claude-searchbot", "Claude-SearchBot", "Anthropic", None),
    ("claude-user", "Claude-User", "Anthropic", None),
    ("anthropic-ai", "anthropic-ai", "Anthropic", None),
    ("perplexitybot", "PerplexityBot", "Perplexity", "perplexitybot"),
    ("perplexity-user", "Perplexity-User", "Perplexity", "perplexity-user"),
    ("google-cloudvertexbot", "Google-CloudVertexBot", "Google", None),
    ("googlebot", "Googlebot", "Google", "googlebot"),
    ("bingbot", "Bingbot", "Microsoft", "bingbot"),
    ("applebot", "Applebot", "Apple", "applebot"),
    ("mistralai-user", "MistralAI-User", "Mistral", "mistralai-user"),
    ("ccbot", "CCBot", "Common Crawl", None),
    ("meta-externalagent", "Meta-ExternalAgent", "Meta", None),
    ("meta-externalfetcher", "Meta-ExternalFetcher", "Meta", None),
    ("bytespider", "Bytespider", "ByteDance", None),
    ("amazonbot", "Amazonbot", "Amazon", None),
    ("duckassistbot", "DuckAssistBot", "DuckDuckGo", None),
    ("cohere-ai", "cohere-ai", "Cohere", None),
    ("youbot", "YouBot", "You.com", None),
]
IP_LISTS = {
    "openai-gptbot": ["https://openai.com/gptbot.json"],
    "openai-searchbot": ["https://openai.com/searchbot.json"],
    "openai-chatgpt-user": ["https://openai.com/chatgpt-user.json"],
    "openai-adsbot": ["https://openai.com/adsbot.json"],
    "perplexitybot": ["https://www.perplexity.com/perplexitybot.json"],
    "perplexity-user": ["https://www.perplexity.com/perplexity-user.json"],
    "googlebot": ["https://developers.google.com/static/search/apis/ipranges/googlebot.json"],
    "bingbot": ["https://www.bing.com/toolbox/bingbot.json"],
    "applebot": ["https://search.developer.apple.com/applebot.json"],
    "mistralai-user": ["https://mistral.ai/mistralai-user-ips.json"],
    "cloudflare": ["https://www.cloudflare.com/ips-v4", "https://www.cloudflare.com/ips-v6"],
}
_IPLIST_CACHE = {"at": 0, "nets": {}, "errors": {}}
_IPLIST_LOCK = threading.Lock()
COMBINED_RE = re.compile(
    r'^(?:(?P<vhost>\S+)\s+)??(?P<ip>[0-9a-fA-F:.]+)\s+\S+\s+\S+\s+\[(?P<time>[^\]]+)\]\s+'
    r'"(?:(?P<method>[A-Za-z]+)\s+(?P<path>\S+)[^"]*|[^"]*)"\s+(?P<status>\d{3})\s+\S+'
    r'(?:\s+"(?:[^"\\]|\\.)*"\s+"(?P<ua>(?:[^"\\]|\\.)*)")?')
LOG_MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
LOG_JSON_KEYS = {
    "ip": ("clientip", "client_ip", "remote_addr", "remoteaddr", "remote_ip", "ip", "c-ip", "clientaddress"),
    "ua": ("clientrequestuseragent", "http_user_agent", "user_agent", "useragent", "ua", "cs(user-agent)"),
    "path": ("clientrequesturi", "clientrequestpath", "request_uri", "uri", "path", "url", "request"),
    "status": ("edgeresponsestatus", "status", "response_status", "originresponsestatus", "sc-status"),
    "time": ("edgestarttimestamp", "timestamp", "@timestamp", "time", "time_local", "datetime", "date"),
}


def _collect_networks(obj, out, depth=0):
    if depth > 8:
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _collect_networks(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _collect_networks(v, out, depth + 1)
    elif isinstance(obj, str):
        s = obj.strip()
        if s and (":" in s or "." in s) and len(s) < 60 and re.match(r"^[0-9a-fA-F:./]+$", s):
            try:
                out.append(ipaddress.ip_network(s, strict=False))
            except ValueError:
                pass


def _fetch_ip_list(key):
    nets, errors = [], []
    for url in IP_LISTS[key]:
        r = http_get(url, CHROME_UA, timeout=12, accept="application/json,text/plain,*/*")
        if r["error"] or r["status"] != 200:
            errors.append(r["error"] or f"HTTP {r['status']}")
            continue
        body = r["html"] or ""
        try:
            _collect_networks(json.loads(body), nets)
        except ValueError:
            _collect_networks(body.split(), nets)
    return key, nets, ("; ".join(errors) if errors and not nets else "")


def get_ip_lists():
    with _IPLIST_LOCK:
        fresh = time.time() - _IPLIST_CACHE["at"] < (12 * 3600 if not _IPLIST_CACHE["errors"] else 600)
        if not fresh:
            nets, errors = {}, {}
            with ThreadPoolExecutor(max_workers=6) as ex:
                for key, n, err in ex.map(_fetch_ip_list, list(IP_LISTS)):
                    if n:
                        nets[key] = n
                    else:
                        errors[key] = err or "No addresses found in the list."
            _IPLIST_CACHE.update({"at": time.time(), "nets": nets, "errors": errors})
        return _IPLIST_CACHE["nets"], _IPLIST_CACHE["errors"]


def _in_nets(addr, nets):
    return any(addr.version == n.version and addr in n for n in nets)


def _log_date(t):
    if t is None or t == "":
        return ""
    if isinstance(t, (int, float)) or (isinstance(t, str) and t.isdigit()):
        v = float(t)
        while v > 1e11:
            v /= 1000
        try:
            return time.strftime("%Y-%m-%d", time.gmtime(v))
        except Exception:
            return ""
    s = str(t)
    m = re.match(r"(\d{1,2})/([A-Za-z]{3})/(\d{4})", s)
    if m:
        return f"{m.group(3)}-{LOG_MONTHS.get(m.group(2).title(), 0):02d}-{int(m.group(1)):02d}"
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    return m.group(0) if m else ""


def _json_field(d, name):
    low = {k.lower(): v for k, v in d.items()}
    for k in LOG_JSON_KEYS[name]:
        if k in low and low[k] not in (None, ""):
            return low[k]
    return None


def parse_log_line(line):
    line = line.strip()
    if not line:
        return None
    if line.startswith("{"):
        try:
            d = json.loads(line)
        except ValueError:
            return None
        if not isinstance(d, dict):
            return None
        path = str(_json_field(d, "path") or "")
        if path.startswith(("GET ", "POST ", "HEAD ")):
            path = path.split(" ")[1] if len(path.split(" ")) > 1 else path
        if path.startswith(("http://", "https://")):
            sp = urllib.parse.urlsplit(path)
            path = sp.path + ("?" + sp.query if sp.query else "")
        try:
            status = int(_json_field(d, "status") or 0)
        except (TypeError, ValueError):
            status = 0
        return {"ip": str(_json_field(d, "ip") or ""), "ua": str(_json_field(d, "ua") or ""),
                "path": path or "/", "status": status, "date": _log_date(_json_field(d, "time"))}
    m = COMBINED_RE.match(line)
    if not m:
        return None
    ua = (m.group("ua") or "").replace('\\"', '"')
    return {"ip": m.group("ip"), "ua": ua, "path": m.group("path") or "/", "status": int(m.group("status")),
            "date": _log_date(m.group("time"))}


def analyze_log_lines(lines):
    nets, list_errors = get_ip_lists()
    cf = nets.get("cloudflare", [])
    stats = {"lines": 0, "parsed": 0, "unparsed": 0, "no_ua": 0, "first": "", "last": "", "truncated": False,
             "ai_visits": 0, "verified": 0, "fake": 0, "unknown": 0, "proxy": 0}
    bots, pages, errors, fakes, days = {}, {}, {}, {}, {}
    vcache = {}
    unparsed_sample = []
    for raw in lines:
        stats["lines"] += 1
        if stats["lines"] > LOG_MAX_LINES:
            stats["truncated"] = True
            break
        rec = parse_log_line(raw)
        if rec is None:
            if raw.strip():
                stats["unparsed"] += 1
                if len(unparsed_sample) < 3:
                    unparsed_sample.append(raw.strip()[:200])
            continue
        stats["parsed"] += 1
        date = rec["date"]
        if date:
            if not stats["first"] or date < stats["first"]:
                stats["first"] = date
            if date > stats["last"]:
                stats["last"] = date
        if not rec["ua"]:
            stats["no_ua"] += 1
            continue
        lu = rec["ua"].lower()
        bot = next((b for b in LOG_BOTS if b[0] in lu), None)
        if not bot:
            continue
        _, label, company, key = bot
        ck = (rec["ip"], key)
        if ck not in vcache:
            try:
                addr = ipaddress.ip_address(rec["ip"].strip("[]"))
            except ValueError:
                addr = None
            if addr is None:
                v = "unknown"
            elif cf and _in_nets(addr, cf):
                v = "proxy"
            elif key and key in nets:
                v = "verified" if _in_nets(addr, nets[key]) else "fake"
            else:
                v = "unknown"
            vcache[ck] = v
        verdict = vcache[ck]
        stats["ai_visits"] += 1
        stats[verdict] += 1
        b = bots.get(label)
        if b is None:
            b = bots[label] = {"label": label, "company": company, "key": key, "hits": 0, "verified": 0, "fake": 0,
                               "unknown": 0, "proxy": 0, "pages": set(), "errors": 0, "robots": 0, "first": "", "last": "",
                               "s2": 0, "s3": 0, "s4": 0, "s5": 0}
        b["hits"] += 1
        b[verdict] += 1
        day = days.setdefault(date or "unknown", {"real": 0, "fake": 0})
        if verdict == "fake":
            fakes[(rec["ip"], label)] = fakes.get((rec["ip"], label), 0) + 1
            day["fake"] += 1
            continue
        day["real"] += 1
        path = (rec["path"].split("?")[0] or "/")[:300]
        status = rec["status"]
        if len(b["pages"]) < 20000:
            b["pages"].add(path)
        if 200 <= status < 600:
            b["s" + str(status // 100)] = b.get("s" + str(status // 100), 0) + 1
        if path == "/robots.txt":
            b["robots"] += 1
        if date:
            if not b["first"] or date < b["first"]:
                b["first"] = date
            if date > b["last"]:
                b["last"] = date
        if status >= 400:
            b["errors"] += 1
            errors[(path, label, status)] = errors.get((path, label, status), 0) + 1
        if path != "/robots.txt" and not SKIP_EXT_RE.search(path):
            pg = pages.get(path)
            if pg is None:
                if len(pages) >= 50000:
                    continue
                pg = pages[path] = {"path": path, "hits": 0, "errors": 0, "bots": {}}
            pg["hits"] += 1
            pg["bots"][label] = pg["bots"].get(label, 0) + 1
            if status >= 400:
                pg["errors"] += 1
    bot_rows = []
    for b in sorted(bots.values(), key=lambda x: -x["hits"]):
        b["pages"] = len(b["pages"])
        b["verifiable"] = bool(b["key"] and b["key"] in nets)
        b["list_error"] = list_errors.get(b["key"], "") if b["key"] else ""
        b.pop("key", None)
        bot_rows.append(b)
    seen = {b["label"] for b in bot_rows}
    not_seen = []
    for _, label, company, _k in LOG_BOTS:
        if label not in seen and label not in [x["label"] for x in not_seen]:
            not_seen.append({"label": label, "company": company})
    page_rows = sorted(pages.values(), key=lambda x: -x["hits"])[:150]
    for p in page_rows:
        p["bots"] = sorted(p["bots"].items(), key=lambda x: -x[1])
    return {
        "stats": stats, "bots": bot_rows, "not_seen": not_seen, "pages": page_rows, "total_pages": len(pages),
        "errors": [{"path": k[0], "bot": k[1], "status": k[2], "count": v} for k, v in sorted(errors.items(), key=lambda x: -x[1])[:80]],
        "fakes": [{"ip": k[0], "bot": k[1], "count": v} for k, v in sorted(fakes.items(), key=lambda x: -x[1])[:40]],
        "days": [{"date": k, "real": v["real"], "fake": v["fake"]} for k, v in sorted(days.items())][-120:],
        "list_errors": {k: v for k, v in list_errors.items()}, "unparsed_sample": unparsed_sample,
        "analyzed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def analyze_log_upload(handler):
    try:
        length = int(handler.headers.get("Content-Length", 0))
    except ValueError:
        length = 0
    if length <= 0:
        return {"error": "The file is empty."}, 400
    if length > LOG_MAX_BYTES:
        return {"error": f"The file is too large. The limit is {LOG_MAX_BYTES // (1024 * 1024)} MB; compress it with gzip or upload a shorter period."}, 413
    buf = bytearray()
    remaining = length
    while remaining > 0:
        chunk = handler.rfile.read(min(1024 * 1024, remaining))
        if not chunk:
            break
        buf += chunk
        remaining -= len(chunk)
    name = urllib.parse.unquote(handler.headers.get("X-File-Name", "log"))[:200]
    raw = io.BytesIO(bytes(buf))
    stream = gzip.GzipFile(fileobj=raw) if bytes(buf[:2]) == b"\x1f\x8b" else raw
    try:
        text = io.TextIOWrapper(stream, encoding="utf-8", errors="replace")
        result = analyze_log_lines(text)
    except (OSError, EOFError) as e:
        return {"error": f"Could not read the file: {e}"}, 400
    result["file"] = {"name": name, "bytes": length, "gzip": bytes(buf[:2]) == b"\x1f\x8b"}
    if result["stats"]["parsed"] == 0:
        result["error"] = ("No log lines could be read. Supported formats: Apache or Nginx access logs (combined format, as "
                           "in cPanel raw access logs) and JSON lines such as Cloudflare logs.")
    return result, 200


# ---------------------------------------------------------------- projects
_PROJ_LOCK = threading.Lock()


def _projects_file():
    return os.path.join(DATA_DIR, "projects.json")


def load_projects():
    try:
        with open(_projects_file(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_projects(items):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = _projects_file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f)
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, _projects_file())


def _json_files_newest_first(d):
    try:
        return sorted((os.path.join(d, x) for x in os.listdir(d) if x.endswith(".json")), key=os.path.getmtime, reverse=True)
    except Exception:
        return []


def _site_key(u):
    parts = urllib.parse.urlsplit(u)
    h = _bare_host(u)
    return f"{h}:{parts.port}" if h and parts.port else h


def projects_with_latest():
    items = load_projects()
    scans, cites = {}, {}
    for p in _json_files_newest_first(_scan_dir()):
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
            h = _site_key(j.get("url", ""))
            if h and h not in scans:
                res = j.get("results") or []
                scans[h] = {"id": j.get("id"), "started_at": j.get("started_at"), "status": j.get("status"),
                            "bot": j.get("bot_label"), "pages": len(res),
                            "errors": sum(1 for r in res if r.get("level") == "error"),
                            "warnings": sum(1 for r in res if r.get("level") == "warning")}
        except Exception:
            pass
    for p in _json_files_newest_first(_cite_dir()):
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
            h = _clean_domain(j.get("domain", ""))
            if h and h not in cites:
                ok = [r for r in (j.get("results") or []) if not r.get("error") and r.get("brand")]
                cites[h] = {"id": j.get("id"), "started_at": j.get("started_at"), "status": j.get("status"),
                            "answers": len(ok), "cited": sum(1 for r in ok if r["brand"].get("cited")),
                            "named": sum(1 for r in ok if r["brand"].get("mentioned")),
                            "score": (j.get("summary") or cite_summary(j)).get("score")}
        except Exception:
            pass
    for it in items:
        it["latest"] = {"scan": scans.get(_site_key(it.get("site", ""))), "cite": cites.get(_bare_host(it.get("site", "")))}
    return {"projects": items, "storage_ok": storage_writable()}


def save_project(p):
    if not storage_writable():
        return {"error": f"The server cannot write to {DATA_DIR}, so clients can't be saved."}, 500
    name = str(p.get("name", "")).strip()[:80]
    if not name:
        return {"error": "Give the client a name."}, 400
    try:
        site = _normalize_url(str(p.get("site", "")))
    except BlockedURL as e:
        return {"error": str(e)}, 400
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    data = {"name": name, "site": site, "brands": _str_list(p.get("brands"), 10, 80),
            "competitors": _str_list(p.get("competitors"), 10, 120),
            "location": str(p.get("location", "")).strip()[:120],
            "questions": [x for x in (str(s).strip()[:300] for s in (p.get("questions") or []) if isinstance(s, str)) if x][:CITE_MAX_QUESTIONS],
            "updated_at": now}
    if isinstance(p.get("prompts"), list):
        pr, seen = [], set()
        for it in p["prompts"]:
            if isinstance(it, dict):
                t, st = _clean_str(it.get("text"), 300), str(it.get("stage") or "")
                if t and t.lower() not in seen:
                    seen.add(t.lower())
                    pr.append({"text": t, "stage": st if st in STAGES else ""})
        data["prompts"] = pr[:CITE_MAX_QUESTIONS]
        data["questions"] = [x["text"] for x in data["prompts"]]
    if isinstance(p.get("competitor_meta"), list):
        cm = []
        for it in p["competitor_meta"][:10]:
            if isinstance(it, dict):
                n, d = _clean_str(it.get("name"), 80), _clean_domain(str(it.get("domain") or ""))
                if n or d:
                    cm.append({"name": n or d, "domain": d, "type": "indirect" if it.get("type") == "indirect" else "direct"})
        data["competitor_meta"] = cm
        data["competitors"] = [f"{x['name']} ({x['domain']})" if x["domain"] and x["name"] != x["domain"] else x["name"] for x in cm]
    if isinstance(p.get("brand_book"), dict):
        bb = p["brand_book"]
        data["brand_book"] = dict({k: _clean_str(bb.get(k), 2000) for k in BRAND_KEYS},
                                  other_names=[_clean_str(x, 80) for x in (bb.get("other_names") or []) if isinstance(x, str)][:5])
    if "engines" in p:
        data["engines"] = _str_list(p.get("engines"), 10, 200)
    if "language" in p:
        lang = str(p.get("language") or "")[:2].lower()
        data["language"] = lang if lang in WIZ_LANGS else "en"
    if "country" in p:
        data["country"] = _clean_str(p.get("country"), 60)
    with _PROJ_LOCK:
        items = load_projects()
        pid = str(p.get("id") or "")
        existing = next((x for x in items if x.get("id") == pid), None) if pid else None
        if existing:
            if "prompts" not in data:
                stages = {x.get("text"): x.get("stage", "") for x in existing.get("prompts") or []}
                data["prompts"] = [{"text": q, "stage": stages.get(q, "")} for q in data["questions"]]
            if "competitor_meta" not in data:
                types = {_ent_key(x.get("name")): x.get("type", "direct") for x in existing.get("competitor_meta") or []}
                cm = []
                for c in data["competitors"]:
                    e = _parse_entity(c)
                    n = e["label"].split(" (")[0]
                    cm.append({"name": n, "domain": e["domain"], "type": types.get(_ent_key(n), "direct")})
                data["competitor_meta"] = cm
            existing.update(data)
            out = existing
        else:
            if len(items) >= 200:
                return {"error": "You have reached the limit of 200 clients."}, 400
            out = dict(data, id=secrets.token_hex(5), created_at=now)
            items.append(out)
        items.sort(key=lambda x: x.get("name", "").lower())
        _write_projects(items)
    return out, 200


def delete_project(pid):
    with _PROJ_LOCK:
        items = load_projects()
        keep = [x for x in items if x.get("id") != pid]
        if len(keep) != len(items):
            _write_projects(keep)
    return {"ok": True}, 200


# ---------------------------------------------------------------- JavaScript gap (headless browser)
RENDER_LOCK = threading.Semaphore(1)
_PROXY = {"port": None}
_PROXY_LOCK = threading.Lock()
ALLOWED_PORTS = {80, 443, 8080, 8443}


def _resolve_public(host, port):
    """Resolve host and return one address to connect to; refuse private or reserved ones."""
    if not ALLOW_PRIVATE and port not in ALLOWED_PORTS:
        raise BlockedURL(f"Port {port} is not allowed.")
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    ips = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped:
            ip = mapped
        if not ALLOW_PRIVATE and not ip.is_global:
            raise BlockedURL(f"{host} points to a private or reserved address.")
        ips.append(str(ip))
    if not ips:
        raise BlockedURL(f"Could not resolve {host}.")
    return ips[0]


class _FilterProxy(socketserver.BaseRequestHandler):
    """A tiny HTTP proxy for the headless browser: every request goes through check of the destination address."""

    def handle(self):
        c = self.request
        c.settimeout(30)
        data = b""
        try:
            while b"\r\n\r\n" not in data and len(data) < 65536:
                chunk = c.recv(4096)
                if not chunk:
                    return
                data += chunk
        except OSError:
            return
        head, _, rest = data.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, version = lines[0].split(" ", 2)
        except ValueError:
            return
        try:
            if method.upper() == "CONNECT":
                host, _, port = target.rpartition(":")
                host = host.strip("[]")
                port = int(port or 443)
                up = socket.create_connection((_resolve_public(host, port), port), timeout=20)
                c.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                if rest:
                    up.sendall(rest)
            else:
                p = urllib.parse.urlsplit(target)
                if p.scheme != "http" or not p.hostname:
                    raise BlockedURL("Unsupported request.")
                port = p.port or 80
                up = socket.create_connection((_resolve_public(p.hostname, port), port), timeout=20)
                path = (p.path or "/") + ("?" + p.query if p.query else "")
                hdrs = [h for h in lines[1:] if h and not h.lower().startswith(("proxy-connection:", "connection:", "keep-alive:"))]
                up.sendall((f"{method} {path} {version}\r\n" + "\r\n".join(hdrs) + "\r\nConnection: close\r\n\r\n").encode("latin-1") + rest)
            self._pipe(c, up)
        except (BlockedURL, OSError, ValueError):
            try:
                c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass

    @staticmethod
    def _pipe(a, b):
        try:
            while True:
                r, _, x = select.select([a, b], [], [a, b], 30)
                if x or not r:
                    return
                for s in r:
                    chunk = s.recv(65536)
                    if not chunk:
                        return
                    (b if s is a else a).sendall(chunk)
        except OSError:
            return
        finally:
            try:
                b.close()
            except OSError:
                pass


def _ensure_proxy():
    with _PROXY_LOCK:
        if not _PROXY["port"]:
            class _Server(socketserver.ThreadingTCPServer):
                daemon_threads = True
                allow_reuse_address = True
            srv = _Server(("127.0.0.1", 0), _FilterProxy)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            _PROXY["port"] = srv.server_address[1]
        return _PROXY["port"]


def _chrome_path():
    p = os.environ.get("CHROME_PATH")
    if p and os.path.exists(p):
        return p
    base = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers")
    for pattern in ("chromium_headless_shell-*/*/headless_shell", "chromium_headless_shell-*/*/chrome-headless-shell"):
        found = sorted(glob.glob(os.path.join(base, pattern)))
        if found:
            return found[-1]
    for name in ("chrome-headless-shell", "headless_shell", "chromium", "chromium-browser", "google-chrome"):
        w = shutil.which(name)
        if w:
            return w
    return None


def render_page(url, wait_ms=8000):
    chrome = _chrome_path()
    if not chrome:
        return None, "The headless browser is not installed on this server."
    if not RENDER_LOCK.acquire(timeout=60):
        return None, "Another page is being rendered right now. Try again in a minute."
    tmp = tempfile.mkdtemp(prefix="abvc-chrome-")
    try:
        port = _ensure_proxy()
        cmd = [chrome, "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run", "--no-default-browser-check",
               "--disable-extensions", "--disable-background-networking", "--disable-sync", "--mute-audio", "--hide-scrollbars",
               "--disable-crash-reporter", f"--user-data-dir={tmp}", f"--user-agent={CHROME_UA}", "--window-size=1366,3000",
               f"--proxy-server=http://127.0.0.1:{port}", "--proxy-bypass-list=<-loopback>",
               f"--virtual-time-budget={wait_ms}", "--dump-dom", url]
        if "headless" not in os.path.basename(chrome):
            cmd.insert(1, "--headless=new")
        t0 = time.time()
        proc = subprocess.run(cmd, capture_output=True, timeout=75, env=dict(os.environ, HOME=tmp))
        out = proc.stdout.decode("utf-8", errors="replace")
        if not out.strip():
            return None, "The browser returned no content for this page."
        return {"html": out[:MAX_BYTES], "ms": int((time.time() - t0) * 1000)}, None
    except subprocess.TimeoutExpired:
        return None, "The page took too long to load in the browser (over 75 seconds)."
    except OSError as e:
        return None, f"The headless browser could not start: {e}"
    finally:
        RENDER_LOCK.release()
        shutil.rmtree(tmp, ignore_errors=True)


def _ntext(s):
    return re.sub(r"\s+", " ", s or "").strip().lower()


def _page_bits(html, base_url):
    pe = PageExtractor()
    try:
        pe.feed(html)
    except Exception:
        pass
    text = pe.text()
    host = _bare_host(base_url)
    links = set()
    for h in HREF_RE.findall(html):
        u = urllib.parse.urljoin(base_url, h.strip()).split("#")[0]
        if u.startswith(("http://", "https://")) and _bare_host(u) == host:
            links.add(u.rstrip("/") or u)
    return {"text": text, "words": _words(text), "headings": [x["text"] for x in pe.headings], "links": links,
            "jsonld": len(JSONLD_RE.findall(html)), "title": re.sub(r"\s+", " ", pe.title).strip(),
            "desc": pe.meta.get("description", ""), "counters": [c["shown"] for c in find_counters(html)]}


def js_gap(url):
    try:
        url = _normalize_url(url)
    except BlockedURL as e:
        return {"error": str(e)}, 400
    raw_r = http_get(url, CHROME_UA)
    if raw_r["error"]:
        return {"error": f"Could not fetch the page: {raw_r['error']}"}, 502
    base = raw_r["final_url"] or url
    rendered, err = render_page(base)
    if err:
        return {"error": err}, 503
    raw = _page_bits(raw_r["html"] or "", base)
    ren = _page_bits(rendered["html"], base)
    raw_norm, ren_norm = _ntext(raw["text"]), _ntext(ren["text"])
    js_only, seen = [], set()
    for line in ren["text"].split("\n"):
        n = _ntext(line)
        if not n or n in seen or (len(n) < 12 and not re.search(r"\d", n)):
            continue
        seen.add(n)
        if n not in raw_norm:
            js_only.append(line.strip()[:400])
    removed, seen = [], set()
    for line in raw["text"].split("\n"):
        n = _ntext(line)
        if not n or n in seen or len(n) < 12:
            continue
        seen.add(n)
        if n not in ren_norm:
            removed.append(line.strip()[:400])
    norm_num = lambda x: x.rstrip(",.").replace(",", "").replace("$", "")
    raw_nums = {norm_num(x) for x in NUMBER_RE.findall(raw["text"])}
    nums, seen = [], set()
    for m in NUMBER_RE.finditer(ren["text"]):
        v = norm_num(m.group(0))
        if len(v.replace(".", "")) < 2 or v in raw_nums or v in seen:
            continue
        seen.add(v)
        a, b = max(0, m.start() - 50), min(len(ren["text"]), m.end() + 50)
        nums.append({"number": m.group(0).rstrip(",."), "context": re.sub(r"\s+", " ", ren["text"][a:b]).strip()})
    visible = 100 if not ren["words"] else round(100 * min(1, raw["words"] / ren["words"]))
    return {"url": base, "status": raw_r["status"], "render_ms": rendered["ms"], "visible_pct": visible,
            "raw": {"words": raw["words"], "headings": len(raw["headings"]), "links": len(raw["links"]), "jsonld": raw["jsonld"],
                    "title": raw["title"], "desc": raw["desc"], "counters": raw["counters"]},
            "rendered": {"words": ren["words"], "headings": len(ren["headings"]), "links": len(ren["links"]), "jsonld": ren["jsonld"],
                         "title": ren["title"], "desc": ren["desc"], "counters": ren["counters"]},
            "js_only_text": js_only[:150], "js_only_numbers": nums[:60],
            "js_only_headings": [h for h in ren["headings"] if _ntext(h) not in raw_norm][:40],
            "js_only_links": sorted(ren["links"] - raw["links"])[:60], "removed_text": removed[:80],
            "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}, 200


# ---------------------------------------------------------------- AI readiness review
READY_SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "head", "object", "canvas", "nav", "footer", "aside", "form"}
GREETING_RE = re.compile(r"^(welcome to|in today's|are you looking|looking for|have you ever|thank you for|hello|hi there)", re.I)
PHONE_RE = re.compile(r"(?<!\d)\+?\(?\d[\d\s().-]{8,}\d(?!\d)")
NUMBER_RE = re.compile(r"(?<![\w.])\$?\d[\d,]*(?:\.\d+)?")
DATE_TEXT_RE = re.compile(r"\b(updated|last updated|published|posted)\b[^.\n]{0,40}\b(19|20)\d\d\b", re.I)
BYLINE_RE = re.compile(r"\b[Bb]y\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+")


class ReadinessParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.blocks = []
        self.cur = None
        self.lists = 0
        self.tables = 0
        self.times = []
        self.author_meta = ""
        self.rel_author = False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            name = (a.get("name") or a.get("property") or "").lower()
            if name in ("author", "article:author"):
                self.author_meta = a.get("content", "")[:120]
            elif name in ("article:modified_time", "article:published_time"):
                self.times.append(a.get("content", ""))
        if tag in ("a", "link") and "author" in a.get("rel", "").lower():
            self.rel_author = True
        if tag in READY_SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        if tag in ("ul", "ol"):
            self.lists += 1
        elif tag == "table":
            self.tables += 1
        elif tag == "time" and a.get("datetime"):
            self.times.append(a["datetime"])
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li") and self.cur is None:
            self.cur = [tag, []]

    def handle_endtag(self, tag):
        if tag in READY_SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if self.cur and tag == self.cur[0]:
            text = re.sub(r"\s+", " ", "".join(self.cur[1])).strip()
            if text:
                self.blocks.append((tag, text))
            self.cur = None

    def handle_data(self, data):
        if not self.skip and self.cur is not None:
            self.cur[1].append(data)


def _words(s):
    return len(re.findall(r"\w+", s or ""))


def _readiness(url):
    try:
        url = _normalize_url(url)
    except BlockedURL as e:
        return {"error": str(e)}, 400, ""
    r = http_get(url, BOT_BY_ID["gptbot"][3])
    if r["status"] in REFUSED:
        # a firewall that refuses our imitation of GPTBot (not the real, IP-verified one) may still serve the page to a browser
        alt = http_get(url, CHROME_UA)
        if alt["status"] and alt["status"] < 400:
            r = alt
    if r["error"]:
        return {"error": f"Could not fetch the page: {r['error']}"}, 502, ""
    if r["status"] in REFUSED and _firewall_name(r["headers"]):
        return {"error": f"{_firewall_name(r['headers'])} blocks our test server (HTTP {r['status']}), so this page can't be reviewed from here. "
                         "That doesn't mean AI crawlers are blocked; see the AI access page. To review it here, ask the owner to allow our server's IP "
                         f"address{(' ' + server_public_ip()) if server_public_ip() else ''} (Settings shows the steps)."}, 502, ""
    if (r["status"] or 0) >= 400:
        return {"error": f"The page answered HTTP {r['status']} to GPTBot, so there is nothing to review. Check the AI access page."}, 502, ""
    html = r["html"] or ""
    pe = PageExtractor()
    rp = ReadinessParser()
    for parser in (pe, rp):
        try:
            parser.feed(html)
        except Exception:
            pass
    text = pe.text()
    words = _words(text)
    title = re.sub(r"\s+", " ", pe.title).strip()
    s = analyze_structured(html, text, url, pe.meta, pe.headings, title)
    counters = find_counters(html)
    bad_counters = sum(1 for c in counters if c["to"] is not None and _norm_num(c["shown"]) != _norm_num(c["to"]))
    blocks = rp.blocks
    heads = [(int(t[1:]), x) for t, x in blocks if t[0] == "h" and t[1:].isdigit()]
    checks = []

    def add(cat, label, status, detail):
        checks.append({"cat": cat, "label": label, "status": status, "detail": detail})

    # answer first
    h1_idx = next((i for i, (t, _) in enumerate(blocks) if t == "h1"), -1)
    intro, before = None, 0
    for i, (t, x) in enumerate(blocks):
        if i <= h1_idx:
            continue
        if t == "p" and _words(x) >= 8:
            intro = x
            break
        before += _words(x)
    cat = "Answer first"
    if intro is None:
        add(cat, "Clear opening paragraph", "fail", "No opening paragraph was found after the main heading. AI tools look for a short, direct answer near the top.")
    else:
        iw = _words(intro)
        if GREETING_RE.match(intro):
            add(cat, "Clear opening paragraph", "warn", f"The opening starts with a greeting (\"{intro[:60]}…\"). Start with a direct answer: who you are, what you do, where, and for whom.")
        elif before > 150:
            add(cat, "Clear opening paragraph", "warn", f"The first real paragraph comes after about {before} words of other content. Put a short summary right under the main heading.")
        elif iw < 15:
            add(cat, "Clear opening paragraph", "warn", f"The opening paragraph is very short ({iw} words). Two or three sentences that answer the page's main question work best.")
        elif iw > 90:
            add(cat, "Clear opening paragraph", "warn", f"The opening paragraph is long ({iw} words). Put the key answer in the first two sentences.")
        else:
            add(cat, "Clear opening paragraph", "pass", f"The page opens with a {iw}-word paragraph right after the main heading.")

    # structure
    cat = "Structure"
    h1s = [x for lvl, x in heads if lvl == 1]
    if not h1s:
        add(cat, "One main heading", "fail", "No main heading (H1) was found.")
    elif len(h1s) > 1:
        add(cat, "One main heading", "warn", f"The page has {len(h1s)} main headings (H1). Use one that states the page's topic.")
    else:
        add(cat, "One main heading", "pass", f"Main heading: “{h1s[0][:90]}”.")
    skips, prev = [], 0
    for lvl, x in heads:
        if prev and lvl > prev + 1:
            skips.append((prev, lvl, x))
        prev = lvl
    if skips:
        a, b, x = skips[0]
        add(cat, "Heading levels in order", "warn", f"Heading levels skip, for example H{a} followed by H{b} (“{x[:60]}”). Keep levels in order so the outline makes sense.")
    elif heads:
        add(cat, "Heading levels in order", "pass", "Heading levels follow a clear order.")
    h2 = sum(1 for lvl, _ in heads if lvl == 2)
    if (words > 400 and h2 < 2) or (h2 == 0 and words >= 200):
        add(cat, "Section headings", "warn", f"{'No' if not h2 else 'Only ' + str(h2)} section heading{'' if h2 == 1 else 's'} (H2) for {words:,} words. Clear sections help AI find the right part to quote.")
    else:
        add(cat, "Section headings", "pass", f"{h2} section headings (H2).")
    qh = sum(1 for _, x in heads if x.rstrip().endswith("?"))
    if qh:
        add(cat, "Question-style headings", "pass", f"{plural_py(qh, 'heading')} phrased as {'a question' if qh == 1 else 'questions'}.")
    elif words > 400:
        add(cat, "Question-style headings", "warn", "No headings are phrased as questions. Questions customers ask (for example “How much does … cost?”) help AI match the page to them.")
    paras = [x for t, x in blocks if t == "p" and _words(x) >= 8]
    if paras:
        longest = max(_words(x) for x in paras)
        if longest > 150:
            add(cat, "Readable paragraphs", "warn", f"The longest paragraph has {longest} words. Split long paragraphs so each one makes a single point.")
        else:
            add(cat, "Readable paragraphs", "pass", f"Paragraphs are a readable length (longest: {longest} words).")
    if rp.lists + rp.tables:
        add(cat, "Lists or tables", "pass", f"{plural_py(rp.lists, 'list')} and {plural_py(rp.tables, 'table')} in the content.")
    elif words > 400:
        add(cat, "Lists or tables", "warn", "No lists or tables in the content. Steps, features and comparisons are easier for AI to extract as lists or tables.")

    # facts
    cat = "Facts"
    if words < 150:
        add(cat, "Enough readable text", "fail", f"Only {words} words are readable without JavaScript.")
    elif words < 300:
        add(cat, "Enough readable text", "warn", f"{words} words are readable without JavaScript. Thin pages give AI little to quote.")
    else:
        add(cat, "Enough readable text", "pass", f"{words:,} words are readable without JavaScript.")
    if counters:
        if bad_counters:
            add(cat, "Animated counters", "fail", f"{bad_counters} of {len(counters)} animated counters show their starting value to AI crawlers.")
        else:
            add(cat, "Animated counters", "pass", f"All {len(counters)} animated counters show their final value.")
    nums = len(NUMBER_RE.findall(text))
    if nums >= 3:
        add(cat, "Concrete numbers", "pass", f"{nums} numbers in the text, such as years, counts or prices.")
    else:
        add(cat, "Concrete numbers", "warn", "Few concrete numbers. Specific facts such as years in business, projects completed or price ranges are what AI tends to quote.")
    m = PHONE_RE.search(text)
    if m and sum(ch.isdigit() for ch in m.group(0)) >= 9:
        add(cat, "Contact details as text", "pass", f"A phone number appears as text ({m.group(0).strip()[:24]}).")
    else:
        add(cat, "Contact details as text", "warn", "No phone number in the page text. Keep contact details in plain text, not only in images or buttons.")

    # trust and freshness
    cat = "Trust and freshness"
    js = json.dumps(s.get("jsonld") or [])
    if rp.times or '"dateModified"' in js or '"datePublished"' in js or DATE_TEXT_RE.search(text):
        add(cat, "Publish or update date", "pass", "The page shows when it was published or updated.")
    else:
        add(cat, "Publish or update date", "warn", "No publish or update date was found. A visible “Last updated” date and dateModified in structured data signal freshness.")
    articleish = any(t in ARTICLE_TYPES for e in s.get("items", []) for t in e["types"]) or bool(re.search(r"/(blog|news|insights|articles?|posts?)/", url))
    if rp.author_meta or rp.rel_author or '"author"' in js or BYLINE_RE.search(text):
        add(cat, "Author shown", "pass", "The page names an author.")
    elif articleish:
        add(cat, "Author shown", "warn", "No author was found on this article. A named author with a short bio builds trust.")
    if s.get("items"):
        errs = (s.get("counts") or {}).get("error", 0)
        add(cat, "Structured data", "warn" if errs else "pass",
            f"Types: {', '.join(s['types'][:6])}." + (f" {plural_py(errs, 'error')} found; see the Structured data page." if errs else ""))
    else:
        add(cat, "Structured data", "warn", "No structured data. Organization or LocalBusiness schema confirms who you are.")

    # basics
    cat = "Basics"
    tl = len(title)
    if not tl:
        add(cat, "Page title", "fail", "The page has no title.")
    elif tl > 65:
        add(cat, "Page title", "warn", f"The title is {tl} characters. Around 60 or fewer avoids it being cut off.")
    elif tl < 15:
        add(cat, "Page title", "warn", f"The title is only {tl} characters. Describe the page's topic and your brand.")
    else:
        add(cat, "Page title", "pass", f"“{title[:80]}”")
    desc = pe.meta.get("description", "")
    add(cat, "Meta description", "pass" if desc else "warn", desc[:160] if desc else "No meta description. A one-sentence summary helps search and AI tools describe the page.")
    robots = (pe.meta.get("robots", "") + " " + (r["headers"].get("x-robots-tag", "") or "")).lower()
    if "noindex" in robots:
        add(cat, "Can be indexed", "fail", "The page is marked noindex, so search engines and AI search may leave it out.")
    else:
        add(cat, "Can be indexed", "pass", "The page can be indexed.")
    if pe.images:
        add(cat, "Image descriptions", "warn" if pe.images_no_alt else "pass",
            f"{pe.images_no_alt} of {plural_py(pe.images, 'image')} {'has' if pe.images_no_alt == 1 else 'have'} no alt text." if pe.images_no_alt
            else ("The image has alt text." if pe.images == 1 else f"All {pe.images} images have alt text."))
    host = _bare_host(url)
    internal = len({h for h in (urllib.parse.urljoin(r["final_url"] or url, x) for x in HREF_RE.findall(html)) if _bare_host(h) == host})
    add(cat, "Internal links", "pass" if internal >= 3 else "warn",
        f"{internal} links to other pages on the site." if internal >= 3 else "Few links to other pages on the site. Linking related pages helps crawlers find and connect your content.")

    counts = {k: sum(1 for c in checks if c["status"] == k) for k in ("pass", "warn", "fail")}
    score = round(100 * (counts["pass"] + 0.5 * counts["warn"]) / max(1, len(checks)))
    result = {"url": url, "final_url": r["final_url"], "score": score, "counts": counts, "checks": checks,
              "schema": {"items": len(s.get("items") or []), "types": (s.get("types") or [])[:6],
                         "errors": (s.get("counts") or {}).get("error", 0)},
              "counters": {"total": len(counters), "bad": bad_counters},
              "outline": [{"level": lvl, "text": x[:160]} for lvl, x in heads[:80]], "intro": intro or "", "words": words,
              "title": title, "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    return result, 200, text


def plural_py(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def review_readiness(url):
    res, code, _ = _readiness(url)
    return res, code


def readiness_ai(p):
    key = openrouter_key(None)
    if not key:
        return {"error": "No OpenRouter API key. Save one in Settings first."}, 400
    model = str(p.get("model") or "").strip()[:200]
    if not model:
        return {"error": "Pick a model."}, 400
    res, code, text = _readiness(str(p.get("url", "")))
    if code != 200:
        return res, code
    outline = "\n".join(f"{'  ' * (o['level'] - 1)}H{o['level']}: {o['text']}" for o in res["outline"][:40]) or "(no headings)"
    problems = "\n".join(f"- {c['label']}: {c['detail']}" for c in res["checks"] if c["status"] != "pass") or "- none"
    system = "You are an editor who makes web pages easy for AI assistants to understand and quote. Reply with JSON only."
    user = (f"Page: {res['final_url'] or res['url']}\nTitle: {res['title']}\nOutline:\n{outline}\n\nProblems found:\n{problems}\n\n"
            f"Page text as AI crawlers read it (excerpt):\n<<<\n{text[:9000]}\n>>>\n\n"
            "Using ONLY facts found in the page text (never invent numbers, names, prices or claims; write [placeholder] "
            "where a needed fact is missing), return JSON:\n"
            '{"main_question": "the main question this page should answer", '
            '"bluf": "a 2-3 sentence opening that answers it directly", '
            '"suggestions": [{"issue": "short name", "fix": "specific change, with rewritten text where useful"}], '
            '"faq": [{"q": "a question a customer would ask", "a": "a short answer taken from the page"}]}\n'
            "Give 3 to 6 suggestions and 3 to 5 FAQ items.")
    txt, err = or_chat(key, model, system, user, temperature=0.4, timeout=180)
    if err:
        return {"error": err}, 502
    j = extract_json(txt)
    if not isinstance(j, dict):
        return {"error": "The model did not return usable suggestions. Try again or pick another model."}, 502
    sug = [{"issue": str(x.get("issue", ""))[:120], "fix": str(x.get("fix", ""))[:1200]}
           for x in (j.get("suggestions") or []) if isinstance(x, dict) and (x.get("issue") or x.get("fix"))][:8]
    faq = [{"q": str(x.get("q", ""))[:300], "a": str(x.get("a", ""))[:800]}
           for x in (j.get("faq") or []) if isinstance(x, dict) and x.get("q")][:6]
    return {"main_question": str(j.get("main_question", ""))[:300], "bluf": str(j.get("bluf", ""))[:1200],
            "suggestions": sug, "faq": faq, "model": model}, 200


# ---------------------------------------------------------------- competitor comparison
CMP_BOTS = [("GPTBot", "gptbot"), ("ClaudeBot", "claudebot"), ("PerplexityBot", "perplexitybot"),
            ("OAI-SearchBot", "oai-search"), ("Googlebot", "googlebot")]
CMP_ID_RE = re.compile(r"^[a-f0-9]{12}$")


def _cmp_dir():
    return os.path.join(DATA_DIR, "compares")


def _can_fetch(rp, token, url):
    try:
        return rp.can_fetch(token, url)
    except Exception:
        return True


def compare_site(url):
    out = {"url": url, "host": _bare_host(url), "error": ""}
    res, code, _text = _readiness(url)
    if code != 200:
        out["error"] = res.get("error", "Could not review the page.")
        return out
    chk = {c["label"]: c for c in res["checks"]}
    out.update({"final_url": res["final_url"], "title": res["title"], "score": res["score"], "words": res["words"],
                "schema": res.get("schema") or {"items": 0, "types": [], "errors": 0},
                "counters": res.get("counters") or {"total": 0, "bad": 0},
                "opening": (chk.get("Clear opening paragraph") or {}).get("status", "fail"),
                "dated": (chk.get("Publish or update date") or {}).get("status") == "pass",
                "fails": res["counts"]["fail"], "warns": res["counts"]["warn"]})
    rp, robots = load_robots(url)
    out["robots_blocked"] = [label for label, _bid in CMP_BOTS if not _can_fetch(rp, label, url)]

    def live(bot):
        label, bid = bot
        r = http_get(url, BOT_BY_ID[bid][3])
        return label, bool(r["error"] or _is_challenge(r["html"]) or (r["status"] or 0) >= 400), r["ms"]

    with ThreadPoolExecutor(max_workers=3) as ex:
        lives = list(ex.map(live, CMP_BOTS[:3]))
    out["server_blocked"] = [label for label, bad, _ms in lives if bad]
    out["ms"] = lives[0][2]
    parts = urllib.parse.urlsplit(url)
    r = http_get(f"{parts.scheme}://{parts.netloc}/llms.txt", CHROME_UA, timeout=12, accept="text/plain,*/*")
    body = r["html"] or ""
    out["llms"] = bool(r["status"] == 200 and body.strip() and "<html" not in body[:3000].lower())
    out["sitemap"] = bool(robots.get("text") and re.search(r"(?im)^\s*sitemap\s*:", robots["text"]))
    return out


def run_compare(p):
    try:
        mine = _normalize_url(str(p.get("site", "")))
    except BlockedURL as e:
        return {"error": f"Your site: {e}"}, 400
    comps = []
    raw = p.get("competitors") or []
    if isinstance(raw, str):
        raw = raw.split("\n")
    for c in [str(x).strip() for x in raw if str(x).strip()][:5]:
        try:
            u = _normalize_url(c)
        except BlockedURL as e:
            return {"error": f"{c}: {e}"}, 400
        if _bare_host(u) != _bare_host(mine) and u not in comps:
            comps.append(u)
    if not comps:
        return {"error": "Add at least one competitor website that is different from yours."}, 400
    with ThreadPoolExecutor(max_workers=3) as ex:
        results = list(ex.map(compare_site, [mine] + comps))
    results[0]["you"] = True
    job = {"id": secrets.token_hex(6), "site": mine, "host": _bare_host(mine), "sites": results,
           "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    if storage_writable():
        d = _cmp_dir()
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, job["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(job, f)
        for old in _json_files_newest_first(d)[50:]:
            try:
                os.remove(old)
            except Exception:
                pass
    return job, 200


def list_compares():
    out = []
    for p in _json_files_newest_first(_cmp_dir())[:30]:
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
            out.append({"id": j.get("id"), "site": j.get("site"), "host": j.get("host"),
                        "checked_at": j.get("checked_at"), "count": len(j.get("sites") or [])})
        except Exception:
            pass
    return {"runs": out}


def load_compare(cid):
    if not CMP_ID_RE.match(cid or ""):
        return None
    try:
        with open(os.path.join(_cmp_dir(), cid + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ---------------------------------------------------------------- brand logos
BRAND_VARIANTS = ("light", "dark")
BRAND_MAX = 1024 * 1024
_BRAND_TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}


def _brand_dir():
    return os.path.join(DATA_DIR, "brand")


def _image_ext(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def brand_logo(variant):
    if variant not in BRAND_VARIANTS:
        return None, None
    for ext, mime in _BRAND_TYPES.items():
        p = os.path.join(_brand_dir(), f"logo-{variant}.{ext}")
        if os.path.exists(p):
            with open(p, "rb") as f:
                return f.read(), mime
    return None, None


def logo_data_uri(variant="light"):
    data, mime = brand_logo(variant)
    return f"data:{mime};base64,{base64.b64encode(data).decode()}" if data else ""


def _remove_logo_files(variant):
    for ext in _BRAND_TYPES:
        try:
            os.remove(os.path.join(_brand_dir(), f"logo-{variant}.{ext}"))
        except OSError:
            pass


def save_brand_logo(handler, variant):
    if variant not in BRAND_VARIANTS:
        return {"error": "Unknown logo type."}, 400
    if not storage_writable():
        return {"error": f"The server cannot write to {DATA_DIR}."}, 500
    try:
        length = int(handler.headers.get("Content-Length", 0))
    except ValueError:
        length = 0
    if length <= 0:
        return {"error": "The file is empty."}, 400
    if length > BRAND_MAX:
        return {"error": "The logo must be 1 MB or smaller."}, 413
    data = handler.rfile.read(length)
    ext = _image_ext(data)
    if not ext:
        return {"error": "Use a PNG, JPEG or WebP image."}, 400
    os.makedirs(_brand_dir(), exist_ok=True)
    _remove_logo_files(variant)
    with open(os.path.join(_brand_dir(), f"logo-{variant}.{ext}"), "wb") as f:
        f.write(data)
    save_settings({"brand_v": int(time.time())})
    return settings_public(), 200


def delete_brand_logo(variant):
    if variant in BRAND_VARIANTS:
        _remove_logo_files(variant)
        save_settings({"brand_v": int(time.time())})
    return settings_public(), 200


# ---------------------------------------------------------------- client reports
REPORT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{24,64}$")
SCAN_LABELS = {"fetch": "Page could not be fetched", "blocked": "Bot challenge page instead of content", "http": "HTTP error",
               "robots": "Blocked by robots.txt", "counters": "Animated counters show their starting value",
               "noindex": "Marked noindex", "thin": "Little readable text without JavaScript", "title": "No page title",
               "description": "No meta description", "schema": "No structured data", "schema_errors": "Structured data errors",
               "redirect": "Redirects"}
STAT_TAG = {"pass": ("ok", "Good"), "warn": ("warn", "Improve"), "fail": ("bad", "Fix")}
CMP_ROWS = [("access", "AI crawlers allowed (of 5 main AI bots)"), ("score", "AI readiness score"),
            ("words", "Words readable without JavaScript"), ("opening", "Opening paragraph"), ("schema", "Structured data"),
            ("schemaErr", "Structured data errors"), ("counters", "Animated counters"), ("dated", "Shows a publish or update date"),
            ("llms", "llms.txt"), ("sitemap", "Sitemap listed in robots.txt")]
REPORT_CSS = """
:root{--ink:#18181b;--muted:#71717a;--line:#e4e4e7;--soft:#f4f4f5;--accent:#c2410c;--brand:#e85800;--ok:#15803d;--ok-bg:#ecfdf3;--bad:#b91c1c;--bad-bg:#fef2f2;--warn:#a16207;--warn-bg:#fef8db;--na:#f4f4f5}
*{box-sizing:border-box}
body{margin:0;background:#f4f4f5;color:var(--ink);font:14px/1.55 "Instrument Sans",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased}
a{color:var(--accent)}
.bar{position:sticky;top:0;z-index:5;display:flex;justify-content:flex-end;gap:10px;padding:10px 16px;background:#18181b}
.bar a{color:#fff;background:var(--accent);text-decoration:none;font-weight:600;padding:7px 14px;border-radius:8px;font-size:14px}
.doc{max-width:900px;margin:24px auto;background:#fff;padding:48px 56px;border-radius:16px;border:1px solid var(--line)}
header.cover{border-bottom:2px solid var(--ink);padding-bottom:22px;margin-bottom:26px}
.agency{font-size:13px;color:var(--muted);font-weight:600;letter-spacing:.01em}
h1{font:800 32px/1.12 "Archivo","Instrument Sans",sans-serif;font-stretch:115%;margin:14px 0 6px;letter-spacing:-.01em}
.client{font-size:18px;font-weight:600}
.meta{color:var(--muted);font-size:13.5px;margin-top:4px}
h2{font:800 21px/1.25 "Archivo","Instrument Sans",sans-serif;font-stretch:110%;margin:38px 0 10px;break-after:avoid}
h3{font-size:15px;margin:22px 0 6px;break-after:avoid}
p{margin:6px 0}
.muted{color:var(--muted);font-size:13px}
.notes,.box{background:var(--soft);border-left:3px solid var(--brand);padding:14px 18px;border-radius:0 10px 10px 0;margin:8px 0}
.box p:first-child,.notes p:first-child{margin-top:0} .box p:last-child,.notes p:last-child{margin-bottom:0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-top:12px}
.tile{border:1px solid var(--line);border-radius:10px;padding:12px 14px;break-inside:avoid;border-top-width:4px}
.tile.ok{border-top-color:var(--ok)} .tile.warn{border-top-color:#d97706} .tile.bad{border-top-color:var(--bad)} .tile.na{border-top-color:var(--line)}
.tl{font-size:12px;color:var(--muted);font-weight:600} .tv{font:800 22px/1.25 "Archivo","Instrument Sans",sans-serif;font-stretch:110%;margin:2px 0} .ts{font-size:12px;color:var(--muted)}
table{border-collapse:collapse;width:100%;font-size:13px;margin:8px 0 4px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;color:var(--muted);background:var(--soft);font-weight:600}
tr{break-inside:avoid}
td.num{white-space:nowrap;font-variant-numeric:tabular-nums}
td.best{background:var(--ok-bg)} td.worst{background:var(--bad-bg)}
.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11.5px;font-weight:700;white-space:nowrap;background:var(--na);color:var(--muted)}
.tag.ok{background:var(--ok-bg);color:var(--ok)} .tag.bad{background:var(--bad-bg);color:var(--bad)} .tag.warn{background:var(--warn-bg);color:var(--warn)}
.url{word-break:break-all}
.brandlogo{display:block;height:24px;width:auto;margin:0 0 12px}
footer{margin-top:40px;padding-top:14px;border-top:1px solid var(--line);color:var(--muted);font-size:12px}
/* report parts */
.headline{font:700 19px/1.35 "Archivo","Instrument Sans",sans-serif;font-stretch:105%;margin:4px 0 18px;padding:14px 18px;border-left:5px solid var(--brand);background:var(--soft);border-radius:0 10px 10px 0}
.rpart{break-before:page;margin:56px 0 8px;padding:22px 0 16px;border-top:3px solid var(--ink)}
.rp-n{font-size:12px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--brand)}
.rp-t{font:800 28px/1.15 "Archivo","Instrument Sans",sans-serif;font-stretch:112%;margin:4px 0 6px;letter-spacing:-.01em}
.rp-i{color:var(--muted);font-size:14px;max-width:62ch}
.rpart + h2{margin-top:18px}
.inshort{margin-top:14px;padding:12px 16px;border:1px solid var(--line);border-radius:12px;background:#fff}
.inshort b{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.inshort ul{list-style:none;margin:6px 0 0;padding:0}
.inshort li{padding:5px 0;font-size:13.5px;break-inside:avoid}
table.rcard td{vertical-align:top;padding-top:9px;padding-bottom:9px}
table.rcard .rc-a{font-weight:700;width:150px}
table.rcard .rc-s{width:104px}
@media (max-width:640px){table.rcard tr{display:grid;grid-template-columns:auto 1fr;gap:0 10px;border-bottom:1px solid var(--line)} table.rcard td{display:block;border:0} table.rcard .rc-a,table.rcard .rc-s{width:auto} table.rcard td:nth-child(3){grid-column:1/-1;padding-top:0}}
ol.toc{list-style:none;padding:0;margin:8px 0;border-top:1px solid var(--line)}
ol.toc li{padding:7px 0;border-bottom:1px solid var(--line);font-weight:600}
ol.toc li span{display:inline-block;min-width:96px;color:var(--muted);font-weight:600;font-size:12.5px}
dl.terms{margin:10px 0;display:grid;grid-template-columns:170px 1fr;gap:8px 18px}
dl.terms dt{font-weight:700} dl.terms dd{margin:0;color:#3f3f46}
@media (max-width:640px){dl.terms{grid-template-columns:1fr} dl.terms dd{margin-bottom:6px}}
/* cover page */
.coverpage{min-height:1020px;display:flex;flex-direction:column;justify-content:space-between;break-after:page;margin-bottom:56px}
.coverpage .brandlogo{height:32px;margin:0}
.cv-mid{padding:60px 0 40px}
.cv-rule{width:80px;height:7px;background:var(--brand);border-radius:4px;margin:0 0 30px}
.coverpage h1{font-size:56px;line-height:1.02;margin:0 0 26px;font-stretch:118%;letter-spacing:-.015em;max-width:12ch}
.cv-client{font:700 26px/1.2 "Archivo","Instrument Sans",sans-serif;font-stretch:108%}
.cv-site{color:var(--muted);font-size:15px;margin-top:6px}
.cv-foot{display:grid;grid-template-columns:2fr 1fr 1fr;gap:20px;border-top:1px solid var(--line);padding-top:18px;color:var(--muted);font-size:12.5px}
.cv-foot strong{display:block;color:var(--ink);font-size:14px;margin-top:2px}
/* scorecard */
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin-top:12px}
.kpi{border:1px solid var(--line);border-radius:12px;padding:14px 16px;break-inside:avoid;display:flex;gap:14px;align-items:center}
.k-l{font-size:12px;color:var(--muted);font-weight:600}
.k-v{font:800 24px/1.15 "Archivo","Instrument Sans",sans-serif;font-stretch:110%;margin:2px 0}
.k-s{font-size:12px;color:var(--muted)}
.delta{font-size:12px;font-weight:700;margin-top:4px} .delta.up{color:var(--ok)} .delta.down{color:var(--bad)} .delta.flat{color:var(--muted)}
svg.dial{flex:none}
/* priorities: a ranked list, so it is numbered */
ol.prio{list-style:none;padding:0;margin:8px 0;counter-reset:p}
ol.prio li{position:relative;padding:12px 0 12px 42px;border-bottom:1px solid var(--line);break-inside:avoid}
ol.prio li::before{counter-increment:p;content:counter(p);position:absolute;left:0;top:12px;width:28px;height:28px;border-radius:8px;background:var(--ink);color:#fff;
  display:grid;place-items:center;font:800 13px/1 "Archivo","Instrument Sans",sans-serif}
ol.prio .ttl{font-weight:650;font-size:14.5px}
ol.prio .why{color:var(--muted);font-size:13px;margin-top:2px}
ol.prio .do{font-size:13.5px;margin-top:4px}
ol.prio .do b{color:var(--accent)}
/* details */
.agrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:8px;margin-top:10px}
.agent{border:1px solid var(--line);border-radius:10px;padding:8px 11px;display:flex;justify-content:space-between;gap:8px;align-items:center;font-size:13px;break-inside:avoid}
.agent.blocked{border-color:#fecaca;background:var(--bad-bg)}
.pagecard{border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:12px 0;break-inside:avoid}
.pagecard .ph{display:flex;gap:14px;align-items:center;margin-bottom:6px}
svg.chart{width:100%;height:auto;display:block;margin:8px 0 4px}
svg.chart text{font-family:"Instrument Sans",-apple-system,sans-serif}
h2 + .muted,h3 + .muted,h2 + p,.ph{break-after:avoid}
@page{size:A4;margin:14mm}
@media print{
  body{background:#fff}.bar{display:none}.doc{margin:0;padding:0;max-width:none;border:0;border-radius:0}
  .coverpage{min-height:255mm;margin:0}
  h2{margin-top:28px}
}
@media (max-width:700px){.doc{margin:0;padding:24px 18px;border-radius:0}.coverpage{min-height:auto}.coverpage h1{font-size:38px}.cv-foot{grid-template-columns:1fr}}
"""


def _reports_dir():
    return os.path.join(DATA_DIR, "reports")


def _latest_json(d, match):
    for p in _json_files_newest_first(d):
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
        except Exception:
            continue
        if match(j):
            return j
    return None


def _pct(n, t):
    return f"{round(100 * n / t)}%" if t else "–"


def _tag(tone, text):
    return f'<span class="tag {tone}">{_he(text)}</span>'


def _tile(label, value, sub, tone):
    return (f'<div class="tile {tone}"><div class="tl">{_he(label)}</div><div class="tv">{_he(value)}</div>'
            f'<div class="ts">{_he(sub)}</div></div>')


def _cmp_metrics(s):
    if s.get("error"):
        return None
    blocked = sorted(set((s.get("robots_blocked") or []) + (s.get("server_blocked") or [])))
    sc = s.get("schema") or {"items": 0, "types": [], "errors": 0}
    ct = s.get("counters") or {"total": 0, "bad": 0}
    op = s.get("opening")
    return {
        "access": (f"{5 - len(blocked)} of 5" + (f" (blocked: {', '.join(blocked)})" if blocked else ""), 5 - len(blocked)),
        "score": (f"{s.get('score', 0)}/100", s.get("score", 0)),
        "words": (f"{s.get('words', 0):,}", s.get("words", 0)),
        "opening": ({"pass": "Direct answer", "warn": "Needs work"}.get(op, "Missing"), {"pass": 2, "warn": 1}.get(op, 0)),
        "schema": ((f"{sc['items']}: " + ", ".join(sc.get("types") or [])) if sc.get("items") else "None", 1 if sc.get("items") else 0),
        "schemaErr": (str(sc.get("errors", 0)) if sc.get("items") else "–", -sc.get("errors", 0) if sc.get("items") else None),
        "counters": ((f"{ct['bad']} of {ct['total']} stuck at start" if ct.get("bad") else f"{ct['total']} show final values")
                     if ct.get("total") else "None", -ct.get("bad", 0) if ct.get("total") else None),
        "dated": ("Yes" if s.get("dated") else "No", 1 if s.get("dated") else 0),
        "llms": ("Yes" if s.get("llms") else "No", 1 if s.get("llms") else 0),
        "sitemap": ("Yes" if s.get("sitemap") else "No", 1 if s.get("sitemap") else 0),
    }


def _cite_insights(j):
    ok = [r for r in (j.get("results") or []) if not r.get("error") and r.get("brand")]
    comps = (ok[0].get("competitors") or []) if ok else []
    sov = [(f"{j.get('domain', '')} (you)", sum(1 for r in ok if r["brand"].get("mentioned")), sum(1 for r in ok if r["brand"].get("cited")))]
    for i, c in enumerate(comps):
        xs = [(r.get("competitors") or [])[i] for r in ok if len(r.get("competitors") or []) > i]
        sov.append((c.get("label", ""), sum(1 for x in xs if x.get("mentioned")), sum(1 for x in xs if x.get("cited"))))
    dom = j.get("domain", "")
    comp_domains = [c.get("domain") for c in comps if c.get("domain")]

    def whose(h):
        if _domain_match(h, dom):
            return "You"
        return "Competitor" if any(_domain_match(h, d) for d in comp_domains) else "Third party"

    hosts, opps = {}, {}
    for r in ok:
        for h in set(r.get("hosts") or []):
            hosts[h] = hosts.get(h, 0) + 1
            if not r["brand"].get("cited") and whose(h) == "Third party" and not _NOT_LISTING.search(h):
                opps[h] = opps.get(h, 0) + 1
    top = [(h, n, whose(h)) for h, n in sorted(hosts.items(), key=lambda x: -x[1])[:8]]
    return len(ok), sov, top, sorted(opps.items(), key=lambda x: -x[1])[:5]


_NOT_LISTING = re.compile(r"(^|\.)(google\.[a-z.]+|youtube\.com|youtu\.be|bing\.com|duckduckgo\.com|yahoo\.com|gstatic\.com|"
                         r"googleusercontent\.com|googleapis\.com|blogspot\.com|apple\.com|microsoft\.com|amazonaws\.com|cloudfront\.net|archive\.org)$", re.I)

REPORT_SECTIONS = [("cite", "Visibility in AI answers"), ("traffic", "AI traffic"), ("reviews", "Reviews"),
                   ("access", "AI crawler access"), ("readiness", "AI readiness"), ("scan", "Site scan"), ("speed", "Page speed"),
                   ("compare", "Competitors"), ("tasks", "Work plan"), ("monitor", "Monitoring history")]

# The report is read as a story: where you stand, whether it brings business, whether the site is ready, what we are doing.
REPORT_PARTS = [
    ("How AI answers about you", "What AI assistants such as ChatGPT, Gemini and Google AI say when buyers ask the questions this business wants to win.",
     ["Visibility in AI answers"]),
    ("Is it turning into business?", "Visits from AI assistants, Google search demand, and the reviews AI reads before it recommends someone.",
     ["AI traffic", "Search demand", "Reviews"]),
    ("Is the website ready for AI?", "Whether AI crawlers can reach the site, and how easy its pages are for AI to understand and quote.",
     ["AI crawler access", "AI readiness", "Site scan", "Page speed", "Competitors"]),
    ("What we did and what's next", "Work completed since the last report, what is planned, and what the automatic checks found.",
     ["Work plan", "Monitoring history"]),
    ("Appendix", "The full detail behind the numbers above.", ["All questions", "Questions tested"]),
]
REPORT_KPI_ORDER = ["AI visibility", "AI visits", "Review score", "Work completed", "AI crawler access", "AI readiness", "Site scan",
                    "Page speed", "Competitors"]
REPORT_TERMS = [
    ("AI visibility", "A score out of 100 for how often AI answers name the business, cite its website as a source, and describe it positively."),
    ("Named", "The AI answer mentions the business by name."),
    ("Cited", "The AI answer links to the business's website as one of its sources."),
    ("Share of voice", "Of all the answers tested, the share that name or cite each brand. It shows who AI talks about most in this market."),
    ("Visibility rate", "How often a question gets an answer that names the business when it is asked several times; AI answers vary from run to run."),
    ("AI crawler", "The robot an AI company uses to read websites, for example GPTBot for ChatGPT. If it is blocked, that AI cannot read the site."),
    ("robots.txt", "A file on the website that tells crawlers which pages they may read."),
    ("AI readiness", "A score out of 100 for how easy a page is for AI to understand and quote: clear headings, a direct opening answer, structured data and similar."),
    ("Structured data", "Hidden labels in a page's code (schema.org) that tell search engines and AI what the page is about, such as a business, a service or an FAQ."),
    ("AI visits", "Website visits that came from AI assistants such as ChatGPT, Perplexity or Gemini, measured in Google Analytics."),
    ("n/a", "The AI engine gave no answer in that test, usually a temporary problem at the provider."),
]
READY_ACTIONS = {
    "Clear opening paragraph": "Open the page with two or three sentences that answer its main question directly.",
    "One main heading": "Use one H1 heading that states what the page is about.",
    "Heading levels in order": "Keep headings in order (H1, then H2, then H3) without skipping levels.",
    "Section headings": "Split the content into sections with descriptive H2 headings.",
    "Question-style headings": "Phrase some headings as the questions customers ask.",
    "Readable paragraphs": "Split long paragraphs so each one makes a single point.",
    "Lists or tables": "Present steps, features and comparisons as lists or tables.",
    "Enough readable text": "Add useful text that is in the page's HTML, not loaded only by JavaScript.",
    "Animated counters": "Make animated counters show their final value in the HTML.",
    "Concrete numbers": "Add specific facts such as years in business, projects completed or price ranges.",
    "Contact details as text": "Show the phone number and address as plain text.",
    "Publish or update date": "Show a 'Last updated' date and add dateModified to the structured data.",
    "Author shown": "Name the author, with a short bio.",
    "Structured data": "Add Organization or LocalBusiness structured data, or fix its errors.",
    "Page title": "Write a descriptive title of about 50 to 60 characters.",
    "Meta description": "Write a one-sentence meta description of the page.",
    "Can be indexed": "Remove noindex if the page should appear in search and AI answers.",
    "Image descriptions": "Add alt text that describes each image.",
    "Internal links": "Link to related pages on the site.",
}
SCAN_ACTIONS = {
    "fetch": "Find out why these pages don't load (server errors or timeouts) and fix them.",
    "blocked": "Ask the host or Cloudflare to stop showing bot challenges to verified AI crawlers.",
    "http": "Fix these pages or redirect them to working ones.",
    "robots": "Allow AI crawlers to read these pages in robots.txt.",
    "counters": "Make animated counters show their final value in the HTML.",
    "noindex": "Remove noindex from pages that should be found.",
    "thin": "Add more readable text, and make sure content isn't loaded only by JavaScript.",
    "title": "Give every page a descriptive title.",
    "description": "Add a one-sentence meta description to these pages.",
    "schema": "Add structured data to these pages.",
    "schema_errors": "Fix the structured data errors (see the Structured data page).",
}
CMP_ACTIONS = {
    "access": "Allow the blocked AI crawlers.", "score": "Work through the AI readiness items in this report.",
    "words": "Add more readable text to the page.", "opening": "Open the page with a direct two- or three-sentence answer.",
    "schema": "Add structured data.", "schemaErr": "Fix the structured data errors.",
    "counters": "Make animated counters show their final value in the HTML.", "dated": "Show a 'Last updated' date.",
    "llms": "Publish an llms.txt file (the llms.txt page can draft one).", "sitemap": "List the sitemap in robots.txt.",
}


def _dial(score, size=60, good=75, fair=50):
    if score is None:
        return ""
    color = "#15803d" if score >= good else "#d97706" if score >= fair else "#b91c1c"
    r = 26
    c = 2 * 3.14159265 * r
    off = c * (1 - max(0, min(100, score)) / 100)
    return (f'<svg class="dial" width="{size}" height="{size}" viewBox="0 0 64 64" aria-hidden="true">'
            f'<circle cx="32" cy="32" r="{r}" fill="none" stroke="#f0f0f2" stroke-width="7"/>'
            f'<circle cx="32" cy="32" r="{r}" fill="none" stroke="{color}" stroke-width="7" stroke-linecap="round" '
            f'stroke-dasharray="{c:.1f}" stroke-dashoffset="{off:.1f}" transform="rotate(-90 32 32)"/>'
            f'<text x="32" y="38" text-anchor="middle" font-family="Archivo, Instrument Sans, sans-serif" font-weight="800" '
            f'font-size="17" fill="#18181b">{score}</text></svg>')


def _delta(cur, prev, prev_date, higher_better=True):
    if cur is None or prev is None:
        return ""
    d = cur - prev
    if d == 0:
        return f'<div class="delta flat">No change since {_he(prev_date)}</div>'
    good = (d > 0) == higher_better
    return f'<div class="delta {"up" if good else "down"}">{"+" if d > 0 else "−"}{abs(d)} since {_he(prev_date)}</div>'


def _kpi(label, value, sub, delta="", dial=""):
    head = f'<div class="k-l">{_he(label)}</div>' + ("" if dial else f'<div class="k-v">{_he(value)}</div>')
    return f'<div class="kpi">{dial}<div>{head}<div class="k-s">{_he(sub)}</div>{delta}</div></div>'


def _trend_svg(points):
    n = len(points)
    if n < 2:
        return ""
    W, H, L, R, T, B = 640, 180, 34, 18, 24, 28
    pw, ph = W - L - R, H - T - B
    xs = [L + i * pw / (n - 1) for i in range(n)]
    ys = [T + ph * (1 - s / 100) for _d, s in points]
    grid = "".join(f'<line x1="{L}" x2="{W - R}" y1="{T + ph * (1 - g / 100):.1f}" y2="{T + ph * (1 - g / 100):.1f}" stroke="#ececef"/>'
                   f'<text x="{L - 8}" y="{T + ph * (1 - g / 100) + 4:.1f}" text-anchor="end" font-size="10" fill="#a1a1aa">{g}</text>'
                   for g in (0, 50, 100))
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" fill="#e85800" stroke="#fff" stroke-width="2"/>'
                   f'<text x="{x:.1f}" y="{y - 10:.1f}" text-anchor="middle" font-size="11.5" font-weight="700" fill="#18181b">{sc}</text>'
                   for x, y, (_d, sc) in zip(xs, ys, points))
    dates = (f'<text x="{xs[0]:.1f}" y="{H - 6}" font-size="10.5" fill="#71717a">{_he(points[0][0][:10])}</text>'
             f'<text x="{xs[-1]:.1f}" y="{H - 6}" text-anchor="end" font-size="10.5" fill="#71717a">{_he(points[-1][0][:10])}</text>')
    return (f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="AI visibility score over time">{grid}'
            f'<polyline points="{line}" fill="none" stroke="#e85800" stroke-width="2.5" stroke-linejoin="round"/>{dots}{dates}</svg>')


def _eng_label(m):
    """Readable engine name for reports: app engines by name, API models as 'GPT 4o mini', 'Claude haiku 4.5'."""
    if m in DFS_ENGINES:
        return DFS_ENGINES[m]
    words = [w for w in re.split(r"[-_ ]+", str(m).split("/")[-1].split(":")[0]) if w]
    out = " ".join(w.upper() if w.lower() in ("gpt", "ai", "r1", "v3") else w for w in words) or str(m)
    return out[:1].upper() + out[1:]


def _chg_txt(v):
    return "" if v is None else f"{'+' if v > 0 else ''}{v}%"


def _rates_html(r):
    if not r or (r.get("runs") or 0) < 2 or not r.get("rows"):
        return ""
    eng = r.get("engines") or []
    head = "".join(f"<th>{_he(_eng_label(m))}</th>" for m in eng)
    cell = lambda c: f'<td class="num">{round(100 * c["named"] / c["total"])}%</td>' if c and c.get("total") else '<td class="num">–</td>'
    rows = "".join(f'<tr><td>{_he(x["prompt"])}</td>{"".join(cell(x["cells"].get(m)) for m in eng)}'
                   f'{cell({"named": x["named_tests"], "total": x["tests"]})}</tr>' for x in r["rows"][:25])
    return (f'<h3>Visibility rate by question</h3><p class="muted">How often each question named the business across {r["runs"]} tests, '
            f'{_he(r.get("from", ""))} to {_he(r.get("to", ""))}. AI answers vary between runs, so a rate is more reliable than one result.</p>'
            f'<div style="overflow-x:auto"><table><thead><tr><th>Question</th>{head}<th>Any engine</th></tr></thead><tbody>{rows}</tbody></table></div>')


def _work_plan_html(tasks, since):
    if not tasks:
        return '<p class="muted">No tasks yet. Refresh the dashboard to turn the checks into a work plan.</p>'
    prio = {"high": 0, "medium": 1, "low": 2}
    done = sorted([t for t in tasks if t["status"] == "completed" and (not since or (t.get("updated_at") or "")[:10] >= since)],
                  key=lambda t: t.get("updated_at", ""), reverse=True)
    doing = [t for t in tasks if t["status"] in ("in_progress", "in_review")]
    nxt = sorted([t for t in tasks if t["status"] == "pending"], key=lambda t: (prio.get(t.get("priority"), 1), t.get("created_at", "")))
    li = lambda t, extra="": f'<li><div class="ttl">{extra}{_he(t["title"])}</div>' + (f'<div class="why">{_he(t["why"])}</div>' if t.get("why") else "") + "</li>"
    out = f'<p class="muted">{plural_py(len(done), "task")} completed{" since " + _he(since) if since else ""}, {len(doing)} in progress, {len(nxt)} still to do.</p>'
    if done:
        out += '<h3>Completed</h3><ol class="prio">' + "".join(
            li(t, _tag("ok", "Verified fixed") + " " if t.get("auto_closed") else _tag("ok", "Done") + " ") for t in done[:15]) + "</ol>"
    if doing:
        out += '<h3>In progress</h3><ol class="prio">' + "".join(li(t, _tag("na", "In review" if t["status"] == "in_review" else "In progress") + " ") for t in doing[:15]) + "</ol>"
    if nxt:
        out += '<h3>Next up</h3><ol class="prio">' + "".join(
            li(t, _tag("bad" if t.get("priority") == "high" else "warn" if t.get("priority") == "medium" else "na", (t.get("priority") or "medium").capitalize()) + " ")
            for t in nxt[:10]) + "</ol>"
    return out


def render_report(proj, agency, contact, opts, data, prev, created_label):
    secs, full = opts["sections"], opts["detail"] == "full"
    pdate = ((prev or {}).get("created_at") or "")[:10]
    pm = (prev or {}).get("metrics") or {}
    findings, kpis, body, metrics = [], [], [], {}
    card = []  # (area, status, plain-language sentence, section title): the report card and each part's "In short" box
    headline = ""
    order = {"fail": 0, "warn": 1, "pass": 2}

    def find(sev, title, why, action):
        findings.append((sev, title, why, action))

    if "access" in secs:
        access = data.get("access")
        lives = [a.get("live") for a in (access or {}).get("agents") or [] if a.get("live")]
        if access and access.get("browser_error") and not access.get("browser_status") and lives and all(x.get("error") for x in lives):
            kpis.append(_kpi("AI crawler access", "–", "The website did not respond"))
            card.append(("AI crawler access", "na", "Could not be checked: the website did not respond when this report was made.", "AI crawler access"))
            find("high", "The website did not respond when this report was made",
                 "Neither a normal browser nor the AI crawlers could load the homepage, so crawler access could not be checked.",
                 "Check that the site is online, then create the report again.")
        elif access:
            agents = access["agents"]
            ok_n = sum(1 for a in agents if a["verdict"] == "allowed")
            blocked = [a["token"] for a in agents if a["verdict"] in ("blocked_robots", "blocked_server")]
            unv = [a["token"] for a in agents if a["verdict"] == "unverified"]
            fwn = access.get("firewall") or "The site's firewall"
            if unv and not blocked:
                card.append(("AI crawler access", "na", f"robots.txt allows every AI crawler, but {fwn} blocks our test server, so live access "
                             "couldn't be confirmed. Check its AI crawler settings.", "AI crawler access"))
                kpis.append(_kpi("AI crawler access", "Not confirmed", f"robots.txt allows all; {fwn} blocks our test server"))
                find("medium", f"Confirm AI crawlers get past {fwn}",
                     f"robots.txt allows every AI crawler, but {fwn} refused every test request from our server, even a normal browser, "
                     "so we can't see what real AI crawlers receive. Real crawlers are recognised by their IP addresses and may get through.",
                     firewall_advice())
            else:
                metrics["access"] = ok_n
                st_ = "good" if not blocked else "bad" if set(blocked) & MAJOR_BOTS else "work"
                card.append(("AI crawler access", st_, "Every AI crawler checked can read the site." if not blocked else
                             f"{ok_n} of {len(agents)} AI crawlers can read the site. Blocked: {', '.join(blocked)}.", "AI crawler access"))
                kpis.append(_kpi("AI crawler access", f"{ok_n} of {len(agents)}", "AI crawlers can read the site", _delta(ok_n, pm.get("access"), pdate)))
            for a in agents:
                if a["verdict"] == "blocked_robots":
                    find("high", f"{a['token']} ({a['company']}) is blocked by robots.txt", f"Used for: {a['purpose']}.",
                         f"Allow {a['token']} in robots.txt. The AI access page can generate the rules.")
                elif a["verdict"] == "blocked_server":
                    find("high", f"{a['token']} ({a['company']}) is blocked by the server", "It receives an error or a bot challenge page instead of the content.",
                         f"Ask the host or Cloudflare to allow {a['token']}, for example with a rule for verified AI crawlers.")
            if full:
                cells = "".join(f'<div class="agent{" blocked" if a["verdict"] in ("blocked_robots", "blocked_server") else ""}"><span><strong>{_he(a["token"])}</strong> '
                                f'<span class="muted">{_he(a["company"])}</span></span>'
                                f'{_tag("ok", "Allowed") if a["verdict"] == "allowed" else _tag("warn", "Not confirmed") if a["verdict"] == "unverified" else _tag("bad", "Blocked")}</div>'
                                for a in agents)
                body.append(("AI crawler access", '<p class="muted">Whether each AI crawler may read the site (robots.txt) and actually receives '
                             'the page from the server, checked when this report was created.</p>' + f'<div class="agrid">{cells}</div>'))
        else:
            kpis.append(_kpi("AI crawler access", "–", "Could not be checked"))
            card.append(("AI crawler access", "na", "Could not be checked this time.", "AI crawler access"))

    if "readiness" in secs:
        readies = [r for r in (data.get("readies") or []) if r]
        if readies:
            avg = round(sum(r["score"] for r in readies) / len(readies))
            metrics["readiness"] = avg
            sub = f"average of {plural_py(len(readies), 'page')}" if len(readies) > 1 else "page reviewed"
            kpis.append(_kpi("AI readiness", f"{avg}/100", sub, _delta(avg, pm.get("readiness"), pdate), dial=_dial(avg)))
            weak = min(readies, key=lambda r: r["score"])
            card.append(("Page content", "good" if avg >= 80 else "work" if avg >= 60 else "bad",
                         f"Pages score {avg}/100 for how easy they are for AI to understand and quote"
                         + (f"; the weakest is {urllib.parse.urlsplit(weak['final_url'] or weak['url']).path or '/'} ({weak['score']})." if len(readies) > 1 else "."),
                         "AI readiness"))
            seen = set()
            for r in readies:
                path = urllib.parse.urlsplit(r["final_url"] or r["url"]).path or "/"
                for c in sorted([c for c in r["checks"] if c["status"] != "pass"], key=lambda c: order[c["status"]]):
                    if c["label"] in seen:
                        continue
                    seen.add(c["label"])
                    find("high" if c["status"] == "fail" else "medium", f"{c['label']} (on {path})", c["detail"], READY_ACTIONS.get(c["label"], ""))
            if full:
                cards = ""
                for r in readies:
                    bad = sorted([c for c in r["checks"] if c["status"] != "pass"], key=lambda c: order[c["status"]])
                    passed = sum(1 for c in r["checks"] if c["status"] == "pass")
                    rows = "".join(f'<tr><td style="width:84px">{_tag(*STAT_TAG[c["status"]])}</td><td><strong>{_he(c["label"])}</strong>'
                                   f'<div class="muted">{_he(c["detail"])}</div></td></tr>' for c in bad)
                    cards += (f'<div class="pagecard"><div class="ph">{_dial(r["score"], 56)}<div><strong class="url">{_he(r["final_url"] or r["url"])}</strong>'
                              f'<div class="muted">{_he(r["title"])}</div></div></div>'
                              + (f'<table><tbody>{rows}</tbody></table>' if rows else "")
                              + f'<p class="muted">{plural_py(passed, "check")} passed.</p></div>')
                body.append(("AI readiness", '<p class="muted">How easy each page is for AI tools to understand and quote, as GPTBot receives it.</p>' + cards))
        else:
            kpis.append(_kpi("AI readiness", "–", "Could not be checked"))

    if "scan" in secs:
        scan = data.get("scan")
        if scan:
            res = scan.get("results") or []
            t = len(res)
            e = sum(1 for r in res if r.get("level") == "error")
            w = sum(1 for r in res if r.get("level") == "warning")
            metrics["scan_errors"] = e
            sdate = (scan.get("started_at") or "")[:10]
            kpis.append(_kpi("Site scan", f"{e} with errors", f"{w} with warnings, of {plural_py(t, 'page')} ({sdate})",
                             _delta(e, pm.get("scan_errors"), pdate, higher_better=False)))
            card.append(("Site health", "good" if not e else "work" if t and e / t <= 0.1 else "bad",
                         f"{e} of {t} pages have errors and {w} have warnings when an AI crawler reads them." if e or w
                         else f"No problems on the {plural_py(t, 'page')} checked.", "Site scan"))
            codes = {}
            for r in res:
                for i in r.get("issues") or []:
                    c = codes.setdefault(i["code"], [i["level"], 0])
                    c[1] += 1
            ranked = sorted(codes.items(), key=lambda x: ({"error": 0, "warning": 1}.get(x[1][0], 2), -x[1][1]))
            for code, (lvl, n) in ranked:
                if lvl in ("error", "warning") and code != "redirect":
                    find("high" if lvl == "error" else "medium", f"{SCAN_LABELS.get(code, code)}: {n} of {t} pages",
                         f"Found by the site scan on {sdate}.", SCAN_ACTIONS.get(code, ""))
            if full:
                lvl_tag = {"error": ("bad", "Error"), "warning": ("warn", "Warning"), "info": ("na", "Info")}
                irows = "".join(f'<tr><td>{_tag(*lvl_tag.get(lvl, ("na", lvl)))}</td><td>{_he(SCAN_LABELS.get(code, code))}</td><td class="num">{n} of {t}</td></tr>'
                                for code, (lvl, n) in ranked) or '<tr><td colspan="3">No issues found.</td></tr>'
                worst = [r for r in res if r.get("level") == "error"][:15]
                prow = "".join(f'<tr><td class="url">{_he(r["url"])}</td><td class="muted">{_he("; ".join(i["msg"] for i in r.get("issues") or [] if i["level"] == "error"))}</td></tr>' for r in worst)
                body.append(("Site scan", f'<p class="muted">{plural_py(t, "page")} checked as {_he(scan.get("bot_label") or "an AI crawler")} on {_he(sdate)}.</p>'
                             f'<h3>Issues by type</h3><table><thead><tr><th>Level</th><th>Issue</th><th>Pages</th></tr></thead><tbody>{irows}</tbody></table>'
                             + (f'<h3>Pages with errors</h3><table><thead><tr><th>Page</th><th>Errors</th></tr></thead><tbody>{prow}</tbody></table>' if worst else "")))
        else:
            kpis.append(_kpi("Site scan", "–", "No scan yet"))

    if "cite" in secs:
        cites = data.get("cites") or []
        if cites:
            cite = cites[0]
            summ = cite.get("summary") or cite_summary(cite)
            n, sov, top, opps = _cite_insights(cite)
            score = summ.get("score")
            metrics["visibility"] = score
            kpis.append(_kpi("AI visibility", f"{score}/100" if score is not None else "–",
                             f"named on {summ['named_q']} of {summ['questions']} questions" if summ.get("questions") else f"cited in {_pct(summ['cited'], summ['answers'])} of AI answers",
                             _delta(score, pm.get("visibility"), pdate), dial=_dial(score, good=50, fair=20)))
            if summ["answers"] and summ["cited"] / summ["answers"] < 0.3:
                find("high", "AI assistants rarely cite the site", f"Cited as a source in {summ['cited']} of {summ['answers']} answers to customer questions.",
                     "Add pages that answer customer questions directly, and get listed on the sites AI cites most.")
            for h, c in opps[:3]:
                find("medium", f"Not yet listed on {h}", f"AI assistants cited {h} in {c} answers where this site was not cited.",
                     f"Get listed, reviewed or mentioned on {h}.")
            a_main, a_table, a_info = _audit_html(cite, parts=True)
            mine_n = sov[0][1] if sov else 0
            more = [_strip_dom(lab) for lab, m_, _c in sorted(sov[1:], key=lambda x: -x[1]) if m_ > mine_n]
            if n:
                headline = f'AI assistants named {proj["name"]} in {mine_n} of {n} answers ({_pct(mine_n, n)})'
                if len(sov) > 1:
                    headline += (f'; {_join_and(more[:3])} {"was" if len(more) == 1 else "were"} named more often.' if more
                                 else ", more often than any competitor tracked.")
                elif a_info and a_info["rivals"]:
                    rv_ = [x for x, _c in a_info["rivals"]]
                    headline += f'; {_join_and(rv_)} {"was" if len(rv_) == 1 else "were"} named on more questions.'
                else:
                    headline += "."
            if score is not None:
                card.append(("AI answers", "good" if score >= 50 else "work" if score >= 20 else "bad",
                             f"Visibility score {score}/100. " + headline.replace(f"AI assistants named {proj['name']}", "Named"), "Visibility in AI answers"))
            if full:
                pts = [(c.get("started_at") or "", (c.get("summary") or cite_summary(c)).get("score")) for c in reversed(cites)]
                pts = [(d, sc) for d, sc in pts if sc is not None]
                qs = "".join(f"<li>{_he(q)}</li>" for q in cite.get("prompts") or [])
                srows = "".join(f'<tr><td><strong>{_he(lab)}</strong></td><td class="num">{m} ({_pct(m, n)})</td><td class="num">{c} ({_pct(c, n)})</td></tr>' for lab, m, c in sov)
                trows = "".join(f'<tr><td>{_he(h)}</td><td class="num">{c} of {n}</td><td>{_he({"Third party": "Other website", "You": "Your site"}.get(w, w))}</td></tr>' for h, c, w in top)
                body.append(("Visibility in AI answers",
                             f'<p class="muted">{n} answers from {len(cite.get("models") or [])} AI models with live web search, tested on '
                             f'{_he((cite.get("started_at") or "")[:10])}. The AI visibility score gives up to 40 points when an answer names the business, '
                             'up to 40 when it cites the site, and up to 20 for positive wording.</p>'
                             + a_main + _gaps_html(cite)
                             + f'<h3>Share of voice</h3><p class="muted">Share of all answers that name or cite each brand.</p>'
                             f'<table><thead><tr><th>Brand</th><th>Named in answers</th><th>Cited as a source</th></tr></thead><tbody>{srows}</tbody></table>'
                             + (f'<h3>Sources AI cited most</h3><p class="muted">The websites AI relied on most. Third-party sites here are where a listing, '
                                'review or mention helps most.</p><table><thead><tr><th>Website</th><th>Cited in</th><th>Whose site</th></tr></thead>'
                                f'<tbody>{trows}</tbody></table>' if top else "")
                             + _rates_html(data.get("rates"))
                             + (f'<h3>Score over time</h3>{_trend_svg(pts)}' if len(pts) >= 2 else "")))
                if a_table:
                    body.append(("All questions", a_table))
                elif qs:
                    body.append(("Questions tested", f"<ul>{qs}</ul>"))
        else:
            kpis.append(_kpi("AI visibility", "–", "No citation test yet"))
            card.append(("AI answers", "na", "No AI answer test has been run yet.", "Visibility in AI answers"))

    if "compare" in secs:
        cmpj = data.get("cmpj")
        if cmpj:
            sites = cmpj.get("sites") or []
            ms = [_cmp_metrics(x) for x in sites]
            mine, behind = (ms[0] if ms else None), []
            if mine:
                for key, label in CMP_ROWS:
                    if mine[key][1] is None:
                        continue
                    better = [(x["host"], m[key][0]) for x, m in zip(sites[1:], ms[1:]) if m and m[key][1] is not None and m[key][1] > mine[key][1]]
                    if better:
                        behind.append((key, label, mine[key][0], better))
            metrics["behind"] = len(behind)
            kpis.append(_kpi("Competitors", f"Behind on {len(behind)}", f"of {len(CMP_ROWS)} checks, against {plural_py(len(sites) - 1, 'competitor')}",
                             _delta(len(behind), pm.get("behind"), pdate, higher_better=False)))
            card.append(("Against competitors", "good" if len(behind) <= 1 else "work" if len(behind) <= 4 else "bad",
                         f"At least one competitor's website does better on {len(behind)} of {len(CMP_ROWS)} AI-related checks." if behind
                         else "The website matches or beats the competitors on every check.", "Competitors"))
            for key, label, yours, better in behind[:4]:
                find("medium", f"Competitors are ahead: {label}", f"This site: {yours}. " + "; ".join(f"{h}: {v}" for h, v in better) + ".", CMP_ACTIONS.get(key, ""))
            if full:
                head = "".join(f'<th>{"This site: " if x.get("you") else ""}{_he(x["host"])}</th>' for x in sites)
                rows = ""
                for key, label in CMP_ROWS:
                    vals = [m[key][1] for m in ms if m and m[key][1] is not None]
                    best, worst = (max(vals), min(vals)) if vals else (None, None)
                    cells = ""
                    for m in ms:
                        if not m:
                            cells += "<td>–</td>"
                            continue
                        v = m[key][1]
                        cls = "" if v is None or best == worst else "best" if v == best else "worst" if v == worst else ""
                        cells += f'<td class="{cls}">{_he(m[key][0])}</td>'
                    rows += f'<tr><td class="muted">{_he(label)}</td>{cells}</tr>'
                body.append(("Competitors", f'<p class="muted">Checked on {_he((cmpj.get("checked_at") or "")[:10])}. Best result per row in green, weakest in red.</p>'
                             f'<div style="overflow-x:auto"><table><thead><tr><th>Check</th>{head}</tr></thead><tbody>{rows}</tbody></table></div>'))
        else:
            kpis.append(_kpi("Competitors", "–", "No comparison yet"))

    if "monitor" in secs and full:
        runs = (data.get("runs") or [])[:8]
        if runs:
            kinds = {"worse": ("bad", "Worse"), "better": ("ok", "Better"), "same": ("na", "Same"), "info": ("na", "Note")}
            items = ""
            for r in runs:
                lis = "".join(f'<tr><td style="width:84px">{_tag(*kinds.get(c["kind"], ("na", c["kind"])))}</td><td>{_he(c["text"])}</td></tr>' for c in r.get("changes") or [])
                items += f'<h3>{_he(r["at"][:16])}</h3><p class="muted">{_he(r.get("summary") or "")}</p><table><tbody>{lis}</tbody></table>'
            body.append(("Monitoring history", '<p class="muted">Automatic checks, each compared with the one before it.</p>' + items))

    if "traffic" in secs:
        tr = data.get("traffic") or {}
        g4, gs = tr.get("ga4"), tr.get("gsc")
        if g4:
            metrics["ai_visits"] = g4["ai_sessions"]
            kpis.append(_kpi("AI visits", f'{g4["ai_sessions"]:,}', f'from AI assistants, last {tr.get("days")} days',
                             _delta(g4["ai_sessions"], pm.get("ai_visits"), pdate)))
            chg = g4.get("ai_change")
            card.append(("Visits from AI", "good" if chg is None or chg >= 0 else "work",
                         f'{g4["ai_sessions"]:,} website visits came from AI assistants in the last {tr.get("days")} days'
                         + (f' ({_chg_txt(chg)} on the period before)' if chg is not None else "")
                         + (f', leading to {g4["key_events"]} enquiries or other key actions.' if g4.get("key_events") else "."), "AI traffic"))
            if full:
                rows = "".join(f'<tr><td>{_he(e["name"])}</td><td class="num">{e["sessions"]:,}</td><td class="num">{_he(_chg_txt(e["change"]) or ("new" if not e["prev"] else ""))}</td>'
                               f'<td class="num">{e["key_events"]}</td></tr>' for e in g4["engines"])
                pages = "".join(f'<tr><td>{_he(x["page"])}</td><td class="num">{x["sessions"]}</td><td class="num">{x["key_events"]}</td></tr>' for x in g4["pages"][:8])
                share = f', {g4["share"]}% of all visits' if g4.get("share") is not None else ""
                body.append(("AI traffic", f'<p>In the last {tr.get("days")} days AI assistants sent <strong>{g4["ai_sessions"]:,} visits</strong>{share}'
                             f'{" (" + _chg_txt(g4["ai_change"]) + " on the period before)" if g4.get("ai_change") is not None else ""}, with '
                             f'{g4["key_events"]} key events{(" and revenue of " + format(g4["revenue"], ",")) if g4.get("revenue") else ""}. '
                             f'From Google Analytics, refreshed {_he((tr.get("fetched_at") or "")[:10])}; visits from apps without a referrer are counted as direct, so this is a minimum.</p>'
                             + (f'<table><thead><tr><th>Assistant</th><th>Visits</th><th>Change</th><th>Key events</th></tr></thead><tbody>{rows}</tbody></table>' if rows else "")
                             + (f'<h3>Pages AI sends visitors to</h3><table><thead><tr><th>Page</th><th>Visits</th><th>Key events</th></tr></thead><tbody>{pages}</tbody></table>' if pages else "")))
        else:
            kpis.append(_kpi("AI visits", "–", "Google Analytics not connected"))
            card.append(("Visits from AI", "na", "Google Analytics is not connected yet, so visits from AI assistants can't be measured.", "AI traffic"))
        if gs and full:
            qrows = "".join(f'<tr><td>{_he(q["key"])}</td><td class="num">{q["clicks"]}</td><td class="num">{q["impressions"]:,}</td><td class="num">{q["position"]}</td></tr>'
                            for q in (gs.get("questions") or [])[:10])
            body.append(("Search demand", f'<p>Google Search, {_he(gs["from"])} to {_he(gs["to"])}: {gs["clicks"]:,} clicks'
                         f'{" (" + _chg_txt(gs["clicks_change"]) + ")" if gs.get("clicks_change") is not None else ""}, {gs["impressions"]:,} impressions, '
                         f'average position {gs["position"]}.</p>'
                         + (f'<h3>Question-style searches</h3><p class="muted">The kind of questions people also ask AI assistants; good topics for pages that answer them.</p>'
                            f'<table><thead><tr><th>Search</th><th>Clicks</th><th>Impressions</th><th>Position</th></tr></thead><tbody>{qrows}</tbody></table>' if qrows else "")))

    if "reviews" in secs:
        rv = data.get("reviews") or {}
        sm = rv.get("summary") or {}
        if sm:
            g, tp, w, th = rv.get("google") or {}, rv.get("trustpilot") or {}, rv.get("web") or {}, rv.get("themes") or {}
            sub = ", ".join(x for x in (f'Google {g["rating"]} ({g.get("count") or 0})' if g.get("rating") else "",
                                        f'Trustpilot {tp["rating"]} ({tp.get("count") or 0})' if tp.get("rating") else "") if x) or "ratings"
            if sm.get("score") is not None:
                metrics["reviews"] = sm["score"]
                kpis.append(_kpi("Review score", f'{sm["score"]}/100', sub, _delta(sm["score"], pm.get("reviews"), pdate), dial=_dial(sm["score"], good=85, fair=70)))
                card.append(("Reviews", "good" if sm["score"] >= 85 else "work" if sm["score"] >= 70 else "bad",
                             ("Rated " + _join_and([f'{r_["rating"]} on {nm} ({r_.get("count") or 0} reviews)' for nm, r_ in (("Google", g), ("Trustpilot", tp)) if r_.get("rating")])
                              + "." if g.get("rating") or tp.get("rating") else f'Review score {sm["score"]}/100.'), "Reviews"))
            if g.get("rating") is not None and g["rating"] < 4.2:
                find("high", f'The Google rating is {g["rating"]} from {g.get("count") or 0} reviews',
                     "AI assistants favour well-rated businesses when they recommend local providers.",
                     "Fix the issues behind recent low ratings, then ask happy customers for reviews.")
            unrep = [i for i in g.get("items") or [] if (i.get("rating") or 5) <= 3 and not i.get("replied")]
            if unrep:
                find("medium", f'{plural_py(len(unrep), "negative Google review")} without a reply',
                     "Unanswered complaints are read by customers and AI tools.", "Reply to each one publicly and offer to resolve the issue.")
            if full:
                lst = lambda xs: "".join(f"<li>{_he(x)}</li>" for x in xs or []) or "<li>None stood out.</li>"
                rrows = "".join(f'<tr><td>{n}</td><td class="num">{s["rating"]}</td><td class="num">{s.get("count") or 0}</td></tr>'
                                for n, s in (("Google", g), ("Trustpilot", tp)) if s.get("rating"))
                webp = (f'<p>Across the web: {w["total"]:,} mentions, of which {w["positive"]:,} positive, {w["negative"]:,} negative and '
                        f'{w["forums"]:,} in forums.</p>') if w.get("total") else ""
                body.append(("Reviews", f'<p class="muted">Checked {_he((rv.get("at") or "")[:10])}. AI assistants read review platforms when they decide who to recommend.</p>'
                             + (f'<table><thead><tr><th>Platform</th><th>Rating</th><th>Reviews</th></tr></thead><tbody>{rrows}</tbody></table>' if rrows else "")
                             + (f'<h3>What customers praise</h3><ul>{lst(th.get("praise"))}</ul><h3>What they complain about</h3><ul>{lst(th.get("complaints"))}</ul>' if th else "")
                             + webp))
        else:
            kpis.append(_kpi("Review score", "–", "Not checked yet"))
            card.append(("Reviews", "na", "Reviews have not been checked yet.", "Reviews"))

    if "speed" in secs:
        sp = data.get("speed") or {}
        if sp.get("score") is not None:
            metrics["speed"] = sp["score"]
            kpis.append(_kpi("Page speed", f'{sp["score"]}/100', "mobile, homepage, Google PageSpeed",
                             _delta(sp["score"], pm.get("speed"), pdate), dial=_dial(sp["score"], good=90, fair=50)))
            lcp = (sp.get("metrics") or {}).get("Largest Contentful Paint")
            card.append(("Page speed", "good" if sp["score"] >= 90 else "work" if sp["score"] >= 50 else "bad",
                         f'The homepage scores {sp["score"]}/100 for speed on phones' + (f'; the main content takes {lcp} to appear.' if lcp else "."), "Page speed"))
            tips = "; ".join(o["title"] for o in (sp.get("opportunities") or [])[:3])
            if sp["score"] < 90:
                find("high" if sp["score"] < 50 else "medium", f'Mobile page speed is {sp["score"]}/100',
                     "; ".join(f"{k}: {v}" for k, v in (sp.get("metrics") or {}).items()),
                     f"Start with: {tips}." if tips else "Compress images, defer scripts and enable caching.")
            if full:
                mrows = "".join(f'<tr><td>{_he(k)}</td><td class="num">{_he(v)}</td></tr>' for k, v in (sp.get("metrics") or {}).items())
                ops = "".join(f'<li>{_he(o["title"])}{(" (" + _he(o["saving"]) + ")") if o.get("saving") else ""}</li>' for o in sp.get("opportunities") or [])
                body.append(("Page speed", f'<p class="muted">Mobile test of the homepage by Google PageSpeed Insights.</p>'
                             f'<table><tbody>{mrows}</tbody></table>' + (f"<h3>Biggest savings</h3><ul>{ops}</ul>" if ops else "")))
        else:
            kpis.append(_kpi("Page speed", "–", sp.get("error") or "Not measured"))

    if "tasks" in secs:
        ts = data.get("tasks") or []
        done_n = sum(1 for t in ts if t["status"] == "completed" and (not pdate or (t.get("updated_at") or "")[:10] >= pdate))
        open_n = sum(1 for t in ts if t["status"] in ("pending", "in_progress", "in_review"))
        if ts:
            kpis.append(_kpi("Work completed", str(done_n), f"tasks done{' since ' + pdate if pdate else ''}, {open_n} open"))
            card.append(("Our work", "info", f"{plural_py(done_n, 'task')} completed{' since the last report' if pdate else ''}, "
                         f"{open_n} in progress or planned.", "Work plan"))
        else:
            kpis.append(_kpi("Work completed", "–", "No work plan yet: refresh the client's Overview"))
        body.append(("Work plan", '<p class="muted">The tasks behind the priorities in this report, and where each one stands.</p>' + _work_plan_html(ts, pdate)))

    findings.sort(key=lambda f: 0 if f[0] == "high" else 1)
    limit = 8 if full else 5
    high = sum(1 for f in findings if f[0] == "high")
    prio = "".join(f'<li><div class="ttl">{_tag("bad" if sev == "high" else "warn", "High" if sev == "high" else "Medium")} {_he(t)}</div>'
                   + (f'<div class="why">{_he(why)}</div>' if why else "")
                   + (f'<div class="do"><b>What to do:</b> {_he(act)}</div>' if act else "") + "</li>"
                   for sev, t, why, act in findings[:limit])
    prio_html = (f'<p class="muted">{plural_py(len(findings), "item")} found, {high} of them high priority'
                 + (f"; the {limit} most important are listed here" + ("; the rest are in the work plan" if "tasks" in secs else "")
                    if len(findings) > limit else "") + ".</p>"
                 f'<ol class="prio">{prio}</ol>') if findings else '<p>No significant issues found. Keep monitoring as the site and AI tools change.</p>'

    paras = lambda txt: "".join(f"<p>{_he(x)}</p>" for x in re.split(r"\n\s*\n", (txt or "").strip()) if x.strip())
    logo = logo_data_uri("light")
    top_mark = f'<img class="brandlogo" src="{logo}" alt="{_he(agency)}">' if logo else f'<div class="agency">{_he(agency)}</div>'
    contact_html = f'<div>{_he(contact)}</div>' if contact else ""
    cover = (f'<section class="coverpage"><div>{top_mark}</div>'
             f'<div class="cv-mid"><div class="cv-rule"></div><h1>{_he(opts["title"])}</h1>'
             f'<div class="cv-client">{_he(proj["name"])}</div><div class="cv-site">{_he(proj["site"])}</div></div>'
             f'<div class="cv-foot">' + (f'<div>Prepared by<strong>{_he(agency)}</strong>{contact_html}</div>' if agency else '<div></div>') +
             f'<div>Date<strong>{_he(created_label)}</strong></div>'
             f'<div>Report<strong>{"Full report" if full else "Summary"}</strong></div></div></section>')
    notes_html = paras(opts.get("notes"))
    next_html = paras(opts.get("next_steps"))
    since = f'<p class="muted">Changes are compared with the previous report, from {_he(pdate)}.</p>' if pm else ""
    kpis.sort(key=lambda k: next((i for i, lab in enumerate(REPORT_KPI_ORDER) if f'class="k-l">{_he(lab)}<' in k), 99))
    secs_by = dict(body)
    parts_html, toc, pn = [], [], 0
    for ptitle, pintro, titles in REPORT_PARTS:
        got = [(t, secs_by.pop(t)) for t in titles if t in secs_by]
        if not got:
            continue
        appendix = ptitle == "Appendix"
        if not appendix:
            pn += 1
        label = "Appendix" if appendix else f"Part {pn}"
        toc.append(f"<li><span>{label}</span> {_he(ptitle if not appendix else 'Full detail')}</li>")
        short = "".join(f'<li>{_tag(*CARD_TAG[st])} <strong>{_he(area)}:</strong> {_he(txt)}</li>' for area, st, txt, sec in card if sec in titles)
        parts_html.append(f'<section class="rpart"><div class="rp-n">{label}</div><div class="rp-t">{_he(ptitle if not appendix else "Full detail")}</div>'
                          f'<p class="rp-i">{_he(pintro)}</p>' + (f'<div class="inshort"><b>In short</b><ul>{short}</ul></div>' if short else "")
                          + '</section>' + "".join(f"<h2>{_he(t)}</h2>{h}" for t, h in got))
    parts_html += [f"<h2>{_he(t)}</h2>{h}" for t, h in body if t in secs_by]
    details = "".join(parts_html)
    terms = ""
    if full and details:
        terms = ('<section class="rpart"><div class="rp-n">Reference</div><div class="rp-t">Terms used in this report</div></section><dl class="terms">'
                 + "".join(f"<dt>{_he(a)}</dt><dd>{_he(b)}</dd>" for a, b in REPORT_TERMS) + "</dl>")
        toc.append("<li><span>Reference</span> Terms used in this report</li>")
    toc_html = f'<h3>In this report</h3><ol class="toc">{"".join(toc)}</ol>' if full and len(toc) > 1 else ""
    hl_html = f'<p class="headline">{_he(headline)}</p>' if headline else ""
    corder = ["AI answers", "Visits from AI", "Reviews", "AI crawler access", "Page content", "Site health", "Page speed", "Against competitors", "Our work"]
    card.sort(key=lambda c: corder.index(c[0]) if c[0] in corder else 99)
    card_html = ('<h3>Report card</h3><p class="muted">How each area is doing, in plain words.</p><table class="rcard"><tbody>'
                 + "".join(f'<tr><td class="rc-a">{_he(area)}</td><td class="rc-s">{_tag(*CARD_TAG[st])}</td><td>{_he(txt)}</td></tr>' for area, st, txt, _s in card)
                 + "</tbody></table>") if card else ""
    html_doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>{_he(opts['title'])}: {_he(proj['name'])}</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@100..125,600..800&family=Instrument+Sans:wght@400..700&display=swap">
<style>{REPORT_CSS}</style></head><body>
<div class="bar"><a href="__PDF__">Download PDF</a></div>
<div class="doc">
{cover}
<h2 style="margin-top:0">Summary</h2>
{hl_html}
{f'<div class="notes">{notes_html}</div>' if notes_html else ''}
{card_html}
<h3>Key numbers</h3>{since}<div class="kpis">{''.join(kpis)}</div>
<h2>Top priorities</h2>{prio_html}
{f'<h2>Next steps</h2><div class="box">{next_html}</div>' if next_html else ''}
{toc_html}
{details}
{terms}
<footer>How this report was made: crawler access and page readiness were checked when the report was created; the site scan,
AI answer test, competitor comparison and monitoring are the most recent saved runs, on the dates shown. Checks are made from the agency's server
using each crawler's user agent, so they show what crawlers receive today, not what AI tools have stored from earlier visits.
AI answers vary from run to run.</footer>
</div></body></html>"""
    return _nice_dates(html_doc), metrics


def _report_pages(raw, site):
    if isinstance(raw, str):
        raw = raw.split("\n")
    parts = urllib.parse.urlsplit(site)
    origin = f"{parts.scheme}://{parts.netloc}"
    out = []
    for x in [str(v).strip() for v in (raw or []) if str(v).strip()][:3]:
        u = origin + x if x.startswith("/") else x
        u = _normalize_url(u)
        if _bare_host(u) != _bare_host(site):
            raise BlockedURL(f"{x} is not on {_bare_host(site)}.")
        if u not in out:
            out.append(u)
    return out or [site]


def build_report(p):
    if not storage_writable():
        return {"error": f"The server cannot write to {DATA_DIR}, so reports can't be saved."}, 500
    proj = next((x for x in load_projects() if x.get("id") == str(p.get("project_id", ""))), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    site = proj["site"]
    keys = [k for k, _l in REPORT_SECTIONS]
    wanted = p.get("sections")
    secs = [k for k in keys if k in wanted] if isinstance(wanted, list) else keys
    if not secs:
        return {"error": "Choose at least one section."}, 400
    try:
        pages = _report_pages(p.get("pages"), site)
    except BlockedURL as e:
        return {"error": f"Pages to review: {e}"}, 400
    opts = {"sections": secs, "detail": "summary" if p.get("detail") == "summary" else "full",
            "title": str(p.get("title") or "").strip()[:100] or "AI visibility report",
            "notes": str(p.get("notes") or "")[:4000], "next_steps": str(p.get("next_steps") or "")[:4000]}
    st = load_settings()
    agency = (st.get("agency_name") or "").strip()
    contact = (st.get("agency_contact") or "").strip()
    data = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        fa = ex.submit(check_access, site) if "access" in secs else None
        frs = [ex.submit(_readiness, u) for u in pages] if "readiness" in secs else []
        if fa:
            access, acode = fa.result()
            data["access"] = access if acode == 200 else None
        data["readies"] = [res for res, code, _t in (f.result() for f in frs) if code == 200]
    key, host = _site_key(site), _bare_host(site)
    if "scan" in secs:
        data["scan"] = _latest_json(_scan_dir(), lambda j: _site_key(j.get("url", "")) == key and j.get("results"))
    if "cite" in secs:
        cites = []
        for path in _json_files_newest_first(_cite_dir()):
            try:
                with open(path, encoding="utf-8") as f:
                    j = json.load(f)
            except Exception:
                continue
            if _clean_domain(j.get("domain", "")) == host and j.get("results"):
                cites.append(j)
                if len(cites) >= 12:
                    break
        data["cites"] = cites
    if "compare" in secs:
        data["cmpj"] = _latest_json(_cmp_dir(), lambda j: _bare_host(j.get("site", "")) == host)
    if "monitor" in secs:
        data["runs"] = _mon_state(proj["id"]).get("runs") or []
    if "traffic" in secs:
        data["traffic"] = load_traffic(proj["id"])
    if "reviews" in secs:
        data["reviews"] = load_reviews(proj["id"]).get("latest")
    if "tasks" in secs:
        data["tasks"] = load_tasks(proj["id"])["tasks"]
    if "speed" in secs:
        sp = (load_tasks(proj["id"]).get("snapshot") or {}).get("speed")
        data["speed"] = sp if sp and sp.get("score") is not None else pagespeed(site)
    if "cite" in secs:
        data["rates"] = prompt_rates(host, 8, ((data.get("cites") or [{}])[0] or {}).get("id"))
    prev = next((r for r in list_reports(proj["id"])["reports"] if r.get("metrics")), None)
    tm = time.localtime()
    label = f"{tm.tm_mday} {time.strftime('%B %Y', tm)}"
    html_doc, metrics = render_report(proj, agency, contact, opts, data, prev, label)
    rid = re.sub(r"[^A-Za-z0-9_-]", "", secrets.token_urlsafe(24))[:32]
    html_doc = html_doc.replace("__PDF__", f"/r/{rid}.pdf")
    d = _reports_dir()
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, rid + ".html"), "w", encoding="utf-8") as f:
        f.write(html_doc)
    meta = {"id": rid, "project_id": proj["id"], "name": proj["name"], "site": site, "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "title": opts["title"], "detail": opts["detail"], "sections": secs, "metrics": metrics,
            "has": {"scan": bool(data.get("scan")), "cite": bool(data.get("cites")), "compare": bool(data.get("cmpj")),
                    "access": bool(data.get("access")), "readiness": bool(data.get("readies")),
                    "traffic": bool((data.get("traffic") or {}).get("ga4")), "reviews": bool(data.get("reviews")),
                    "speed": (data.get("speed") or {}).get("score") is not None, "tasks": bool(data.get("tasks"))}}
    with open(os.path.join(d, rid + ".json"), "w", encoding="utf-8") as f:
        json.dump(meta, f)
    prefs = {"sections": secs, "known": keys, "detail": opts["detail"], "title": opts["title"], "next_steps": opts["next_steps"],
             "pages": [str(x).strip() for x in (p.get("pages") if isinstance(p.get("pages"), list) else str(p.get("pages") or "").split("\n")) if str(x).strip()][:3]}
    with _PROJ_LOCK:
        items = load_projects()
        for it in items:
            if it.get("id") == proj["id"]:
                it["report_prefs"] = prefs
        _write_projects(items)
    return meta, 200


def list_reports(project_id):
    out = []
    for p in _json_files_newest_first(_reports_dir()):
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
        except Exception:
            continue
        if not project_id or j.get("project_id") == project_id:
            out.append(j)
    return {"reports": out[:50]}


def delete_report(rid):
    if REPORT_ID_RE.match(rid or ""):
        for ext in (".html", ".json", ".pdf"):
            try:
                os.remove(os.path.join(_reports_dir(), rid + ext))
            except OSError:
                pass
    return {"ok": True}, 200


def report_pdf(rid):
    """Return PDF bytes for a saved report, rendering it with the headless browser the first time."""
    d = _reports_dir()
    src, out = os.path.join(d, rid + ".html"), os.path.join(d, rid + ".pdf")
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(src):
        with open(out, "rb") as f:
            return f.read(), None
    chrome = _chrome_path()
    if not chrome:
        return None, "The PDF engine is not installed on this server. Use your browser's Print, then Save as PDF."
    if not RENDER_LOCK.acquire(timeout=60):
        return None, "The server is busy rendering another page. Try again in a minute."
    tmp = tempfile.mkdtemp(prefix="abvc-pdf-")
    try:
        port = _ensure_proxy()
        tmp_pdf = os.path.join(tmp, "report.pdf")
        cmd = [chrome, "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", "--no-first-run", "--disable-extensions",
               "--disable-background-networking", "--disable-crash-reporter", f"--user-data-dir={tmp}",
               f"--proxy-server=http://127.0.0.1:{port}", "--virtual-time-budget=4000",
               "--no-pdf-header-footer", "--print-to-pdf-no-header", f"--print-to-pdf={tmp_pdf}", "file://" + src]
        if "headless" not in os.path.basename(chrome):
            cmd.insert(1, "--headless=new")
        subprocess.run(cmd, capture_output=True, timeout=90, env=dict(os.environ, HOME=tmp))
        if not os.path.exists(tmp_pdf) or os.path.getsize(tmp_pdf) < 500:
            return None, "The PDF could not be created. Use your browser's Print, then Save as PDF."
        shutil.copyfile(tmp_pdf, out)
        with open(out, "rb") as f:
            return f.read(), None
    except subprocess.TimeoutExpired:
        return None, "Creating the PDF took too long. Use your browser's Print, then Save as PDF."
    finally:
        RENDER_LOCK.release()
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- email (SMTP)
EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
SMTP_SECURITY = ("starttls", "ssl", "none")


def smtp_config():
    c = load_settings().get("smtp") or {}
    try:
        port = int(os.environ.get("SMTP_PORT") or c.get("port") or 587)
    except ValueError:
        port = 587
    sec = os.environ.get("SMTP_SECURITY") or c.get("security") or "starttls"
    return {"host": os.environ.get("SMTP_HOST") or c.get("host", ""), "port": port,
            "security": sec if sec in SMTP_SECURITY else "starttls",
            "user": os.environ.get("SMTP_USER") or c.get("user", ""),
            "password": os.environ.get("SMTP_PASSWORD") or c.get("password", ""),
            "from": os.environ.get("SMTP_FROM") or c.get("from", "")}


def smtp_public():
    c = smtp_config()
    return {"host": c["host"], "port": c["port"], "security": c["security"], "user": c["user"], "from": c["from"],
            "password_set": bool(c["password"]), "ready": bool(c["host"] and c["from"])}


def parse_emails(v):
    return [x for x in re.split(r"[,;\s]+", str(v or "")) if x and EMAIL_RE.match(x)][:5]


def send_email(to_list, subject, text, html_body=None):
    c = smtp_config()
    if not (c["host"] and c["from"]):
        return "Email is not set up. Add your mail server in Settings."
    if not to_list:
        return "No valid recipient addresses."
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = c["from"]
    msg["To"] = ", ".join(to_list)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content(text)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    try:
        ctx = ssl.create_default_context()
        if c["security"] == "ssl":
            srv = smtplib.SMTP_SSL(c["host"], c["port"], timeout=25, context=ctx)
        else:
            srv = smtplib.SMTP(c["host"], c["port"], timeout=25)
            srv.ehlo()
            if c["security"] == "starttls":
                srv.starttls(context=ctx)
                srv.ehlo()
        with srv:
            if c["user"]:
                srv.login(c["user"], c["password"])
            srv.send_message(msg)
        return None
    except smtplib.SMTPAuthenticationError:
        return "The mail server rejected the username or password. For Gmail or Google Workspace, use an app password."
    except (smtplib.SMTPException, OSError, ValueError) as e:
        return f"Could not send email: {type(e).__name__}: {e}"[:300]


# ---------------------------------------------------------------- monitoring
MON_RUNNING = {}
MON_FREQ = {"daily": 86400, "weekly": 7 * 86400}
MON_ID_RE = re.compile(r"^[a-f0-9]{10}$")
SCAN_ALERT_CODES = {"fetch", "blocked", "http", "robots", "counters", "noindex"}


def _mon_file(pid):
    return os.path.join(DATA_DIR, "monitor", pid + ".json")


def _mon_state(pid):
    try:
        with open(_mon_file(pid), encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except Exception:
        return {}


def _mon_write(pid, st):
    os.makedirs(os.path.dirname(_mon_file(pid)), exist_ok=True)
    tmp = _mon_file(pid) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(tmp, _mon_file(pid))


def monitor_defaults(m):
    m = dict(m or {})
    m.setdefault("enabled", False)
    m.setdefault("frequency", "weekly")
    m.setdefault("scan", True)
    m.setdefault("scan_limit", 50)
    m.setdefault("cite", False)
    m.setdefault("dashboard", True)
    m.setdefault("traffic", True)
    m.setdefault("reviews", False)
    m.setdefault("emails", "")
    m.setdefault("notify", "changes")
    m.setdefault("next_run", 0)
    m.setdefault("last_run", "")
    m.setdefault("last_summary", "")
    return m


def _update_project_monitor(pid, fn):
    with _PROJ_LOCK:
        items = load_projects()
        for it in items:
            if it.get("id") == pid:
                it["monitor"] = fn(monitor_defaults(it.get("monitor")))
                _write_projects(items)
                return it
    return None


def save_monitor(p, app_url):
    pid = str(p.get("project_id", ""))
    if not storage_writable():
        return {"error": f"The server cannot write to {DATA_DIR}."}, 500
    if not any(x.get("id") == pid for x in load_projects()):
        return {"error": "Choose a client first."}, 400
    emails = parse_emails(p.get("emails"))
    enabled = bool(p.get("enabled"))
    if enabled and not emails:
        return {"error": "Add at least one email address for alerts."}, 400
    freq = p.get("frequency") if p.get("frequency") in MON_FREQ else "weekly"
    try:
        limit = int(p.get("scan_limit", 50))
    except (TypeError, ValueError):
        limit = 50

    def upd(m):
        start = enabled and (not m["enabled"] or m["frequency"] != freq or not m["next_run"])
        m.update({"enabled": enabled, "frequency": freq, "scan": bool(p.get("scan", True)), "scan_limit": max(10, min(500, SCAN_MAX_PAGES, limit)),
                  "cite": bool(p.get("cite")), "dashboard": bool(p.get("dashboard", True)), "traffic": bool(p.get("traffic", True)),
                  "reviews": bool(p.get("reviews")), "emails": ", ".join(emails), "notify": "always" if p.get("notify") == "always" else "changes"})
        if start:
            m["next_run"] = time.time() + 120
        if not enabled:
            m["next_run"] = 0
        return m

    proj = _update_project_monitor(pid, upd)
    if app_url:
        save_settings({"app_url": app_url})
    return {"monitor": proj["monitor"], "smtp_ready": smtp_public()["ready"]}, 200


def _wait_job(store_dict, job_id, loader, timeout):
    end = time.time() + timeout
    while time.time() < end:
        j = store_dict.get(job_id)
        if not j or j.get("status") != "running":
            return loader(job_id)
        time.sleep(4)
    return None


def _start_when_free(start_fn, timeout=1800):
    end = time.time() + timeout
    while True:
        res, code = start_fn()
        if code == 200 or code != 409 or time.time() > end:
            return res, code
        time.sleep(30)


def diff_snapshots(prev, cur):
    out = []

    def add(kind, text):
        out.append({"kind": kind, "text": text})

    if not prev:
        return [{"kind": "info", "text": "First check: this sets the starting point for future comparisons."}]
    pa, ca = prev.get("access") or {}, cur.get("access") or {}
    for tok, v in ca.items():
        pv = pa.get(tok)
        if pv == "allowed" and v not in ("allowed", "unverified"):
            add("worse", f"{tok} is now blocked ({'by robots.txt' if v == 'blocked_robots' else 'by the server or firewall'}).")
        elif pv and pv != "allowed" and v == "allowed":
            add("better", f"{tok} can read the site again.")
    if "readiness" in cur and "readiness" in prev:
        d = cur["readiness"] - prev["readiness"]
        if d <= -10:
            add("worse", f"Homepage AI readiness dropped from {prev['readiness']} to {cur['readiness']}.")
        elif d >= 10:
            add("better", f"Homepage AI readiness rose from {prev['readiness']} to {cur['readiness']}.")
        for f in sorted(set(cur.get("readiness_fails") or []) - set(prev.get("readiness_fails") or [])):
            add("worse", f"New homepage problem: {f}.")
    ps, cs = prev.get("scan"), cur.get("scan")
    if ps and cs:
        comparable = abs(cs["pages"] - ps["pages"]) <= max(2, 0.2 * ps["pages"])
        if not comparable:
            add("info", f"The scan checked {plural_py(cs['pages'], 'page')} this time and {ps['pages']} last time, so the totals are not compared.")
        elif cs["errors"] > ps["errors"]:
            add("worse", f"Pages with errors went from {ps['errors']} to {cs['errors']} (of {cs['pages']} checked).")
        elif cs["errors"] < ps["errors"]:
            add("better", f"Pages with errors went down from {ps['errors']} to {cs['errors']}.")
        for code, n in sorted(cs["codes"].items()):
            pn = ps["codes"].get(code, 0)
            if code in SCAN_ALERT_CODES and n > pn:
                add("worse", f"{SCAN_LABELS.get(code, code)}: now on {plural_py(n, 'page')}, was {pn}.")
        new_pages = [u for u in cs["error_pages"] if u not in set(ps["error_pages"])]
        if new_pages:
            add("worse", "New pages with errors: " + ", ".join(new_pages[:5]) + (f" and {len(new_pages) - 5} more" if len(new_pages) > 5 else "") + ".")
    pc, cc = prev.get("cite"), cur.get("cite")
    if pc and cc and pc.get("score") is not None and cc.get("score") is not None:
        d = cc["score"] - pc["score"]
        if d <= -10:
            add("worse", f"AI visibility score dropped from {pc['score']} to {cc['score']}.")
        elif d >= 10:
            add("better", f"AI visibility score rose from {pc['score']} to {cc['score']}.")
    if not out:
        add("same", "No changes since the last check.")
    return out


def _summary_line(snap):
    parts = []
    if snap.get("access"):
        a = snap["access"]
        parts.append(f"{sum(1 for v in a.values() if v == 'allowed')} of {len(a)} AI crawlers allowed")
    if "readiness" in snap:
        parts.append(f"homepage readiness {snap['readiness']}/100")
    if snap.get("scan"):
        s = snap["scan"]
        parts.append(f"{s['errors']} of {s['pages']} pages with errors")
    if snap.get("cite") and snap["cite"].get("score") is not None:
        parts.append(f"AI visibility {snap['cite']['score']}/100")
    return "; ".join(parts)


def _monitor_email(proj, run, app_url):
    worse = [c["text"] for c in run["changes"] if c["kind"] == "worse"]
    better = [c["text"] for c in run["changes"] if c["kind"] == "better"]
    subject = (f"[AI monitor] {proj['name']}: {len(worse)} problem{'s' if len(worse) != 1 else ''} found" if worse
               else f"[AI monitor] {proj['name']}: no new problems")
    lines = [f"AI visibility check for {proj['name']} ({proj['site']}), {run['at']}.", ""]
    if worse:
        lines += ["What got worse:"] + [f"  - {x}" for x in worse] + [""]
    if better:
        lines += ["What improved:"] + [f"  - {x}" for x in better] + [""]
    if not worse and not better:
        lines += [run["changes"][0]["text"] if run["changes"] else "No changes.", ""]
    if run["errors"]:
        lines += ["Notes:"] + [f"  - {x}" for x in run["errors"]] + [""]
    lines += [f"Current state: {run['summary']}." if run["summary"] else ""]
    if app_url:
        lines += ["", f"Open the tool: {app_url.rstrip('/')}/#/monitor"]
    li = lambda xs, color: "".join(f'<li style="margin:4px 0;color:{color}">{_he(x)}</li>' for x in xs)
    html_body = (f'<div style="font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;font-size:14px;color:#18212b;max-width:620px">'
                 + (f'<img src="{_he(app_url.rstrip("/"))}/brand/logo-light" alt="" style="height:20px;width:auto;margin:0 0 14px">' if app_url and brand_logo("light")[0] else "")
                 + f'<h2 style="font-size:18px;margin:0 0 4px">{_he(proj["name"])}</h2>'
                 f'<div style="color:#5e6b78;margin-bottom:14px">{_he(proj["site"])} · checked {_he(run["at"])}</div>'
                 + (f'<h3 style="font-size:15px;margin:12px 0 4px">What got worse</h3><ul>{li(worse, "#b4261e")}</ul>' if worse else "")
                 + (f'<h3 style="font-size:15px;margin:12px 0 4px">What improved</h3><ul>{li(better, "#17744a")}</ul>' if better else "")
                 + ("" if worse or better else f'<p>{_he(run["changes"][0]["text"] if run["changes"] else "No changes.")}</p>')
                 + (f'<h3 style="font-size:15px;margin:12px 0 4px">Notes</h3><ul>{li(run["errors"], "#5e6b78")}</ul>' if run["errors"] else "")
                 + (f'<p style="color:#5e6b78">Current state: {_he(run["summary"])}.</p>' if run["summary"] else "")
                 + (f'<p><a href="{_he(app_url.rstrip("/"))}/#/monitor" style="color:#c2410c">Open the tool</a></p>' if app_url else "")
                 + "</div>")
    return subject, "\n".join(lines), html_body


def run_monitor(pid):
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        MON_RUNNING.pop(pid, None)
        return
    m = monitor_defaults(proj.get("monitor"))
    site = proj["site"]
    t0 = time.time()
    snap, errors, extra = {}, [], []
    try:
        MON_RUNNING[pid] = "Checking AI crawler access"
        access, code = check_access(site)
        if code == 200:
            snap["access"] = {a["token"]: a["verdict"] for a in access["agents"]}
        else:
            errors.append(f"Crawler access could not be checked: {access.get('error', '')}")
        MON_RUNNING[pid] = "Reviewing the homepage"
        ready, rcode, _ = _readiness(site)
        if rcode == 200:
            snap["readiness"] = ready["score"]
            snap["readiness_fails"] = [c["label"] for c in ready["checks"] if c["status"] == "fail"]
        else:
            errors.append(f"The homepage could not be reviewed: {ready.get('error', '')}")
        if m["scan"]:
            MON_RUNNING[pid] = "Scanning the site"
            res, code = _start_when_free(lambda: start_scan(site, "gptbot", m["scan_limit"]))
            if code == 200:
                job = _wait_job(SCANS, res["id"], load_scan, 2700)
                if job and job.get("results"):
                    rows = job["results"]
                    codes = {}
                    for r in rows:
                        for c in {i["code"] for i in r.get("issues") or []}:
                            codes[c] = codes.get(c, 0) + 1
                    snap["scan"] = {"id": res["id"], "pages": len(rows), "errors": sum(1 for r in rows if r.get("level") == "error"),
                                    "warnings": sum(1 for r in rows if r.get("level") == "warning"), "codes": codes,
                                    "error_pages": [r["url"] for r in rows if r.get("level") == "error"][:100]}
                else:
                    errors.append("The site scan did not finish" + (f": {job.get('error')}" if job and job.get("error") else "."))
            else:
                errors.append(f"The site scan could not start: {res.get('error', '')}")
        if m["cite"]:
            dfs_ok = dfs_public()["ready"]
            models = [x for x in (proj.get("engines") or []) if dfs_ok or x not in DFS_ENGINES] or (load_settings().get("models") or [])[:3]
            prompts = proj.get("questions") or []
            needs_or = any(x not in DFS_ENGINES for x in models)
            if (needs_or and not openrouter_key(None)) or not models or not prompts or "." not in _bare_host(site):
                errors.append("The citation test was skipped: it needs the client's AI engines (or models in Settings) with their API keys, and questions on the client.")
            else:
                MON_RUNNING[pid] = "Running the citation test"
                loc = [x.strip() for x in (proj.get("location") or "").split(",")]
                payload = {"domain": _bare_host(site), "brands": proj.get("brands") or [], "competitors": proj.get("competitors") or [],
                           "prompts": prompts, "models": models, "engine": "auto", "sentiment": True, "positions": bool(openrouter_key(None)),
                           "language": proj.get("language") or "", "aio_location": proj.get("country") or "",
                           "location": {"city": loc[0], "region": loc[1] if len(loc) > 1 else "", "country": loc[2] if len(loc) > 2 else ""} if loc[0] else None}
                res, code = _start_when_free(lambda: start_cite(payload))
                if code == 200:
                    job = _wait_job(CITES, res["id"], load_cite, 2700)
                    if job and job.get("results"):
                        snap["cite"] = dict(cite_summary(job), id=res["id"])
                    else:
                        errors.append("The citation test did not finish.")
                else:
                    errors.append(f"The citation test could not start: {res.get('error', '')}")
        if m.get("traffic") and (proj.get("ga4_property") or proj.get("gsc_site")) and google_public()["connected"]:
            MON_RUNNING[pid] = "Refreshing AI traffic"
            t, tcode = traffic_refresh({"project_id": pid, "days": load_traffic(pid).get("days") or 28})
            if tcode != 200:
                errors.append(f"AI traffic could not be refreshed: {t.get('error', '')}")
            else:
                errors.extend(t.get("errors") or [])
                g = t.get("ga4") or {}
                ch = g.get("ai_change")
                if ch is not None and ch <= -25:
                    extra.append({"kind": "worse", "text": f"AI visits fell {abs(ch)}% to {g['ai_sessions']} in the last {t['days']} days."})
                elif ch is not None and ch >= 25:
                    extra.append({"kind": "better", "text": f"AI visits rose {ch}% to {g['ai_sessions']} in the last {t['days']} days."})
        if m.get("reviews") and dfs_public()["ready"]:
            MON_RUNNING[pid] = "Checking reviews"
            rstate = load_reviews(pid)
            before = (rstate.get("latest") or {}).get("summary") or {}
            REV_JOBS[pid] = {"running": True, "error": "", "step": "Starting", "started": time.time()}
            _reviews_run(proj, rstate.get("settings") or _review_defaults(proj))
            if REV_JOBS[pid].get("error"):
                errors.append(REV_JOBS[pid]["error"])
            after = (load_reviews(pid).get("latest") or {}).get("summary") or {}
            if before.get("score") is not None and after.get("score") is not None and after["score"] != before["score"]:
                up = after["score"] > before["score"]
                extra.append({"kind": "better" if up else "worse", "text": f"Review score {'rose' if up else 'fell'} from {before['score']} to {after['score']}."})
        if m.get("dashboard"):
            MON_RUNNING[pid] = "Refreshing scores and tasks"
            before = {t["id"]: t["status"] for t in load_tasks(pid)["tasks"]}
            DASH_JOBS[pid] = {"running": True, "error": "", "started": time.time()}
            _dash_refresh(proj)
            if DASH_JOBS[pid].get("error"):
                errors.append(DASH_JOBS[pid]["error"])
            after_tasks = load_tasks(pid)["tasks"]
            fixed = [t for t in after_tasks if t["status"] == "completed" and t.get("auto_closed") and before.get(t["id"]) in ("pending", "in_progress", "in_review")]
            new_high = [t for t in after_tasks if t["id"] not in before and t.get("priority") == "high"]
            if fixed:
                extra.append({"kind": "better", "text": f"{plural_py(len(fixed), 'task')} verified fixed: " + "; ".join(t["title"] for t in fixed[:3]) + ("…" if len(fixed) > 3 else "")})
            if new_high and before:
                extra.append({"kind": "worse", "text": f"New high-priority task{'s' if len(new_high) > 1 else ''}: " + "; ".join(t["title"] for t in new_high[:3]) + ("…" if len(new_high) > 3 else "")})
            elif after_tasks and not before:
                extra.append({"kind": "info", "text": f"Work plan created with {plural_py(len(after_tasks), 'task')}."})
    except Exception as e:
        errors.append(f"Monitoring stopped early: {type(e).__name__}: {e}")
    st = _mon_state(pid)
    prev = st.get("snapshot") or {}
    changes = diff_snapshots(prev, snap) + extra
    merged = dict(prev)
    merged.update(snap)
    run = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "changes": changes, "errors": errors, "summary": _summary_line(merged),
           "secs": int(time.time() - t0), "email": ""}
    worse = [c for c in changes if c["kind"] == "worse"]
    recipients = parse_emails(m["emails"])
    if recipients and (m["notify"] == "always" or worse):
        subject, text, html_body = _monitor_email(proj, run, load_settings().get("app_url", ""))
        err = send_email(recipients, subject, text, html_body)
        run["email"] = f"Not sent: {err}" if err else f"Sent to {', '.join(recipients)}"
    elif recipients:
        run["email"] = "Not sent: nothing got worse"
    st["snapshot"] = merged
    st["runs"] = ([run] + (st.get("runs") or []))[:50]
    _mon_write(pid, st)
    label = (f"{len(worse)} problem{'s' if len(worse) != 1 else ''}" if worse
             else "First check" if changes and changes[0]["kind"] == "info" else "No new problems")

    def upd(mm):
        mm["last_run"] = run["at"]
        mm["last_summary"] = label
        if mm["enabled"]:
            mm["next_run"] = time.time() + MON_FREQ.get(mm["frequency"], MON_FREQ["weekly"])
        return mm

    _update_project_monitor(pid, upd)
    MON_RUNNING.pop(pid, None)


def _run_monitor_safe(pid):
    try:
        run_monitor(pid)
    except Exception as e:
        print(f"Monitoring error for {pid}: {type(e).__name__}: {e}", flush=True)
    finally:
        MON_RUNNING.pop(pid, None)


def _monitor_loop():
    time.sleep(20)
    while True:
        try:
            now = time.time()
            for proj in load_projects():
                m = proj.get("monitor") or {}
                if m.get("enabled") and m.get("next_run", 0) and m["next_run"] <= now and proj["id"] not in MON_RUNNING:
                    MON_RUNNING[proj["id"]] = "Starting"
                    _run_monitor_safe(proj["id"])
        except Exception as e:
            print(f"Monitoring loop error: {type(e).__name__}: {e}", flush=True)
        time.sleep(60)


def monitor_overview():
    out = []
    for p in load_projects():
        m = monitor_defaults(p.get("monitor"))
        out.append({"id": p["id"], "name": p["name"], "site": p["site"], "monitor": m, "running": MON_RUNNING.get(p["id"], "")})
    return {"projects": out, "smtp": smtp_public(), "now": time.time()}


def run_monitor_now(pid):
    if not any(x.get("id") == pid for x in load_projects()):
        return {"error": "Choose a client first."}, 400
    if pid in MON_RUNNING:
        return {"error": "A check is already running for this client."}, 409
    MON_RUNNING[pid] = "Starting"
    threading.Thread(target=_run_monitor_safe, args=(pid,), daemon=True).start()
    return {"ok": True}, 200


# ---------------------------------------------------------------- client portal
PORTAL_COOKIE = "abvc_portal"
PORTAL_ID_RE = re.compile(r"^[a-f0-9]{12}$")
_PORTAL_LOCK = threading.Lock()
PORTAL_CSS = REPORT_CSS + """
.top{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:12px 22px;background:#18181b;color:#f4f4f5;font-size:14px}
.top a{color:#e8eef2}
.top strong{font-weight:650}
.trend{display:flex;align-items:flex-end;gap:8px;height:120px;border-bottom:1px solid var(--line);margin-top:12px}
.trend div{flex:1 0 22px;max-width:52px;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;height:100%}
.trend span{display:block;width:100%;background:var(--accent);border-radius:3px 3px 0 0}
.trend em{font-style:normal;font-size:11.5px;color:var(--muted);margin-bottom:2px}
.dates{display:flex;justify-content:space-between;font-size:11.5px;color:var(--muted);margin-top:4px}
ul.runs{list-style:none;padding:0;margin:8px 0}
ul.runs li{border-bottom:1px solid var(--line);padding:10px 0}
ul.runs ul{margin:6px 0 0;padding-left:0;list-style:none} ul.runs ul li{border:0;padding:3px 0}
.preview{background:#fcf0d5;color:#8a5800;text-align:center;padding:8px;font-size:13px;font-weight:600}
"""


def _portal_file():
    return os.path.join(DATA_DIR, "portal_users.json")


def load_portal_users():
    try:
        with open(_portal_file(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_portal_users(items):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = _portal_file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f)
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    os.replace(tmp, _portal_file())


def _hash_pw(pw, salt_hex):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt_hex), 200000).hex()


def _new_password():
    return "-".join(secrets.token_urlsafe(5).replace("_", "x").replace("-", "y") for _ in range(3))


def _portal_public(u):
    return {k: u.get(k) for k in ("id", "project_id", "name", "email", "created_at", "last_login", "disabled")}


def portal_users_for(project_id):
    return {"users": [_portal_public(u) for u in load_portal_users() if u.get("project_id") == project_id]}


def _set_password(u, pw):
    u["salt"] = secrets.token_hex(16)
    u["hash"] = _hash_pw(pw, u["salt"])


def add_portal_user(p):
    if not storage_writable():
        return {"error": f"The server cannot write to {DATA_DIR}."}, 500
    pid = str(p.get("project_id", ""))
    if not any(x.get("id") == pid for x in load_projects()):
        return {"error": "Choose a client first."}, 400
    email = str(p.get("email", "")).strip().lower()[:200]
    name = str(p.get("name", "")).strip()[:80] or email
    if not EMAIL_RE.match(email):
        return {"error": "Enter a valid email address."}, 400
    pw = _new_password()
    with _PORTAL_LOCK:
        users = load_portal_users()
        if any(u.get("email") == email for u in users):
            return {"error": "That email already has a portal login."}, 409
        u = {"id": secrets.token_hex(6), "project_id": pid, "name": name, "email": email,
             "created_at": time.strftime("%Y-%m-%d %H:%M:%S"), "last_login": "", "disabled": False}
        _set_password(u, pw)
        users.append(u)
        _write_portal_users(users)
    return {"user": _portal_public(u), "password": pw}, 200


def update_portal_user(uid, action, value=None):
    if not PORTAL_ID_RE.match(uid or ""):
        return {"error": "Login not found."}, 404
    with _PORTAL_LOCK:
        users = load_portal_users()
        u = next((x for x in users if x.get("id") == uid), None)
        if not u:
            return {"error": "Login not found."}, 404
        out = {"ok": True}
        if action == "reset":
            pw = _new_password()
            _set_password(u, pw)
            out = {"user": _portal_public(u), "password": pw}
        elif action == "disable":
            u["disabled"] = bool(value)
        elif action == "delete":
            users = [x for x in users if x.get("id") != uid]
        _write_portal_users(users)
    return out, 200


def _portal_secret():
    base = os.environ.get("SESSION_SECRET") or APP_PASSWORD or "local"
    return hashlib.sha256(("abvc-portal|" + base).encode()).digest()


def make_portal_session(u):
    exp = str(int(time.time()) + SESSION_DAYS * 86400)
    sig = hmac.new(_portal_secret(), f"{u['id']}.{exp}.{u['hash'][:16]}".encode(), hashlib.sha256).hexdigest()
    return f"{u['id']}.{exp}.{sig}"


def portal_user_from_token(token):
    try:
        uid, exp, sig = token.split(".", 2)
        if int(exp) < time.time() or not PORTAL_ID_RE.match(uid):
            return None
        u = next((x for x in load_portal_users() if x.get("id") == uid), None)
        if not u or u.get("disabled"):
            return None
        good = hmac.new(_portal_secret(), f"{uid}.{exp}.{u['hash'][:16]}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good):
            return None
        if not any(p.get("id") == u.get("project_id") for p in load_projects()):
            return None
        return u
    except Exception:
        return None


def portal_login(email, pw):
    email = (email or "").strip().lower()
    u = next((x for x in load_portal_users() if x.get("email") == email and not x.get("disabled")), None)
    if not u or not hmac.compare_digest(_hash_pw(pw or "", u["salt"]), u["hash"]):
        return None
    if not any(p.get("id") == u.get("project_id") for p in load_projects()):
        return None
    with _PORTAL_LOCK:
        users = load_portal_users()
        for x in users:
            if x.get("id") == u["id"]:
                x["last_login"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _write_portal_users(users)
    return u


def render_portal(proj, viewer, preview=False):
    host, key = _bare_host(proj["site"]), _site_key(proj["site"])
    st = load_settings()
    agency = (st.get("agency_name") or "").strip()
    contact = (st.get("agency_contact") or "").strip()
    cites = []
    for path in _json_files_newest_first(_cite_dir()):
        try:
            with open(path, encoding="utf-8") as f:
                j = json.load(f)
        except Exception:
            continue
        if _clean_domain(j.get("domain", "")) == host and j.get("results"):
            cites.append(j)
            if len(cites) >= 12:
                break
    scan = _latest_json(_scan_dir(), lambda j: _site_key(j.get("url", "")) == key and j.get("results"))
    cmpj = _latest_json(_cmp_dir(), lambda j: _bare_host(j.get("site", "")) == host)
    mon = _mon_state(proj["id"])
    snap = mon.get("snapshot") or {}
    runs = (mon.get("runs") or [])[:15]
    reports = list_reports(proj["id"])["reports"][:20]

    tiles = []
    if cites:
        s0 = cites[0].get("summary") or cite_summary(cites[0])
        sub = f"cited in {_pct(s0['cited'], s0['answers'])} of AI answers"
        if len(cites) > 1:
            s1 = cites[1].get("summary") or cite_summary(cites[1])
            if s0.get("score") is not None and s1.get("score") is not None:
                d = s0["score"] - s1["score"]
                sub = f"{'+' if d > 0 else ''}{d} since {(cites[1].get('started_at') or '')[:10]}"
        sc = s0.get("score")
        tiles.append(_tile("AI visibility", f"{sc}/100" if sc is not None else "–", sub,
                           "na" if sc is None else "ok" if sc >= 50 else "warn" if sc >= 20 else "bad"))
    else:
        tiles.append(_tile("AI visibility", "–", "Not tested yet", "na"))
    if "readiness" in snap:
        r = snap["readiness"]
        tiles.append(_tile("Homepage AI readiness", f"{r}/100", "from the latest check", "ok" if r >= 75 else "warn" if r >= 50 else "bad"))
    else:
        tiles.append(_tile("Homepage AI readiness", "–", "Not checked yet", "na"))
    if snap.get("access"):
        a = snap["access"]
        ok_n = sum(1 for v in a.values() if v == "allowed")
        tiles.append(_tile("AI crawler access", f"{ok_n} of {len(a)}", "AI crawlers can read the site",
                           "ok" if ok_n == len(a) else "warn" if ok_n >= len(a) - 2 else "bad"))
    else:
        tiles.append(_tile("AI crawler access", "–", "Not checked yet", "na"))
    if scan:
        res = scan.get("results") or []
        e = sum(1 for x in res if x.get("level") == "error")
        w = sum(1 for x in res if x.get("level") == "warning")
        tiles.append(_tile("Site scan", f"{e} · {w}", f"pages with errors · warnings, of {len(res)}, {(scan.get('started_at') or '')[:10]}",
                           "ok" if not e and not w else "warn" if not e else "bad"))
    else:
        tiles.append(_tile("Site scan", "–", "Not scanned yet", "na"))
    if cmpj:
        sites = cmpj.get("sites") or []
        ms = [_cmp_metrics(s) for s in sites]
        behind = 0
        if ms and ms[0]:
            for k, _label in CMP_ROWS:
                if ms[0][k][1] is None:
                    continue
                if any(m and m[k][1] is not None and m[k][1] > ms[0][k][1] for m in ms[1:]):
                    behind += 1
        tiles.append(_tile("Against competitors", f"Behind on {behind}", f"of {len(CMP_ROWS)} checks, {(cmpj.get('checked_at') or '')[:10]}",
                           "ok" if not behind else "warn" if behind <= 3 else "bad"))

    tr = load_traffic(proj["id"])
    g4 = tr.get("ga4") or {}
    if g4:
        tiles.append(_tile("AI visits", f'{g4["ai_sessions"]:,}', f'from AI assistants, last {tr.get("days")} days'
                           + (f', {_chg_txt(g4["ai_change"])}' if g4.get("ai_change") is not None else ""),
                           "ok" if (g4.get("ai_change") or 0) >= 0 else "warn"))
    rvl = (load_reviews(proj["id"]).get("latest") or {})
    rsm = rvl.get("summary") or {}
    if rsm.get("score") is not None:
        tiles.append(_tile("Review score", f'{rsm["score"]}/100', ", ".join(x for x in (
            f'Google {rsm["google_rating"]}' if rsm.get("google_rating") else "", f'Trustpilot {rsm["tp_rating"]}' if rsm.get("tp_rating") else "") if x) or "from reviews",
            "ok" if rsm["score"] >= 85 else "warn" if rsm["score"] >= 70 else "bad"))
    tdata = load_tasks(proj["id"])
    spd = (tdata.get("snapshot") or {}).get("speed") or {}
    if spd.get("score") is not None:
        tiles.append(_tile("Page speed", f'{spd["score"]}/100', "mobile, homepage", "ok" if spd["score"] >= 90 else "warn" if spd["score"] >= 50 else "bad"))
    tasks_all = tdata.get("tasks") or []
    work_html = ""
    if tasks_all:
        last_rep = (reports[1]["created_at"][:10] if len(reports) > 1 else "")
        work_html = "<h2>Work in progress</h2>" + _work_plan_html(tasks_all, last_rep).replace("<h3>", "<h3 style=\"font-size:15px;margin:16px 0 6px\">")
    traffic_html = ""
    if g4 and g4.get("engines"):
        rows = "".join(f'<tr><td>{_he(e["name"])}</td><td class="num">{e["sessions"]:,}</td><td class="num">{_he(_chg_txt(e["change"]) or ("new" if not e["prev"] else ""))}</td></tr>'
                       for e in g4["engines"])
        traffic_html = (f'<h2>Visits from AI assistants</h2><p class="muted">Last {tr.get("days")} days, from Google Analytics. Visits from apps without a referrer '
                        f'are counted as direct, so this is a minimum.</p><table><thead><tr><th>Assistant</th><th>Visits</th><th>Change</th></tr></thead><tbody>{rows}</tbody></table>')

    scored = [(c.get("started_at") or "", (c.get("summary") or cite_summary(c)).get("score")) for c in reversed(cites)]
    scored = [(d, s) for d, s in scored if s is not None]
    trend = ""
    if len(scored) >= 2:
        bars = "".join(f'<div title="{_he(d[:10])}: {s}"><em>{s}</em><span style="height:{max(3, s)}%"></span></div>' for d, s in scored)
        trend = (f'<h2>AI visibility over time</h2><p class="muted">Visibility score from each test of the questions customers ask AI assistants.</p>'
                 f'<div class="trend">{bars}</div><div class="dates"><span>{_he(scored[0][0][:10])}</span><span>{_he(scored[-1][0][:10])}</span></div>')

    if reports:
        rows = "".join(f'<tr><td class="num">{_he(r["created_at"][:10])}</td><td><a href="/r/{_he(r["id"])}" target="_blank" rel="noopener">Open report</a></td>'
                       f'<td><a href="/r/{_he(r["id"])}.pdf">Download PDF</a></td></tr>' for r in reports)
        reports_html = f'<table><thead><tr><th>Date</th><th></th><th></th></tr></thead><tbody>{rows}</tbody></table>'
    else:
        reports_html = '<p class="muted">No reports yet.</p>'

    kinds = {"worse": ("bad", "Worse"), "better": ("ok", "Better"), "same": ("na", "Same"), "info": ("na", "Note")}
    if runs:
        items = ""
        for r in runs:
            worse = sum(1 for c in r.get("changes") or [] if c["kind"] == "worse")
            first = bool(r.get("changes")) and r["changes"][0]["text"].startswith("First check")
            head = _tag("bad" if worse else "na" if first else "ok", f"{worse} problem{'s' if worse != 1 else ''}" if worse else "Starting point" if first else "No new problems")
            lis = "".join(f'<li>{_tag(*kinds.get(c["kind"], ("na", c["kind"])))} {_he(c["text"])}</li>' for c in r.get("changes") or [])
            items += f'<li><strong>{_he(r["at"][:16])}</strong> {head}<div class="muted">{_he(r.get("summary") or "")}</div><ul>{lis}</ul></li>'
        runs_html = f'<ul class="runs">{items}</ul>'
    else:
        runs_html = '<p class="muted">Automatic checks have not run yet.</p>'

    by = _he(agency) + (f" · {_he(contact)}" if contact else "")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>{_he(proj['name'])}: AI visibility</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@100..125,600..800&family=Instrument+Sans:wght@400..700&display=swap">
<style>{PORTAL_CSS}</style></head><body>
{'<div class="preview">Preview: this is what the client sees.</div>' if preview else ''}
<div class="top"><span>{(f'<img src="/brand/logo-dark?v={st.get("brand_v", 0)}" alt="{_he(agency)}" style="height:20px;width:auto;vertical-align:middle">' if brand_logo("dark")[0] else f'<strong>{_he(agency or "AI visibility")}</strong>')}</span><span>{_he(viewer)}{'' if preview else ' · <a href="/portal/logout">Sign out</a>'}</span></div>
<div class="doc">
<header class="cover">{(lambda u: f'<img class="brandlogo" src="{u}" alt="{_he(agency)}">' if u else '')(logo_data_uri("light"))}<div class="agency">{by}</div><h1>AI visibility</h1>
<div class="client">{_he(proj['name'])}</div><div class="meta">{_he(proj['site'])}</div></header>
<h2 style="margin-top:8px">At a glance</h2><div class="tiles">{''.join(tiles)}</div>
{trend}
{traffic_html}
{work_html}
<h2>Reports</h2>{reports_html}
<h2>Monitoring history</h2><p class="muted">Each automatic check is compared with the one before it.</p>{runs_html}
<footer>Checks show what AI crawlers and assistants receive from the website at the time of each check. AI answers vary from run to run.
{(' Questions? Contact ' + _he(agency) + (' · ' + _he(contact) if contact else '') + '.') if agency else ''}</footer>
</div></body></html>"""


# ---------------------------------------------------------------- AI answer audit: Google AI Overviews, positions
AIO_ID = "google/ai-overviews"
DFS_ENGINES = {"chatgpt/app": "ChatGPT (app)", "gemini/app": "Gemini (app)", AIO_ID: "Google AI Overviews", "google/ai-mode": "Google AI Mode"}
try:
    CITE_MAX_QUESTIONS = max(10, min(1000, int(os.environ.get("CITE_MAX_QUESTIONS") or 200)))
except ValueError:
    CITE_MAX_QUESTIONS = 200
try:
    CITE_PARALLEL = max(1, min(16, int(os.environ.get("CITE_PARALLEL") or 6)))
except ValueError:
    CITE_PARALLEL = 6
DFS_URL = os.environ.get("DATAFORSEO_URL", "https://api.dataforseo.com").rstrip("/")
_ENT_SUFFIX_RE = re.compile(r"\b(inc|llc|l\.?p|ltd|limited|corp|corporation|co|company|plc|group|holdings|the|bdc)\b\.?", re.I)


def dfs_config():
    c = load_settings().get("dataforseo") or {}
    return {"login": os.environ.get("DATAFORSEO_LOGIN") or c.get("login", ""),
            "password": os.environ.get("DATAFORSEO_PASSWORD") or c.get("password", ""),
            "location": (c.get("location") or "").strip() or "United States", "language": c.get("language") or "en"}


def dfs_public():
    c = dfs_config()
    return {"login": c["login"], "password_set": bool(c["password"]), "ready": bool(c["login"] and c["password"]),
            "location": c["location"]}


def helper_model():
    s = load_settings()
    return (s.get("helper_model") or "").strip() or (s.get("models") or ["openai/gpt-4o-mini"])[0]


def _dfs_request(path, payload=None, timeout=120):
    c = dfs_config()
    if not (c["login"] and c["password"]):
        return None, "DataForSEO is not set up. Add your API login in Settings."
    auth = base64.b64encode(f'{c["login"]}:{c["password"]}'.encode()).decode()
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(DFS_URL + path, data=data, method="POST" if data else "GET",
                                 headers={"Authorization": "Basic " + auth, "Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        body = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return None, "DataForSEO rejected the API login or password."
        return None, f"DataForSEO answered HTTP {e.code}."
    except Exception as e:
        return None, f"Could not reach DataForSEO: {type(e).__name__}: {e}"[:300]
    if body.get("status_code") != 20000:
        return None, f"DataForSEO: {body.get('status_message') or 'request failed'}"[:300]
    log_cost("DataForSEO", body.get("cost"), path.split("/v3/")[-1])
    return body, None


def _find_key(obj, key, depth=0):
    if depth > 8:
        return None
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            r = _find_key(v, key, depth + 1)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_key(v, key, depth + 1)
            if r is not None:
                return r
    return None


def dfs_check():
    body, err = _dfs_request("/v3/appendix/user_data")
    if err:
        return {"error": err}, 400
    return {"ok": True, "balance": _find_key(body, "balance")}, 200


def _walk_dicts(obj, depth=0):
    if depth > 10:
        return
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk_dicts(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_dicts(v, depth + 1)


def _dfs_task(path, task, timeout=180):
    t0 = time.time()
    body, err = _dfs_request(path, [task], timeout=timeout)
    ms = int((time.time() - t0) * 1000)
    if err:
        return None, {"error": err, "ms": ms}, ms
    t = (body.get("tasks") or [{}])[0] or {}
    if t.get("status_code") != 20000:
        return None, {"error": f"DataForSEO: {t.get('status_message') or 'task failed'}"[:300], "ms": ms}, ms
    return (t.get("result") or [{}])[0] or {}, None, ms


def _cites_from(obj):
    cites, seen = [], set()
    for d in _walk_dicts(obj):
        u = d.get("url")
        if isinstance(u, str) and u.startswith(("http://", "https://")) and u not in seen:
            seen.add(u)
            cites.append({"url": u, "title": str(d.get("title") or d.get("source") or d.get("source_name") or "")[:200]})
    return cites[:40]


def _from_ai_overview(res, ms):
    aio = next((i for i in (res.get("items") or []) if isinstance(i, dict) and i.get("type") == "ai_overview"), None)
    if not aio:
        return {"no_answer": True, "answer": "", "citations": [], "text_links": [], "searches": 1, "ms": ms}
    text = aio.get("markdown") or ""
    if not text:
        parts = []
        for el in aio.get("items") or []:
            if isinstance(el, dict):
                parts += [str(el[k]) for k in ("title", "text") if el.get(k)]
        text = "\n".join(parts)
    return {"answer": text[:8000], "citations": _cites_from(aio), "text_links": [], "searches": 1, "tokens": None, "ms": ms}


def ask_aio(prompt, location=None, lang=None):
    c = dfs_config()
    task = {"keyword": prompt[:700], "language_code": lang or c["language"], "device": "desktop", "load_async_ai_overview": True,
            "location_name": (location or c["location"] or "United States").strip()}
    res, err, ms = _dfs_task("/v3/serp/google/organic/live/advanced", task)
    return err if err else _from_ai_overview(res, ms)


def ask_ai_mode(prompt, location=None, lang=None):
    c = dfs_config()
    task = {"keyword": prompt[:700], "language_code": lang or c["language"], "device": "desktop",
            "location_name": (location or c["location"] or "United States").strip()}
    res, err, ms = _dfs_task("/v3/serp/google/ai_mode/live/advanced", task)
    return err if err else _from_ai_overview(res, ms)


LLM_APP_PATHS = {"chatgpt/app": "/v3/ai_optimization/chat_gpt/llm_scraper/live/advanced",
                 "gemini/app": "/v3/ai_optimization/gemini/llm_scraper/live/advanced"}


def ask_llm_app(engine, prompt, location=None, lang=None):
    c = dfs_config()
    # the app scrapers take a country, so a city location falls back to its country
    country = (location or c["location"] or "United States").split(",")[-1].strip() or "United States"
    task = {"keyword": prompt[:2000], "language_code": lang or c["language"], "location_name": country}
    if engine == "chatgpt/app":
        task["force_web_search"] = True
    res, err, ms = _dfs_task(LLM_APP_PATHS[engine], task)
    if err:
        return err
    items = [i for i in (res.get("items") or []) if isinstance(i, dict)]
    text = res.get("markdown") or "\n\n".join(str(i["markdown"]) for i in items if i.get("markdown"))
    if not str(text).strip():
        return {"error": "The app returned an empty answer.", "ms": ms}
    cites = _cites_from(res.get("sources")) or _cites_from([i.get("sources") for i in items])
    return {"answer": str(text)[:8000], "citations": cites, "text_links": [], "searches": 1 if cites else 0, "tokens": None, "ms": ms}


try:
    ENGINE_TRIES = max(1, min(5, int(os.environ.get("ENGINE_RETRIES") or 3)))
    RETRY_WAIT = max(0.0, float(os.environ.get("ENGINE_RETRY_WAIT") or 3))
except ValueError:
    ENGINE_TRIES, RETRY_WAIT = 3, 3.0
_NO_RETRY = re.compile(r"login|password|not set up|unauthori|balance|insufficient|funds|payment|invalid|not allowed|not supported|"
                       r"tool calling|Web Search|HTTP 40[0134]\b", re.I)


def with_retries(fn, *args):
    """Call an engine up to ENGINE_TRIES times when it fails for a reason another try can fix (timeouts, busy servers, empty answers)."""
    r, i = {}, 0
    for i in range(ENGINE_TRIES):
        r = fn(*args)
        if not r.get("error") or _NO_RETRY.search(str(r["error"])) or i == ENGINE_TRIES - 1:
            break
        time.sleep(RETRY_WAIT * (i + 1))
    if i:
        r["attempts"] = i + 1
        if r.get("error"):
            r["error"] = f"{r['error']} (tried {i + 1} times)"[:700]
    return r


def ask_dfs(engine, prompt, location=None, lang=None):
    return with_retries(_ask_dfs_once, engine, prompt, location, lang)


def _ask_dfs_once(engine, prompt, location=None, lang=None):
    if engine == AIO_ID:
        return ask_aio(prompt, location, lang)
    if engine == "google/ai-mode":
        return ask_ai_mode(prompt, location, lang)
    return ask_llm_app(engine, prompt, location, lang)


def _ent_key(s):
    s = str(s or "").lower().replace("&", " and ")
    s = _ENT_SUFFIX_RE.sub(" ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def entity_pos(entity, names):
    keys = [k for k in (_ent_key(n) for n in entity.get("names") or []) if k]
    stem = (entity.get("domain") or "").split(".")[0]
    for i, n in enumerate(names or []):
        k = _ent_key(n)
        if not k:
            continue
        flat = k.replace(" ", "")
        if any(kk == k or (min(len(kk), len(k)) >= 4 and (kk in k or k in kk)) for kk in keys):
            return i + 1
        if len(stem) >= 4 and len(flat) >= 4 and (stem in flat or flat in stem):
            return i + 1
    return None


def extract_entities(key, model, question, answer):
    system = "You list the organisations an AI assistant's answer names or recommends. Reply with JSON only."
    user = (f"Question: {question}\n\nAnswer:\n<<<\n{answer[:7000]}\n>>>\n\n"
            "List the companies, firms, brands or providers this answer names, in the order they first appear. Use each one's usual "
            "name (for example 'Golub Capital', not 'Golub Capital BDC Inc.'). Leave out websites that are only cited as sources, "
            "publications, directories and generic categories. At most 30.\n"
            'Return only JSON: {"names": ["...", "..."]}')
    txt, err = or_chat(key, model, system, user, temperature=0, timeout=90)
    j = extract_json(txt) if not err else None
    names = j.get("names") if isinstance(j, dict) else j if isinstance(j, list) else None
    if not isinstance(names, list):
        return None
    out, seen = [], set()
    for n in names:
        s = re.sub(r"\s+", " ", str(n)).strip()[:80]
        k = _ent_key(s)
        if s and k and k not in seen:
            seen.add(k)
            out.append(s)
    return out[:30]


MAJOR_BOTS = {"GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "PerplexityBot", "Googlebot", "Bingbot"}
CARD_TAG = {"good": ("ok", "Good"), "work": ("warn", "Needs work"), "bad": ("bad", "Problem"), "na": ("na", "Not checked"), "info": ("na", "Update")}
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_ISO_DATE = re.compile(r"(?<![\w/.-])(20\d\d)-(\d\d)-(\d\d)(?: (\d\d):(\d\d)(?::\d\d)?)?(?![\w/-])")


def _nice_dates(html_doc):
    """2026-11-28 -> 28 Nov 2026 in visible text only (not in links or attributes)."""
    def conv(m):
        y, mo, d, hh, mm = m.groups()
        if not 1 <= int(mo) <= 12:
            return m.group(0)
        return f"{int(d)} {_MONTHS[int(mo) - 1]} {y}" + (f", {hh}:{mm}" if hh else "")
    return re.sub(r">([^<]+)<", lambda m: ">" + _ISO_DATE.sub(conv, m.group(1)) + "<", html_doc)


def _strip_dom(label):
    return re.sub(r"\s*\([^)]*\)\s*$", "", label or "").strip() or label


def _join_and(xs):
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def _audit_html(j, parts=False):
    """Answer audit block for reports: headline numbers, who AI names instead, and the question-by-engine table.
    With parts=True returns (main html, question table html, info dict) so the table can go to the appendix."""
    ok = [r for r in (j.get("results") or []) if not r.get("error") and not r.get("no_answer") and r.get("brand")]
    if not ok or not any("entities" in r for r in ok):
        return ("", "", {}) if parts else ""
    models = j.get("models") or []
    label = _eng_label
    brand = {"names": j.get("brands") or [], "domain": j.get("domain", "")}
    byq = {}
    for r in ok:
        byq.setdefault(r["prompt"], []).append(r)
    named_q = sum(1 for rs in byq.values() if any(x["brand"].get("mentioned") for x in rs))
    top3_q = sum(1 for rs in byq.values() if any((x["brand"].get("pos") or 99) <= 3 for x in rs))
    counts = {}
    for r in ok:
        for n in r.get("entities") or []:
            if entity_pos(brand, [n]):
                continue
            e = counts.setdefault(_ent_key(n), {"name": n, "qs": set()})
            e["qs"].add(r["prompt"])
    top = sorted(counts.values(), key=lambda e: -len(e["qs"]))[:10]
    inst = "".join(f'<tr><td>{_he(e["name"])}</td><td class="num">{len(e["qs"])}</td></tr>' for e in top)
    inst += f'<tr><td><strong>{_he(j.get("domain", ""))} (you)</strong></td><td class="num"><strong>{named_q}</strong></td></tr>'
    eng = "".join(f'<tr><td>{_he(label(m))}</td><td class="num">{sum(1 for r in ok if r["model"] == m and r["brand"].get("mentioned"))} of '
                  f'{sum(1 for r in ok if r["model"] == m)}</td></tr>' for m in models)
    idx = {(r["prompt"], r["model"]): r for r in (j.get("results") or [])}

    def cell(r):
        if not r:
            return "–"
        if r.get("error"):
            return "n/a"
        if r.get("no_answer"):
            return "no answer"
        b = r.get("brand") or {}
        if b.get("pos"):
            return f"#{b['pos']}"
        return "named" if b.get("mentioned") else "–"

    order = sorted(j.get("prompts") or [], key=lambda q: (min([(idx.get((q, m)) or {}).get("brand", {}).get("pos") or 999 for m in models] or [999]),
                                                        -sum(1 for m in models if ((idx.get((q, m)) or {}).get("brand") or {}).get("mentioned"))))
    rows = "".join(f'<tr><td class="num">{i}</td><td>{_he(q)}</td>' + "".join(f'<td class="num">{cell(idx.get((q, m)))}</td>' for m in models) + "</tr>"
                   for i, q in enumerate(order, 1))
    head = "".join(f"<th>{_he(label(m))}</th>" for m in models)
    out = (f'<h3>Answer audit</h3><p>At least one AI engine named the business on <strong>{named_q} of {len(byq)} questions</strong>, '
            f'and listed it in its top 3 on {top3_q}. Across all {len(ok)} answers, {sum(1 for r in ok if r["brand"].get("mentioned"))} name the business.</p>'
            f'<h3>Who AI names instead</h3><p class="muted">Other businesses AI recommends for the same questions, and on how many questions each one is named.</p>'
            f'<table><thead><tr><th>Business</th><th>Questions</th></tr></thead><tbody>{inst}</tbody></table>'
            f'<h3>Engine by engine</h3><table><thead><tr><th>Engine</th><th>Answers that name the business</th></tr></thead><tbody>{eng}</tbody></table>'
            f'<h3>All questions</h3><div style="overflow-x:auto"><table><thead><tr><th>#</th><th>Question</th>{head}</tr></thead><tbody>{rows}</tbody></table></div>'
            + ('<p class="muted">n/a: the engine gave no answer to that question in this test, usually a temporary problem at the provider. '
               'Running the test again fills these in.</p>' if any(r.get("error") for r in j.get("results") or []) else ""))
    if not parts:
        return out
    i = out.find("<h3>All questions</h3>")
    table = ('<p class="muted">Every question tested, with where each engine placed the business. A number is its position in the answer; '
             '"named" means mentioned without a clear position; a dash means the engine answered and left the business out.</p>'
             + out[i + len("<h3>All questions</h3>"):])
    info = {"named_q": named_q, "questions": len(byq), "top3_q": top3_q,
            "rivals": [(e["name"], len(e["qs"])) for e in top if len(e["qs"]) > named_q][:3]}
    return out[:i], table, info


def _keys_match(a, b):
    return bool(a and b) and (a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)))


def _rival_counts(j):
    """Questions each competitor is named on (listed competitors plus the firms found most often in answers)."""
    ok = [r for r in (j.get("results") or []) if not r.get("error") and not r.get("no_answer") and r.get("brand")]
    byq = {}
    for r in ok:
        byq.setdefault(r["prompt"], []).append(r)
    out = {}

    def add(key, name, n):
        if key and not any(_keys_match(key, k) for k in out):
            out[key] = {"name": name, "q": n}

    for i, c in enumerate(_parse_entity(x) for x in j.get("competitors") or []):
        name = c["label"].split(" (")[0]
        add(_ent_key(name), name, len({r["prompt"] for r in ok if i < len(r.get("competitors") or []) and r["competitors"][i].get("mentioned")}))
    brand = {"names": j.get("brands") or [], "domain": j.get("domain", "")}
    counts = {}
    for r in ok:
        for n in r.get("entities") or []:
            if entity_pos(brand, [n]):
                continue
            e = counts.setdefault(_ent_key(n), {"name": n, "qs": set()})
            e["qs"].add(r["prompt"])
    for k, e in sorted(counts.items(), key=lambda x: -len(x[1]["qs"]))[:8]:
        add(k, e["name"], len(e["qs"]))
    return {"questions": len(byq), "you": sum(1 for rs in byq.values() if any(x["brand"].get("mentioned") for x in rs)), "rivals": out}


def _gaps_html(j):
    """Report table: questions where competitors are named and the business is not."""
    ok = [r for r in (j.get("results") or []) if not r.get("error") and not r.get("no_answer") and r.get("brand")]
    brand = {"names": j.get("brands") or [], "domain": j.get("domain", "")}
    byq = {}
    for r in ok:
        byq.setdefault(r["prompt"], []).append(r)
    rows = []
    for q in j.get("prompts") or []:
        rs = byq.get(q) or []
        if not rs or any(x["brand"].get("mentioned") for x in rs):
            continue
        names = []
        for x in rs:
            for n in (x.get("entities") or []) + [c["label"].split(" (")[0] for c in x.get("competitors") or [] if c.get("mentioned")]:
                if not entity_pos(brand, [n]) and not any(_keys_match(_ent_key(n), _ent_key(y)) for y in names):
                    names.append(n)
        if names:
            rows.append((q, names[:4]))
    if not rows:
        return ""
    body = "".join(f"<tr><td>{_he(q)}</td><td>{_he(', '.join(ns))}</td></tr>" for q, ns in rows[:25])
    more = f'<p class="muted">And {len(rows) - 25} more.</p>' if len(rows) > 25 else ""
    return (f'<h3>Questions competitors win</h3><p class="muted">{plural_py(len(rows), "question")} where AI names other firms but not the business. '
            'Each is a candidate for a page that answers it directly.</p>'
            f'<table><thead><tr><th>Question</th><th>Named instead</th></tr></thead><tbody>{body}</tbody></table>{more}')


def _market_file(domain):
    return os.path.join(DATA_DIR, "market", re.sub(r"[^a-z0-9.-]", "_", (domain or "").lower())[:100] + ".json")


def load_market(domain):
    try:
        with open(_market_file(domain), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def market_mentions(p):
    if not dfs_public()["ready"]:
        return {"error": "The market view needs a DataForSEO login. Add it in Settings."}, 400
    names = list(dict.fromkeys(str(x).strip()[:100] for x in (p.get("brands") or []) if str(x).strip()))[:10]
    if len(names) < 2:
        return {"error": "Add at least one competitor to compare."}, 400
    domain = _clean_domain(str(p.get("domain") or ""))
    c = dfs_config()
    country = c["location"].split(",")[-1].strip() or "United States"
    plats, cost = [], 0.0
    for plat, label in (("google", "Google AI Overviews"), ("chat_gpt", "ChatGPT")):
        if plat == "chat_gpt" and country != "United States":
            plats.append({"platform": plat, "label": label, "error": "DataForSEO has ChatGPT mention data for the United States only."})
            continue
        task = {"targets": [{"aggregation_key": n, "target": [{"keyword": n, "search_scope": ["answer"]}]} for n in names],
                "location_name": country, "language_code": c["language"], "platform": plat, "internal_list_limit": 10}
        body, err = _dfs_request("/v3/ai_optimization/llm_mentions/cross_aggregated_metrics/live", [task], timeout=150)
        t = ((body or {}).get("tasks") or [{}])[0] or {}
        if not err and t.get("status_code") != 20000:
            err = f"DataForSEO: {t.get('status_message') or 'request failed'}"[:300]
        if err:
            plats.append({"platform": plat, "label": label, "error": err})
            continue
        cost += float(t.get("cost") or 0)
        res = (t.get("result") or [{}])[0] or {}

        def sums(group):
            g = group or []
            return sum(int(x.get("mentions") or 0) for x in g), sum(int(x.get("ai_search_volume") or 0) for x in g)

        items = {}
        for it in res.get("items") or []:
            m, v = sums(it.get("platform") or it.get("location"))
            items[str(it.get("key"))] = {"mentions": m, "volume": v}
        tot = res.get("total") or {}
        plats.append({"platform": plat, "label": label, "items": items,
                      "sources": [{"key": x.get("key"), "mentions": x.get("mentions")} for x in (tot.get("sources_domain") or [])][:10],
                      "brands": [{"key": x.get("key"), "mentions": x.get("mentions")} for x in (tot.get("brand_entities_title") or [])][:10]})
    out = {"domain": domain, "brands": names, "platforms": plats, "cost": round(cost, 3), "location": country,
           "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    if domain and storage_writable() and any("items" in x for x in plats):
        os.makedirs(os.path.dirname(_market_file(domain)), exist_ok=True)
        with open(_market_file(domain), "w", encoding="utf-8") as f:
            json.dump(out, f)
    return out, 200


# ---------------------------------------------------------------- new project wizard
WIZ_LANGS = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese", "nl": "Dutch",
             "sv": "Swedish", "pl": "Polish", "tr": "Turkish", "ar": "Arabic", "hi": "Hindi", "bn": "Bengali", "ja": "Japanese",
             "ko": "Korean", "zh": "Chinese"}
STAGES = ("top", "middle", "bottom")
BRAND_KEYS = ("brand_name", "industry", "language", "country", "city", "short_description", "key_features", "detailed_description")


def _clean_str(v, n):
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _brand_context(b, site):
    loc = ", ".join(x for x in (b.get("city"), b.get("country")) if x)
    return (f"Business: {b.get('brand_name') or ''}\nWebsite: {site}\nIndustry: {b.get('industry') or ''}\n"
            f"What it is: {b.get('short_description') or ''}\nWhat it offers: {b.get('key_features') or ''}\n"
            f"Details: {b.get('detailed_description') or ''}\nLocation: {loc or 'not specified'}\n")


def onboard_brand(p):
    key = openrouter_key(None)
    if not key:
        return {"error": "No OpenRouter API key. Save one in Settings first."}, 400
    try:
        site = _normalize_url(str(p.get("url", "")))
    except BlockedURL as e:
        return {"error": str(e)}, 400
    title, desc, text = _page_excerpt(site, 6000)
    extra = ""
    if 0 < len(text) < 2500:
        parts = urllib.parse.urlsplit(site)
        for path in ("/about/", "/about-us/", "/company/"):
            _t, _d, x = _page_excerpt(f"{parts.scheme}://{parts.netloc}{path}", 3000)
            if len(x) > 300:
                extra = x
                break
    read = len(text) + len(extra) > 300
    system = "You write short, factual brand profiles for a marketing agency. Reply with JSON only."
    user = (f"Website: {site}\nPage title: {title or '(unknown)'}\nMeta description: {desc or '(none)'}\n"
            f"Homepage text:\n<<<\n{text or '(the page could not be read; the site may block bots)'}\n>>>\n"
            + (f"About page text:\n<<<\n{extra}\n>>>\n" if extra else "")
            + "\nDescribe this business. Use the page text first and your own knowledge only where the text is missing. "
            "Do not invent figures that are not in the text. Return only JSON with these keys: "
            '{"brand_name": "the name customers use", "other_names": ["short names, legal names or ticker"], "industry": "2 to 4 words", '
            '"language": "ISO 639-1 code of the site language", "country": "main country, in English", '
            '"city": "main city and region if it serves a local area, otherwise empty", "short_description": "one sentence", '
            '"key_features": "comma-separated list of what it offers", "detailed_description": "one paragraph of 70 to 120 words"}')
    txt, err = or_chat(key, helper_model(), system, user, temperature=0.2, timeout=150)
    if err:
        return {"error": err}, 502
    j = extract_json(txt)
    if not isinstance(j, dict):
        return {"error": "The model did not return a usable profile. Try again, or set a different helper model in Settings."}, 502
    lang = _clean_str(j.get("language"), 5).lower()[:2]
    others = [x for x in (_clean_str(v, 80) for v in (j.get("other_names") or []) if isinstance(v, str)) if x]
    brand = {"brand_name": _clean_str(j.get("brand_name"), 100) or _bare_host(site), "other_names": others[:5],
             "industry": _clean_str(j.get("industry"), 80), "language": lang if lang in WIZ_LANGS else "en",
             "country": _clean_str(j.get("country"), 60) or "United States", "city": _clean_str(j.get("city"), 80),
             "short_description": _clean_str(j.get("short_description"), 300), "key_features": _clean_str(j.get("key_features"), 1200),
             "detailed_description": _clean_str(j.get("detailed_description"), 2000)}
    return {"site": site, "brand": brand, "read": read}, 200


def onboard_prompts(p):
    key = openrouter_key(None)
    if not key:
        return {"error": "No OpenRouter API key. Save one in Settings first."}, 400
    b = p.get("brand") if isinstance(p.get("brand"), dict) else {}
    site = _clean_str(p.get("site"), 300)
    try:
        count = max(3, min(100, int(p.get("count", 12))))
    except (TypeError, ValueError):
        count = 12
    lang = WIZ_LANGS.get(str(p.get("language") or b.get("language") or "en")[:2], "English")
    system = "You help a marketing agency measure how AI assistants answer real customer questions. Reply with JSON only."
    user = (_brand_context(b, site)
            + f"\nWrite {count} prompts that potential customers would type into an AI assistant such as ChatGPT, Gemini or Google "
            f"when looking for what this business offers. Write them in {lang}. Spread them evenly across three funnel stages: "
            "top (discovering options or learning about the category), middle (comparing providers or approaches, understanding "
            "costs and trade-offs), and bottom (ready to choose: the best provider for a specific need, recommendations, who to hire "
            "or where to buy). Make them specific to this business's real offering and customers, not generic. If the business serves "
            "a local area, include the location in some prompts. Do NOT mention the business or any of its names, so the test shows "
            "whether AI recommends it on its own.\n"
            'Return only JSON: {"prompts": [{"text": "...", "stage": "top or middle or bottom"}]}')
    txt, err = or_chat(key, helper_model(), system, user, temperature=0.7, timeout=180)
    if err:
        return {"error": err}, 502
    j = extract_json(txt)
    items = j.get("prompts") if isinstance(j, dict) else j if isinstance(j, list) else None
    if not isinstance(items, list):
        return {"error": "The model did not return a usable list. Try again."}, 502
    names = [x.lower() for x in [b.get("brand_name") or ""] + list(b.get("other_names") or []) if len(str(x)) >= 3]
    out, seen = [], set()
    for it in items:
        t = _clean_str(it.get("text") if isinstance(it, dict) else it, 300)
        if not t or t.lower() in seen or any(n in t.lower() for n in names):
            continue
        seen.add(t.lower())
        st = str(it.get("stage") if isinstance(it, dict) else "").lower()
        out.append({"text": t, "stage": next((s for s in STAGES if s in st), "middle")})
    if not out:
        return {"error": "No usable prompts came back. Try again."}, 502
    out.sort(key=lambda x: STAGES.index(x["stage"]))
    return {"prompts": out[:count]}, 200


def _resolves(domain):
    try:
        socket.getaddrinfo(domain, 443)
        return True
    except Exception:
        return False


def onboard_competitors(p):
    key = openrouter_key(None)
    if not key:
        return {"error": "No OpenRouter API key. Save one in Settings first."}, 400
    b = p.get("brand") if isinstance(p.get("brand"), dict) else {}
    site = _clean_str(p.get("site"), 300)
    own = _bare_host(site) if site else ""
    try:
        count = max(2, min(10, int(p.get("count", 6))))
    except (TypeError, ValueError):
        count = 6
    system = "You help a marketing agency map a client's competitors. Reply with JSON only."
    user = (_brand_context(b, site)
            + f"\nList {count} real competitors that this business's potential customers would also consider. Prefer firms of "
            "similar size and focus; include very large firms only if customers would really compare them. Mark each as \"direct\" "
            "(offers the same thing to the same customers) or \"indirect\" (a different kind of firm, or a much larger or smaller one, "
            "that customers also consider). Give each one's main website domain. Only name companies you are confident exist.\n"
            'Return only JSON: {"competitors": [{"name": "...", "domain": "example.com", "type": "direct or indirect"}]}')
    txt, err = or_chat(key, helper_model(), system, user, temperature=0.3, timeout=150)
    if err:
        return {"error": err}, 502
    j = extract_json(txt)
    items = j.get("competitors") if isinstance(j, dict) else j if isinstance(j, list) else None
    if not isinstance(items, list):
        return {"error": "The model did not return a usable list. Try again."}, 502
    brand = {"names": [b.get("brand_name") or ""] + list(b.get("other_names") or []), "domain": own}
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            continue
        name = _clean_str(it.get("name"), 80)
        domain = _clean_domain(str(it.get("domain") or ""))
        if not name or (domain and domain == own) or entity_pos(brand, [name]) or _ent_key(name) in seen:
            continue
        seen.add(_ent_key(name))
        out.append({"name": name, "domain": domain, "type": "indirect" if str(it.get("type")).lower().startswith("indirect") else "direct"})
    with ThreadPoolExecutor(max_workers=6) as ex:
        found = list(ex.map(lambda c: bool(c["domain"]) and _resolves(c["domain"]), out))
    for c, f in zip(out, found):
        c["found"] = f
    return {"competitors": out[:count]}, 200


# ---------------------------------------------------------------- dashboard, GEO tasks, page speed
TASK_STATUSES = ("pending", "in_progress", "in_review", "completed", "dismissed")
TASK_CATS = ("technical", "content", "citations", "speed", "reviews")
TASK_PRIOS = ("high", "medium", "low")
CONTENT_LABELS = {"Clear opening paragraph", "Section headings", "Question-style headings", "Readable paragraphs", "Lists or tables",
                  "Enough readable text", "Concrete numbers", "Author shown", "Publish or update date", "One main heading"}
_TASK_LOCK = threading.Lock()
DASH_JOBS = {}
PSI_URL = os.environ.get("PAGESPEED_URL", "https://www.googleapis.com/pagespeedonline/v5/runPagespeed")
PID_RE = re.compile(r"^[a-f0-9]{6,20}$")


def _tasks_file(pid):
    return os.path.join(DATA_DIR, "tasks", pid + ".json")


def load_tasks(pid):
    if not PID_RE.match(pid or ""):
        return {"tasks": [], "snapshot": {}}
    try:
        with open(_tasks_file(pid), encoding="utf-8") as f:
            d = json.load(f)
        d.setdefault("tasks", [])
        d.setdefault("snapshot", {})
        return d
    except Exception:
        return {"tasks": [], "snapshot": {}}


def _save_tasks(pid, data):
    os.makedirs(os.path.dirname(_tasks_file(pid)), exist_ok=True)
    tmp = _tasks_file(pid) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, _tasks_file(pid))


def psi_key():
    return os.environ.get("PAGESPEED_API_KEY") or load_settings().get("psi_key", "")


def pagespeed(url, strategy="mobile"):
    q = {"url": url, "strategy": strategy, "category": "performance"}
    if psi_key():
        q["key"] = psi_key()
    try:
        resp = urllib.request.urlopen(urllib.request.Request(PSI_URL + "?" + urllib.parse.urlencode(q), headers={"User-Agent": CHROME_UA}), timeout=120)
        j = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            return {"error": "Google PageSpeed is busy or rate-limited. Add a free PageSpeed API key in Settings for reliable checks."}
        return {"error": f"Google PageSpeed answered HTTP {e.code}. The page may be unreachable for Google."}
    except Exception as e:
        return {"error": f"Could not reach Google PageSpeed: {type(e).__name__}"}
    lr = j.get("lighthouseResult") or {}
    score = ((lr.get("categories") or {}).get("performance") or {}).get("score")
    if score is None:
        return {"error": "Google PageSpeed returned no performance score for this page."}
    audits = lr.get("audits") or {}
    names = {"largest-contentful-paint": "Largest contentful paint", "cumulative-layout-shift": "Layout shift",
             "total-blocking-time": "Total blocking time", "first-contentful-paint": "First contentful paint", "speed-index": "Speed index"}
    metrics = {label: (audits.get(k) or {}).get("displayValue") for k, label in names.items() if (audits.get(k) or {}).get("displayValue")}
    opps = []
    for a in audits.values():
        det = a.get("details") or {}
        if det.get("type") == "opportunity" and (a.get("score") is not None and a.get("score") < 0.9):
            opps.append((det.get("overallSavingsMs") or 0, a.get("title") or "", a.get("displayValue") or ""))
    opps.sort(key=lambda x: -x[0])
    return {"score": int(round(score * 100)), "metrics": metrics, "strategy": strategy, "url": lr.get("finalUrl") or url,
            "field": ((j.get("loadingExperience") or {}).get("overall_category") or ""),
            "opportunities": [{"title": t, "saving": s} for _ms, t, s in opps[:5]]}


def _task(key, source, title, why, action, category, priority, url=""):
    return {"key": key[:300], "source": source, "title": title[:200], "why": why[:600], "action": action[:600],
            "category": category, "priority": priority, "url": url[:500]}


def _collect_findings(proj, access, readies, llms, scan, cite, psi):
    out = []
    server_blocked = [a for a in (access or {}).get("agents") or [] if a["verdict"] == "blocked_server"]
    unverified = [a for a in (access or {}).get("agents") or [] if a["verdict"] == "unverified"]
    if unverified:
        fw = access.get("firewall") or "the site's firewall"
        out.append(_task("access:firewall", "access", f"Confirm AI crawlers get past {fw}",
                         f"robots.txt allows AI crawlers, but {fw} refuses every test request from our server, even a normal browser, so "
                         "the tool can't see what real AI crawlers receive. Real crawlers are recognised by their IP addresses and may get through.",
                         firewall_advice(), "technical", "medium"))
    if access and len(server_blocked) >= 5 and len(server_blocked) >= 0.6 * len(access["agents"]):
        out.append(_task("access:all", "access", "AI crawlers can't reach the site",
                         f"{len(server_blocked)} AI crawlers got an error, a timeout or a bot challenge instead of the page. The site may be down, "
                         "or a firewall such as Cloudflare blocks automated visitors.",
                         "Check that the site loads, then allow verified AI crawlers in the firewall or host settings (Cloudflare: Security, Bots).",
                         "technical", "high"))
        access = dict(access, agents=[])
    if access:
        for a in access["agents"]:
            if a["verdict"] == "blocked_robots":
                out.append(_task(f"access:{a['token']}", "access", f"Allow {a['token']} in robots.txt",
                                 f"{a['token']} ({a['company']}) is blocked by robots.txt, so it can't read the site. Used for: {a['purpose']}.",
                                 "Update robots.txt; the AI access page can generate the rules.", "technical", "high"))
            elif a["verdict"] == "blocked_server":
                out.append(_task(f"access:{a['token']}", "access", f"Let {a['token']} through the firewall",
                                 f"{a['token']} ({a['company']}) gets an error or a bot challenge instead of the page.",
                                 f"Ask the host or Cloudflare to allow {a['token']}, for example with a rule for verified AI crawlers.", "technical", "high"))
    for r in readies or []:
        page = r.get("final_url") or r.get("url")
        path = urllib.parse.urlsplit(page).path or "/"
        for c in r.get("checks") or []:
            if c["status"] == "pass":
                continue
            cat = "content" if c["label"] in CONTENT_LABELS else "technical"
            out.append(_task(f"ready:{path}:{c['label']}", "readiness", f"{c['label']} on {path}", c.get("detail") or "",
                             READY_ACTIONS.get(c["label"], ""), cat, "high" if c["status"] == "fail" else "medium", page))
    if llms is not None and not llms:
        out.append(_task("llms:missing", "llms", "Publish an llms.txt file",
                         "There is no llms.txt file, which gives AI tools a short guide to the site's most important pages.",
                         "Draft one on the llms.txt page and upload it to the site root.", "technical", "low"))
    if scan:
        res = scan.get("results") or []
        codes = {}
        for r in res:
            for i in r.get("issues") or []:
                c = codes.setdefault(i["code"], {"level": i["level"], "n": 0, "url": r.get("url", "")})
                c["n"] += 1
        for code, c in codes.items():
            if c["level"] in ("error", "warning") and code != "redirect":
                out.append(_task(f"scan:{code}", "scan", f"{SCAN_LABELS.get(code, code)}: {c['n']} of {len(res)} pages",
                                 f"Found by the site scan on {(scan.get('started_at') or '')[:10]}, for example on {c['url']}.",
                                 SCAN_ACTIONS.get(code, ""), "technical", "high" if c["level"] == "error" else "medium", c["url"]))
    if cite:
        ok = [r for r in (cite.get("results") or []) if not r.get("error") and not r.get("no_answer") and r.get("brand")]
        brand = {"names": cite.get("brands") or [], "domain": cite.get("domain", "")}
        stages = {x.get("text"): x.get("stage") for x in proj.get("prompts") or []}
        byq = {}
        for r in ok:
            byq.setdefault(r["prompt"], []).append(r)
        gaps = []
        for q, rs in byq.items():
            if any(x["brand"].get("mentioned") for x in rs):
                continue
            names = []
            for x in rs:
                for n in (x.get("entities") or []) + [c["label"].split(" (")[0] for c in x.get("competitors") or [] if c.get("mentioned")]:
                    if not entity_pos(brand, [n]) and not any(_keys_match(_ent_key(n), _ent_key(y)) for y in names):
                        names.append(n)
            if names:
                gaps.append((0 if stages.get(q) == "bottom" else 1, q, names))
        for _o, q, names in sorted(gaps)[:15]:
            out.append(_task(f"gap:{q.lower()}", "cite", f"Answer: “{q}”",
                             f"AI names {', '.join(names[:3])} for this question, but not the business.",
                             "Create or improve a page that answers this question directly; the Content page can draft it.",
                             "content", "high" if stages.get(q) == "bottom" else "medium"))
        _n, _sov, _top, opps = _cite_insights(cite)
        for h, c in opps[:6]:
            out.append(_task(f"outreach:{h}", "cite", f"Get listed or mentioned on {h}",
                             f"AI cited {h} in {c} answers where the business was not cited.",
                             "Pitch a listing, review or guest piece; AI citations can draft the outreach.", "citations", "medium"))
    if psi and psi.get("score") is not None and psi["score"] < 90:
        tips = "; ".join(o["title"] for o in (psi.get("opportunities") or [])[:3])
        out.append(_task("speed:mobile", "speed", f"Improve mobile page speed (score {psi['score']})",
                         "Slow pages are read less reliably by crawlers and lose visitors. " + "; ".join(f"{k}: {v}" for k, v in (psi.get("metrics") or {}).items()),
                         f"Start with: {tips}." if tips else "Compress images, defer scripts and enable caching.",
                         "speed", "high" if psi["score"] < 50 else "medium", psi.get("url", "")))
    return out


def _merge_tasks(pid, findings, ok_sources, snapshot):
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with _TASK_LOCK:
        data = load_tasks(pid)
        bykey = {t["key"]: t for t in data["tasks"] if t.get("key")}
        seen = set()
        for f in findings:
            seen.add(f["key"])
            t = bykey.get(f["key"])
            if t:
                t.update({k: f[k] for k in ("title", "why", "action", "url", "source")})
                if not t.get("priority_set"):
                    t["priority"] = f["priority"]
                if t["status"] == "completed" and t.get("auto_closed"):
                    t.update(status="pending", auto_closed=False, note="Detected again at the last check.", updated_at=now)
            else:
                data["tasks"].append(dict(f, id=secrets.token_hex(5), status="pending", auto=True, created_at=now, updated_at=now))
        for t in data["tasks"]:
            if (t.get("auto") and t.get("key") not in seen and t.get("source") in ok_sources
                    and t["status"] in ("pending", "in_progress", "in_review")):
                t.update(status="completed", auto_closed=True, note="No longer detected at the last check.", updated_at=now)
        if snapshot is not None:
            data["snapshot"] = snapshot
            data["refreshed_at"] = now
        _save_tasks(pid, data)


def _dash_refresh(proj):
    pid, site = proj["id"], proj["site"]
    job = DASH_JOBS[pid]
    try:
        try:
            pages = _report_pages((proj.get("report_prefs") or {}).get("pages"), site)
        except Exception:
            pages = [site]
        with ThreadPoolExecutor(max_workers=6) as ex:
            fa = ex.submit(check_access, site)
            fl = ex.submit(check_llms, site)
            fp = ex.submit(pagespeed, site)
            frs = [ex.submit(_readiness, u) for u in pages]
            access, acode = fa.result()
            llms_res, lcode = fl.result()
            psi = fp.result()
            readies = [res for res, code, _t in (f.result() for f in frs) if code == 200]
        access = access if acode == 200 else None
        llms = any(f.get("exists") for f in (llms_res or {}).get("files") or []) if lcode == 200 else None
        key, host = _site_key(site), _bare_host(site)
        scan = _latest_json(_scan_dir(), lambda j: _site_key(j.get("url", "")) == key and j.get("results"))
        cite = _latest_json(_cite_dir(), lambda j: _clean_domain(j.get("domain", "")) == host and j.get("results"))
        ok_sources = {"llms"} if llms is not None else set()
        if access:
            ok_sources.add("access")
        if readies:
            ok_sources.add("readiness")
        if scan:
            ok_sources.add("scan")
        if cite:
            ok_sources.add("cite")
        if psi and psi.get("score") is not None:
            ok_sources.add("speed")
        snap = {"at": time.strftime("%Y-%m-%d %H:%M:%S")}
        if access:
            agents = access["agents"]
            snap["access"] = {"ok": sum(1 for a in agents if a["verdict"] in ("allowed", "unverified")), "total": len(agents),
                              "unverified": sum(1 for a in agents if a["verdict"] == "unverified")}
        if readies:
            snap["readiness"] = {"score": round(sum(r["score"] for r in readies) / len(readies)), "pages": len(readies)}
        snap["llms"] = llms
        if access and readies:
            ap = 100 * snap["access"]["ok"] / max(1, snap["access"]["total"])
            snap["geo"] = round(0.5 * snap["readiness"]["score"] + 0.4 * ap + (10 if llms else 0))
        if scan:
            res = scan.get("results") or []
            e = sum(1 for r in res if r.get("level") == "error")
            w = sum(1 for r in res if r.get("level") == "warning")
            t = max(1, len(res))
            snap["health"] = {"score": max(0, min(100, round(100 * (t - e - 0.3 * w) / t))), "errors": e, "warnings": w, "pages": len(res),
                              "date": (scan.get("started_at") or "")[:10]}
        snap["speed"] = psi if psi else None
        _merge_tasks(pid, _collect_findings(proj, access, readies, llms, scan, cite, psi), ok_sources, snap)
    except Exception as e:
        job["error"] = f"Refresh failed: {type(e).__name__}: {e}"[:300]
    finally:
        job["running"] = False


def start_dash_refresh(pid):
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    if not storage_writable():
        return {"error": f"The server cannot write to {DATA_DIR}."}, 500
    job = DASH_JOBS.get(pid)
    if job and job.get("running"):
        return {"ok": True, "running": True}, 200
    DASH_JOBS[pid] = {"running": True, "error": "", "started": time.time()}
    threading.Thread(target=_dash_refresh, args=(proj,), daemon=True).start()
    return {"ok": True, "running": True}, 200


def dash_state(pid):
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    data = load_tasks(pid)
    job = DASH_JOBS.get(pid) or {}
    host = _bare_host(proj["site"])
    cites = []
    for path in _json_files_newest_first(_cite_dir()):
        try:
            with open(path, encoding="utf-8") as f:
                j = json.load(f)
        except Exception:
            continue
        if _clean_domain(j.get("domain", "")) == host and j.get("results"):
            cites.append(j)
            if len(cites) >= 12:
                break
    vis, trend, sov = None, [], []
    if cites:
        s0 = cites[0].get("summary") or cite_summary(cites[0])
        vis = {"score": s0.get("score"), "named_q": s0.get("named_q"), "questions": s0.get("questions"), "date": (cites[0].get("started_at") or "")[:10]}
        trend = [{"date": (c.get("started_at") or "")[:10], "score": (c.get("summary") or cite_summary(c)).get("score")} for c in reversed(cites)]
        rc = _rival_counts(cites[0])
        sov = [{"name": f"{host} (you)", "q": rc["you"], "you": True}] + [{"name": v["name"], "q": v["q"]} for v in rc["rivals"].values()]
        sov = sorted(sov, key=lambda x: -x["q"])[:8]
    open_tasks = [t for t in data["tasks"] if t["status"] in ("pending", "in_progress", "in_review")]
    counts = {s: sum(1 for t in data["tasks"] if t["status"] == s) for s in TASK_STATUSES}
    return {"snapshot": data.get("snapshot") or {}, "refreshed_at": data.get("refreshed_at", ""), "running": bool(job.get("running")),
            "error": job.get("error", ""), "visibility": vis, "trend": trend, "sov": sov, "counts": counts,
            "reviews": (load_reviews(pid).get("latest") or {}).get("summary"),
            "traffic": {k: (load_traffic(pid).get("ga4") or {}).get(k) for k in ("ai_sessions", "ai_change", "share")} if (load_traffic(pid).get("ga4")) else None,
            "traffic_days": load_traffic(pid).get("days"),
            "open_by_cat": {c: sum(1 for t in open_tasks if t.get("category") == c) for c in TASK_CATS},
            "top": sorted(open_tasks, key=lambda t: (TASK_PRIOS.index(t.get("priority", "medium")), t.get("created_at", "")))[:6]}, 200


def update_task(p):
    pid = str(p.get("project_id", ""))
    if not PID_RE.match(pid):
        return {"error": "Choose a client first."}, 400
    with _TASK_LOCK:
        data = load_tasks(pid)
        t = next((x for x in data["tasks"] if x.get("id") == str(p.get("id", ""))), None)
        if not t:
            return {"error": "Task not found."}, 404
        if p.get("delete"):
            if t.get("auto"):
                t["status"] = "dismissed"
            else:
                data["tasks"] = [x for x in data["tasks"] if x is not t]
        if p.get("status") in TASK_STATUSES:
            t["status"] = p["status"]
            t["auto_closed"] = False
            t["note"] = ""
        if p.get("priority") in TASK_PRIOS:
            t["priority"] = p["priority"]
            t["priority_set"] = True
        if "notes" in p:
            t["notes"] = _clean_str(p.get("notes"), 1000)
        t["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _save_tasks(pid, data)
    return {"ok": True}, 200


def add_task(p):
    pid = str(p.get("project_id", ""))
    if not any(x.get("id") == pid for x in load_projects()):
        return {"error": "Choose a client first."}, 400
    title = _clean_str(p.get("title"), 200)
    if not title:
        return {"error": "Give the task a title."}, 400
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    t = {"id": secrets.token_hex(5), "key": "", "source": "manual", "title": title, "why": _clean_str(p.get("why"), 600), "action": "",
         "category": p.get("category") if p.get("category") in TASK_CATS else "content",
         "priority": p.get("priority") if p.get("priority") in TASK_PRIOS else "medium", "url": "", "status": "pending",
         "auto": False, "created_at": now, "updated_at": now}
    with _TASK_LOCK:
        data = load_tasks(pid)
        data["tasks"].append(t)
        _save_tasks(pid, data)
    return t, 200


# ---------------------------------------------------------------- content generation, WordPress drafts, prompt visibility rates
CONTENT_STATUSES = ("brief", "draft", "approved", "published")
CONTENT_KINDS = ("answer", "optimize", "from_url")
_CONTENT_LOCK = threading.Lock()
_WP_LOCK = threading.Lock()


def _content_file(pid):
    return os.path.join(DATA_DIR, "content", pid + ".json")


def _load_content(pid):
    if not PID_RE.match(pid or ""):
        return []
    try:
        with open(_content_file(pid), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except Exception:
        return []


def _save_content(pid, items):
    os.makedirs(os.path.dirname(_content_file(pid)), exist_ok=True)
    tmp = _content_file(pid) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f)
    os.replace(tmp, _content_file(pid))


def _latest_cite_for(proj):
    host = _bare_host(proj["site"])
    return _latest_json(_cite_dir(), lambda j: _clean_domain(j.get("domain", "")) == host and j.get("results"))


def _gap_questions(proj, cite):
    if not cite:
        return []
    ok = [r for r in (cite.get("results") or []) if not r.get("error") and not r.get("no_answer") and r.get("brand")]
    brand = {"names": cite.get("brands") or [], "domain": cite.get("domain", "")}
    stages = {x.get("text"): x.get("stage") for x in proj.get("prompts") or []}
    byq = {}
    for r in ok:
        byq.setdefault(r["prompt"], []).append(r)
    out = []
    for q, rs in byq.items():
        if any(x["brand"].get("mentioned") for x in rs):
            continue
        names = []
        for x in rs:
            for n in (x.get("entities") or []) + [c["label"].split(" (")[0] for c in x.get("competitors") or [] if c.get("mentioned")]:
                if not entity_pos(brand, [n]) and not any(_keys_match(_ent_key(n), _ent_key(y)) for y in names):
                    names.append(n)
        out.append({"question": q, "named": names[:5], "stage": stages.get(q, "")})
    out.sort(key=lambda g: (0 if g["stage"] == "bottom" else 1, -len(g["named"])))
    return out


def _cited_urls(cite):
    if not cite:
        return []
    own = _clean_domain(cite.get("domain", ""))
    counts = {}
    for r in cite.get("results") or []:
        if r.get("error") or r.get("no_answer"):
            continue
        for c in r.get("citations") or []:
            u = re.sub(r"[?#].*$", "", str(c.get("url") or ""))
            if not u.startswith("http") or _domain_match(_host(u), own):
                continue
            e = counts.setdefault(u, {"url": u, "title": str(c.get("title") or "")[:160], "answers": 0, "questions": set()})
            e["answers"] += 1
            e["questions"].add(r.get("prompt"))
    rows = sorted(counts.values(), key=lambda e: -e["answers"])[:25]
    return [dict(e, questions=sorted(q for q in e["questions"] if q)[:5]) for e in rows]


def content_state(pid):
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    cite = _latest_cite_for(proj)
    items = sorted(_load_content(pid), key=lambda x: x.get("updated_at", ""), reverse=True)
    for it in items:
        it["faq_schema"] = faq_schema(it.get("draft") or "")
    return {"items": items, "gaps": _gap_questions(proj, cite), "cited": _cited_urls(cite), "wp": wp_public(pid)}, 200


def _business_context(proj):
    b = proj.get("brand_book") or {}
    lines = [f"Business: {b.get('brand_name') or proj.get('name')}", f"Website: {proj['site']}"]
    for k, label in (("industry", "Industry"), ("short_description", "What it is"), ("key_features", "What it offers"),
                     ("detailed_description", "Details")):
        if b.get(k):
            lines.append(f"{label}: {b[k]}")
    loc = proj.get("location") or ", ".join(x for x in (b.get("city"), b.get("country")) if x)
    if loc:
        lines.append(f"Location: {loc}")
    return "\n".join(lines)


def _md(txt):
    t = (txt or "").strip()
    t = re.sub(r"^```(?:markdown|md)?\s*\n", "", t)
    return re.sub(r"\n```\s*$", "", t).strip()


def content_brief(p):
    key = openrouter_key(None)
    if not key:
        return {"error": "No OpenRouter API key. Save one in Settings first."}, 400
    pid = str(p.get("project_id", ""))
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    if not storage_writable():
        return {"error": f"The server cannot write to {DATA_DIR}."}, 500
    kind = p.get("kind") if p.get("kind") in CONTENT_KINDS else "answer"
    model = _clean_str(p.get("model"), 200) or helper_model()
    lang = WIZ_LANGS.get(proj.get("language") or "en", "English")
    ctx = _business_context(proj)
    system = ("You are a content strategist who writes for generative engine optimization: pages that AI assistants such as ChatGPT, "
              "Gemini and Google AI Overviews understand, trust and quote. Reply in Markdown only, with no preamble.")
    topic = _clean_str(p.get("topic"), 300)
    url = ""
    if kind == "answer":
        if not topic:
            return {"error": "Enter the question or topic."}, 400
        cite = _latest_cite_for(proj)
        named = next((g["named"] for g in _gap_questions(proj, cite) if g["question"] == topic), [])
        user = (f"{ctx}\n\nTarget question: {topic}\n"
                + (f"AI assistants currently name these firms instead of this business: {', '.join(named)}.\n" if named else "")
                + f"\nWrite a content brief, in {lang}, for a page on this business's website that answers the target question better than any "
                "page AI cites today. Use these sections: ## Working title; ## Main question the page answers; ## Opening answer (2 to 3 "
                "sentences that answer the question directly, written as the page would say it); ## Outline (H2 and H3 headings, phrasing some "
                "as the questions customers ask); ## Facts and proof to include (use only facts from the business details; mark anything that "
                "needs confirming with [confirm]); ## FAQ (4 to 6 questions with one-line answers); ## Internal links (pages on the site to link "
                "to); ## Structured data (schema.org types to add).")
        title = topic
    else:
        try:
            url = _normalize_url(str(p.get("url", "")))
        except BlockedURL as e:
            return {"error": str(e)}, 400
        if kind == "optimize" and _bare_host(url) != _bare_host(proj["site"]):
            return {"error": f"Choose a page on {_bare_host(proj['site'])}."}, 400
        ptitle, pdesc, text = _page_excerpt(url, 7000)
        if not text:
            return {"error": "That page could not be read. It may block bots or need JavaScript."}, 400
        if kind == "optimize":
            checks = ""
            rd_, code, _t = _readiness(url)
            if code == 200:
                checks = "\n".join(f"- {c['label']}: {c['detail']}" for c in rd_.get("checks") or [] if c["status"] != "pass")
            user = (f"{ctx}\n\nPage to optimize: {url}\nTitle: {ptitle}\nMeta description: {pdesc}\n"
                    + (f"AI readiness issues found on this page:\n{checks}\n" if checks else "")
                    + f"Page text:\n<<<\n{text}\n>>>\n\nWrite an optimization plan, in {lang}, so AI assistants understand and quote this page. "
                    "Use these sections: ## Main question this page should answer; ## New opening (2 to 3 sentences, ready to paste); "
                    "## Changes, most important first (specific edits: headings to add or rename, sections to add, paragraphs to split, facts to "
                    "add; quote the current text where useful); ## Facts and proof to add (only from the page or business details; mark "
                    "anything to confirm with [confirm]); ## FAQ to add (4 to 6 questions with answers based on the page); ## Title and meta "
                    "description; ## Structured data.")
            title = f"Optimize: {ptitle or url}"
        else:
            user = (f"{ctx}\n\nAI assistants cite this page, which is not on the business's site: {url}\nTitle: {ptitle}\n"
                    + (f"It is cited for questions such as: {topic}\n" if topic else "")
                    + f"Its text:\n<<<\n{text}\n>>>\n\nWrite a content brief, in {lang}, for a page on the business's own site that meets "
                    "the same reader need better and is specific to this business. Do not copy its wording or structure; use it only to "
                    "understand what readers and AI look for. Use these sections: ## Working title; ## Main question the page answers; "
                    "## Why AI cites the source page (what it does well); ## How our page will be better; ## Opening answer (2 to 3 sentences); "
                    "## Outline; ## Facts and proof to include (only from the business details; mark anything to confirm with [confirm]); "
                    "## FAQ (4 to 6 questions); ## Structured data.")
            title = f"From cited page: {ptitle or url}"
    txt, err = or_chat(key, model, system, user, temperature=0.4, timeout=180)
    if err:
        return {"error": err}, 502
    brief = _md(txt)
    m = re.search(r"^##\s*Working title\s*\n+\s*(.+)$", brief, re.M | re.I)
    if m:
        title = _clean_str(m.group(1).strip("*_# "), 200) or title
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    item = {"id": secrets.token_hex(5), "kind": kind, "title": _clean_str(title, 200), "topic": topic, "url": url, "brief": brief[:30000],
            "draft": "", "status": "brief", "model": model, "task_key": _clean_str(p.get("task_key"), 300), "created_at": now, "updated_at": now}
    with _CONTENT_LOCK:
        items = _load_content(pid)
        items.append(item)
        _save_content(pid, items)
    if item["task_key"]:
        with _TASK_LOCK:
            data = load_tasks(pid)
            for t in data["tasks"]:
                if t.get("key") == item["task_key"] and t["status"] == "pending":
                    t.update(status="in_progress", updated_at=now, note="Content brief started.")
            _save_tasks(pid, data)
    return dict(item, faq_schema=""), 200


def content_draft(p):
    key = openrouter_key(None)
    if not key:
        return {"error": "No OpenRouter API key. Save one in Settings first."}, 400
    pid = str(p.get("project_id", ""))
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    item = next((x for x in _load_content(pid) if x.get("id") == str(p.get("id", ""))), None)
    if not item:
        return {"error": "Content not found."}, 404
    brief = str(p.get("brief") or item.get("brief") or "")[:30000]
    model = _clean_str(p.get("model"), 200) or item.get("model") or helper_model()
    lang = WIZ_LANGS.get(proj.get("language") or "en", "English")
    system = ("You write web pages that rank in AI answers: clear, specific, well structured and honest. Reply in Markdown only, "
              "with no preamble.")
    what = "the improved version of the page, ready to replace the current text" if item.get("kind") == "optimize" else "the full page"
    user = (f"{_business_context(proj)}\n\nBrief:\n<<<\n{brief}\n>>>\n\nWrite {what} in {lang}, following the brief. Structure: one H1 title; "
            "an opening paragraph that answers the main question directly in 2 to 3 sentences; H2 sections (phrase some as questions); "
            "short paragraphs, lists and a table where they help; a section headed '## Frequently asked questions' with each question as "
            "an H3 followed by its answer. Use only facts from the brief and the business details. Where a figure, name or claim needs "
            "checking, write it as [confirm: ...]. Do not invent statistics, awards or testimonials. Aim for 900 to 1,400 words.")
    txt, err = or_chat(key, model, system, user, temperature=0.5, timeout=240)
    if err:
        return {"error": err}, 502
    draft = _md(txt)[:60000]
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with _CONTENT_LOCK:
        items = _load_content(pid)
        for it in items:
            if it.get("id") == item["id"]:
                it.update(brief=brief, draft=draft, status="draft" if it.get("status") == "brief" else it.get("status"), updated_at=now)
                m = re.search(r"^#\s+(.+)$", draft, re.M)
                if m and it.get("kind") != "optimize":
                    it["title"] = _clean_str(m.group(1), 200)
                item = it
        _save_content(pid, items)
    return dict(item, faq_schema=faq_schema(draft)), 200


def content_save(p):
    pid = str(p.get("project_id", ""))
    with _CONTENT_LOCK:
        items = _load_content(pid)
        it = next((x for x in items if x.get("id") == str(p.get("id", ""))), None)
        if not it:
            return {"error": "Content not found."}, 404
        if p.get("delete"):
            items = [x for x in items if x is not it]
        else:
            for k, n in (("title", 200), ("brief", 30000), ("draft", 60000)):
                if k in p:
                    it[k] = str(p.get(k) or "")[:n] if k != "title" else _clean_str(p.get(k), n)
            if p.get("status") in CONTENT_STATUSES:
                it["status"] = p["status"]
            it["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _save_content(pid, items)
    return {"ok": True}, 200


def faq_schema(md):
    m = re.search(r"^##\s*(Frequently asked questions|FAQ[s]?)\s*$(.*?)(?=^##\s|\Z)", md or "", re.M | re.I | re.S)
    if not m:
        return ""
    qa = re.findall(r"^###\s*(.+?)\s*$\n(.*?)(?=^###\s|\Z)", m.group(2), re.M | re.S)
    items = []
    for q, a in qa:
        a = re.sub(r"\s+", " ", re.sub(r"[*_`#>]", "", a)).strip()
        if q.strip() and a:
            items.append({"@type": "Question", "name": q.strip().strip("*"), "acceptedAnswer": {"@type": "Answer", "text": a}})
    if not items:
        return ""
    return json.dumps({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": items}, indent=2, ensure_ascii=False)


def _inline_md(s):
    s = _he(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+|/[^)\s]*)\)", r'<a href="\2">\1</a>', s)


def md_to_html(md):
    out, para, lst, tbl = [], [], None, []

    def flush():
        nonlocal para, lst, tbl
        if para:
            out.append("<p>" + _inline_md(" ".join(para)) + "</p>")
            para = []
        if lst:
            tag, rows = lst
            out.append(f"<{tag}>" + "".join(f"<li>{_inline_md(x)}</li>" for x in rows) + f"</{tag}>")
            lst = None
        if tbl:
            rows = [r for r in tbl if not re.match(r"^\|?\s*:?-{2,}", r)]
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            if cells:
                head = "".join(f"<th>{_inline_md(c)}</th>" for c in cells[0])
                body = "".join("<tr>" + "".join(f"<td>{_inline_md(c)}</td>" for c in r) + "</tr>" for r in cells[1:])
                out.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
            tbl = []

    for line in (md or "").splitlines():
        s = line.rstrip()
        h = re.match(r"^(#{1,6})\s+(.*)$", s)
        b = re.match(r"^\s*[-*+]\s+(.*)$", s)
        n = re.match(r"^\s*\d+[.)]\s+(.*)$", s)
        if not s.strip():
            flush()
        elif s.strip().startswith("|"):
            if para or lst:
                flush()
            tbl.append(s)
        elif h:
            flush()
            lvl = len(h.group(1))
            out.append(f"<h{lvl}>{_inline_md(h.group(2))}</h{lvl}>")
        elif b or n:
            tag = "ul" if b else "ol"
            if para or tbl or (lst and lst[0] != tag):
                flush()
            if not lst:
                lst = (tag, [])
            lst[1].append((b or n).group(1))
        else:
            if lst or tbl:
                flush()
            para.append(s.strip())
    flush()
    return "\n".join(out)


# WordPress connection per client (application passwords are stored on the server only)
def _wp_file():
    return os.path.join(DATA_DIR, "wordpress.json")


def _wp_all():
    try:
        with open(_wp_file(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def wp_public(pid):
    c = _wp_all().get(pid) or {}
    return {"user": c.get("user", ""), "url": c.get("url", ""), "ready": bool(c.get("user") and c.get("password"))}


def wp_save(p):
    pid = str(p.get("project_id", ""))
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    try:
        url = _normalize_url(str(p.get("url") or proj["site"]))
    except BlockedURL as e:
        return {"error": str(e)}, 400
    parts = urllib.parse.urlsplit(url)
    with _WP_LOCK:
        d = _wp_all()
        old = d.get(pid) or {}
        new = {"url": f"{parts.scheme}://{parts.netloc}", "user": _clean_str(p.get("user"), 120),
               "password": str(p.get("password") or "").strip()[:200] or old.get("password", "")}
        if p.get("disconnect"):
            d.pop(pid, None)
        else:
            d[pid] = new
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = _wp_file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            pass
        os.replace(tmp, _wp_file())
    return wp_public(pid), 200


def _wp_call(pid, path, payload=None):
    c = _wp_all().get(pid) or {}
    if not (c.get("user") and c.get("password")):
        return None, "Connect WordPress for this client first."
    try:
        _normalize_url(c["url"])
    except BlockedURL as e:
        return None, str(e)
    auth = base64.b64encode(f"{c['user']}:{c['password']}".encode()).decode()
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(c["url"] + path, data=data, method="POST" if data else "GET",
                                 headers={"Authorization": "Basic " + auth, "Content-Type": "application/json", "User-Agent": CHROME_UA})
    try:
        resp = urllib.request.urlopen(req, timeout=60)
        return json.loads(resp.read().decode("utf-8", errors="replace")), None
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return None, "WordPress refused the login. Check the username and application password, and that the user can create posts."
        if e.code == 404:
            return None, "The WordPress REST API was not found at this address. Check the site address, or whether a plugin blocks the REST API."
        return None, f"WordPress answered HTTP {e.code}."
    except Exception as e:
        return None, f"Could not reach WordPress: {type(e).__name__}"


def wp_test(p):
    j, err = _wp_call(str(p.get("project_id", "")), "/wp-json/wp/v2/users/me?context=edit")
    if err:
        return {"error": err}, 400
    return {"ok": True, "name": (j or {}).get("name", ""), "roles": (j or {}).get("roles", [])}, 200


def wp_publish(p):
    pid = str(p.get("project_id", ""))
    item = next((x for x in _load_content(pid) if x.get("id") == str(p.get("id", ""))), None)
    if not item:
        return {"error": "Content not found."}, 404
    if not (item.get("draft") or "").strip():
        return {"error": "Write the draft first."}, 400
    body = re.sub(r"^#\s+.+\n+", "", item["draft"].strip(), count=1)
    j, err = _wp_call(pid, "/wp-json/wp/v2/posts", {"title": item.get("title") or "Draft", "content": md_to_html(body), "status": "draft"})
    if err:
        return {"error": err}, 400
    link = (j or {}).get("link", "")
    edit = f"{(_wp_all().get(pid) or {}).get('url', '')}/wp-admin/post.php?post={(j or {}).get('id')}&action=edit"
    with _CONTENT_LOCK:
        items = _load_content(pid)
        for it in items:
            if it.get("id") == item["id"]:
                it.update(wp_id=(j or {}).get("id"), wp_link=link, wp_edit=edit, updated_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        _save_content(pid, items)
    return {"ok": True, "id": (j or {}).get("id"), "link": link, "edit": edit}, 200


def prompt_rates(domain, runs, test_id=None):
    domain = _clean_domain(domain or "")
    try:
        runs = max(1, min(30, int(runs)))
    except (TypeError, ValueError):
        runs = 8
    only_models = only_prompts = None
    if test_id and re.match(r"^[a-f0-9]{6,20}$", str(test_id)):
        base = CITES.get(test_id)
        if not base:
            try:
                with open(os.path.join(_cite_dir(), test_id + ".json"), encoding="utf-8") as f:
                    base = json.load(f)
            except Exception:
                base = None
        if base:
            only_models, only_prompts = list(base.get("models") or []), set(base.get("prompts") or [])
    tests = []
    for path in _json_files_newest_first(_cite_dir()):
        try:
            with open(path, encoding="utf-8") as f:
                j = json.load(f)
        except Exception:
            continue
        if _clean_domain(j.get("domain", "")) == domain and j.get("results") and j.get("status") != "running":
            tests.append(j)
            if len(tests) >= runs:
                break
    if not tests:
        return {"runs": 0, "engines": [], "rows": []}
    engines, rows = (list(only_models) if only_models else []), {}
    for j in reversed(tests):
        for m in j.get("models") or []:
            if m not in engines and only_models is None:
                engines.append(m)
        for r in j.get("results") or []:
            if r.get("error") or r.get("no_answer") or not r.get("brand"):
                continue
            if only_models is not None and (r.get("model") not in only_models or r.get("prompt") not in only_prompts):
                continue
            row = rows.setdefault(r["prompt"], {"prompt": r["prompt"], "cells": {}, "tests": set(), "named_tests": set()})
            cell = row["cells"].setdefault(r["model"], {"named": 0, "total": 0, "last": None})
            cell["total"] += 1
            hit = bool(r["brand"].get("mentioned"))
            cell["named"] += 1 if hit else 0
            cell["last"] = hit
            row["tests"].add(j["id"])
            if hit:
                row["named_tests"].add(j["id"])
    out = []
    for row in rows.values():
        out.append({"prompt": row["prompt"], "cells": row["cells"], "tests": len(row["tests"]), "named_tests": len(row["named_tests"])})
    out.sort(key=lambda x: -(x["named_tests"] / max(1, x["tests"])))
    return {"runs": len(tests), "engines": engines, "rows": out, "from": (tests[-1].get("started_at") or "")[:10],
            "to": (tests[0].get("started_at") or "")[:10]}


# ---------------------------------------------------------------- review tracking
_REV_LOCK = threading.Lock()
REV_JOBS = {}
try:
    REV_POLL = max(0.2, float(os.environ.get("REVIEWS_POLL") or 15))
except ValueError:
    REV_POLL = 15.0


def _rev_file(pid):
    return os.path.join(DATA_DIR, "reviews", pid + ".json")


def load_reviews(pid):
    if not PID_RE.match(pid or ""):
        return {"settings": {}, "latest": None, "history": []}
    try:
        with open(_rev_file(pid), encoding="utf-8") as f:
            d = json.load(f)
        d.setdefault("settings", {})
        d.setdefault("history", [])
        d.setdefault("latest", None)
        return d
    except Exception:
        return {"settings": {}, "latest": None, "history": []}


def _save_reviews(pid, d):
    os.makedirs(os.path.dirname(_rev_file(pid)), exist_ok=True)
    tmp = _rev_file(pid) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, _rev_file(pid))


def _review_defaults(proj):
    b = proj.get("brand_book") or {}
    name = b.get("brand_name") or (proj.get("brands") or [proj.get("name")])[0]
    city = (b.get("city") or (proj.get("location") or "").split(",")[0]).strip()
    return {"google": f"{name} {city}".strip(), "trustpilot": _bare_host(proj["site"]), "web": True, "brand": name}


def _google_target(s):
    s = (s or "").strip()
    m = re.search(r"(?:cid=|^cid:\s*)(\d{6,25})", s)
    if m:
        return {"cid": m.group(1)}
    m = re.search(r"(ChIJ[\w-]{10,})", s)
    if m:
        return {"place_id": m.group(1)}
    return {"keyword": s[:200]} if s else {}


def _dfs_post_task(path, task):
    body, err = _dfs_request(path, [task], timeout=60)
    if err:
        return None, err
    t = (body.get("tasks") or [{}])[0] or {}
    if t.get("status_code") not in (20000, 20100):
        return None, f"DataForSEO: {t.get('status_message') or t.get('status_code')}"
    return t.get("id"), None


def _dfs_wait_task(get_path, tid, timeout=480):
    t0 = time.time()
    while time.time() - t0 < timeout:
        body, err = _dfs_request(f"{get_path}/{tid}", None, timeout=60)
        if err:
            return None, err
        t = (body.get("tasks") or [{}])[0] or {}
        sc = t.get("status_code")
        if sc == 20000:
            return (t.get("result") or [{}])[0] or {}, None
        if sc == 40102:
            return {}, None
        if sc in (20100, 40601, 40602):
            time.sleep(REV_POLL)
            continue
        return None, f"DataForSEO: {t.get('status_message') or sc}"
    return None, "DataForSEO took too long to collect the reviews. Try again later."


def _parse_reviews(res, source):
    if not res:
        return {"rating": None, "count": 0, "title": "", "items": []}
    rating = res.get("rating") or {}
    items = []
    for it in res.get("items") or []:
        if not isinstance(it, dict):
            continue
        rv = (it.get("rating") or {}).get("value")
        text = it.get("review_text") or it.get("original_review_text") or it.get("review_title") or ""
        items.append({"source": source, "rating": rv, "text": str(text)[:1200],
                      "date": str(it.get("timestamp") or it.get("time_ago") or "")[:19],
                      "author": str(it.get("profile_name") or (it.get("user_profile") or {}).get("name") or "")[:80],
                      "replied": bool(it.get("owner_answer") or it.get("responses")), "url": str(it.get("review_url") or "")[:300]})
    return {"rating": rating.get("value"), "count": res.get("reviews_count") or rating.get("votes_count") or len(items),
            "title": str(res.get("title") or res.get("domain") or "")[:160], "items": items}


def _web_mentions(brand):
    body, err = _dfs_request("/v3/content_analysis/summary/live", [{"keyword": f'"{brand}"', "internal_list_limit": 8}], timeout=90)
    if err:
        return {"error": err}
    t = (body.get("tasks") or [{}])[0] or {}
    if t.get("status_code") != 20000:
        return {"error": f"DataForSEO: {t.get('status_message') or 'request failed'}"}
    res = (t.get("result") or [{}])[0] or {}
    ct, pt = res.get("connotation_types") or {}, res.get("page_types") or {}
    return {"total": int(res.get("total_count") or 0), "positive": int(ct.get("positive") or 0), "negative": int(ct.get("negative") or 0),
            "neutral": int(ct.get("neutral") or 0), "forums": int(pt.get("message-boards") or 0), "news": int(pt.get("news") or 0),
            "top_domains": [{"domain": d.get("domain"), "count": d.get("count")} for d in res.get("top_domains") or [] if isinstance(d, dict)][:8]}


def _review_themes(items):
    key = openrouter_key(None)
    texts = "\n".join(f"- ({i.get('rating')}/5) {i['text'][:400]}" for i in items if i.get("text"))[:12000]
    if not key or not texts:
        return None
    system = "You summarise customer reviews for a marketing agency. Reply with JSON only."
    user = (f"Reviews:\n{texts}\n\nSummarise what customers praise and what they complain about (up to 5 short points each, most frequent "
            "first, in plain words), and suggest up to 4 practical actions that would improve these reviews, which AI assistants read when "
            'recommending businesses. Return only JSON: {"praise": ["..."], "complaints": ["..."], "actions": ["..."]}')
    txt, err = or_chat(key, helper_model(), system, user, temperature=0.2, timeout=120)
    j = extract_json(txt) if not err else None
    if not isinstance(j, dict):
        return None
    return {k: [_clean_str(x, 200) for x in (j.get(k) or []) if isinstance(x, str)][:5] for k in ("praise", "complaints", "actions")}


def _review_findings(latest):
    out = []
    g, tp, web = latest.get("google") or {}, latest.get("trustpilot") or {}, latest.get("web") or {}
    if g.get("rating") is not None and g["rating"] < 4.2:
        out.append(_task("reviews:google-rating", "reviews", f"Raise the Google rating (now {g['rating']})",
                         "AI assistants favour well-rated businesses when they recommend local providers.",
                         "Fix the issues behind recent low ratings, then ask happy customers for reviews.", "reviews", "high"))
    if g and g.get("rating") is not None and (g.get("count") or 0) < 20:
        out.append(_task("reviews:google-count", "reviews", f"Get more Google reviews ({g.get('count') or 0} so far)",
                         "A small number of reviews makes the rating less convincing to customers and AI tools.",
                         "Send a short review request with a direct link after each finished job.", "reviews", "medium"))
    unreplied = [i for i in g.get("items") or [] if (i.get("rating") or 5) <= 3 and not i.get("replied")]
    if unreplied:
        out.append(_task("reviews:unreplied", "reviews", f"Reply to {plural_py(len(unreplied), 'negative Google review')}",
                         "Unanswered complaints are read by customers and AI tools; a calm, helpful reply shows the business cares.",
                         "Reply to each one publicly within a few days and offer to resolve the issue.", "reviews", "medium"))
    if latest.get("trustpilot_checked") and not tp.get("rating"):
        out.append(_task("reviews:trustpilot", "reviews", "Claim or grow the Trustpilot profile",
                         "No Trustpilot reviews were found. AI assistants often cite review platforms when comparing businesses.",
                         "Claim the free Trustpilot profile and invite recent customers to review.", "reviews", "low"))
    if web.get("total", 0) >= 10 and web.get("negative", 0) > 0.3 * max(1, web.get("positive", 0) + web.get("negative", 0) + web.get("neutral", 0)):
        out.append(_task("reviews:web-negative", "reviews", "Address negative mentions around the web",
                         f"{web['negative']} of {web['total']} web mentions read as negative.",
                         "Find the main sources (see Reviews), correct inaccuracies and respond where appropriate.", "reviews", "medium"))
    comp = ((latest.get("themes") or {}).get("complaints") or [])[:1]
    if comp:
        out.append(_task("reviews:complaint", "reviews", f"Fix the most common complaint: {comp[0]}",
                         "It comes up repeatedly in recent reviews.", "Address it in the service, then mention the improvement in replies.",
                         "reviews", "medium"))
    return out


def _reviews_run(proj, settings):
    pid = proj["id"]
    _COST_CTX.set({"feature": "Reviews", "site": _bare_host(proj["site"]), "pid": pid})
    job = REV_JOBS[pid]
    try:
        c = dfs_config()
        country = (proj.get("country") or c["location"] or "United States").split(",")[-1].strip()
        lang = proj.get("language") or c["language"] or "en"
        out = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "errors": [], "settings": settings}
        gid = tid = None
        gt = _google_target(settings.get("google"))
        if gt:
            gid, err = _dfs_post_task("/v3/business_data/google/reviews/task_post",
                                      dict(gt, location_name=country, language_code=lang, depth=40, sort_by="newest"))
            if err:
                out["errors"].append(f"Google: {err}")
        if settings.get("trustpilot"):
            tid, err = _dfs_post_task("/v3/business_data/trustpilot/reviews/task_post",
                                      {"domain": settings["trustpilot"], "depth": 40, "sort_by": "recency"})
            if err:
                out["errors"].append(f"Trustpilot: {err}")
        if settings.get("web"):
            out["web"] = _web_mentions(settings.get("brand") or proj["name"])
            if out["web"].get("error"):
                out["errors"].append("Web mentions: " + out["web"]["error"])
                out["web"] = None
        if gid:
            job["step"] = "Collecting Google reviews"
            res, err = _dfs_wait_task("/v3/business_data/google/reviews/task_get", gid)
            if err:
                out["errors"].append(f"Google: {err}")
            else:
                out["google"] = _parse_reviews(res, "Google")
        if tid:
            job["step"] = "Collecting Trustpilot reviews"
            res, err = _dfs_wait_task("/v3/business_data/trustpilot/reviews/task_get", tid)
            if err:
                out["errors"].append(f"Trustpilot: {err}")
            else:
                out["trustpilot"] = _parse_reviews(res, "Trustpilot")
                out["trustpilot_checked"] = True
        items = (out.get("google") or {}).get("items", []) + (out.get("trustpilot") or {}).get("items", [])
        job["step"] = "Summarising what customers say"
        out["themes"] = _review_themes(items[:80])
        rated = [(s["rating"], s.get("count") or 0) for s in (out.get("google"), out.get("trustpilot")) if s and s.get("rating")]
        score = None
        if rated:
            avg = sum(r for r, _n in rated) / len(rated)
            score = max(0, round(avg / 5 * 100 - (10 if sum(n for _r, n in rated) < 20 else 0)))
        stars = [i["rating"] for i in items if i.get("rating") is not None]
        web = out.get("web") or {}
        out["summary"] = {"score": score, "google_rating": (out.get("google") or {}).get("rating"), "google_count": (out.get("google") or {}).get("count"),
                          "tp_rating": (out.get("trustpilot") or {}).get("rating"), "tp_count": (out.get("trustpilot") or {}).get("count"),
                          "positive": sum(1 for r in stars if r >= 4), "neutral": sum(1 for r in stars if r == 3), "negative": sum(1 for r in stars if r <= 2),
                          "web_total": web.get("total"), "web_negative": web.get("negative")}
        with _REV_LOCK:
            d = load_reviews(pid)
            d["latest"] = out
            d["history"] = ([{"at": out["at"], **out["summary"]}] + d["history"])[:24]
            _save_reviews(pid, d)
        if out.get("google") or out.get("trustpilot") or out.get("web"):
            _merge_tasks(pid, _review_findings(out), {"reviews"}, None)
    except Exception as e:
        job["error"] = f"Review check failed: {type(e).__name__}: {e}"[:300]
    finally:
        job["running"] = False


def start_reviews(p):
    pid = str(p.get("project_id", ""))
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    if not dfs_public()["ready"]:
        return {"error": "Review tracking needs a DataForSEO login. Add it in Settings."}, 400
    if (REV_JOBS.get(pid) or {}).get("running"):
        return {"ok": True, "running": True}, 200
    dflt = _review_defaults(proj)
    settings = {"google": _clean_str(p.get("google"), 300), "trustpilot": _clean_domain(str(p.get("trustpilot") or "")),
                "web": bool(p.get("web", True)), "brand": _clean_str(p.get("brand"), 100) or dflt["brand"]}
    if not (settings["google"] or settings["trustpilot"] or settings["web"]):
        return {"error": "Choose at least one source."}, 400
    with _REV_LOCK:
        d = load_reviews(pid)
        d["settings"] = settings
        _save_reviews(pid, d)
    REV_JOBS[pid] = {"running": True, "error": "", "step": "Starting", "started": time.time()}
    threading.Thread(target=_reviews_run, args=(proj, settings), daemon=True).start()
    return {"ok": True, "running": True}, 200


def reviews_state(pid):
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    d = load_reviews(pid)
    job = REV_JOBS.get(pid) or {}
    return {"settings": d.get("settings") or _review_defaults(proj), "latest": d.get("latest"), "history": d.get("history") or [],
            "running": bool(job.get("running")), "step": job.get("step", ""), "error": job.get("error", "")}, 200


# ---------------------------------------------------------------- MCP connection (read access for AI assistants)
MCP_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")


def mcp_token():
    return load_settings().get("mcp_token") or ""


def _find_client(name):
    items = load_projects()
    n = str(name or "").strip().lower()
    if not n:
        return None
    for p in items:
        if p["id"] == n or p["name"].lower() == n:
            return p
    for p in items:
        if n in p["name"].lower() or n in _bare_host(p["site"]):
            return p
    return None


_CLIENT_ARG = {"client": {"type": "string", "description": "Client name, website or id (see list_clients)"}}
MCP_TOOLS = [
    {"name": "list_clients", "description": "List the agency's clients with their websites.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_dashboard", "description": "A client's scores (AI visibility, GEO score, site health, page speed, reviews), open task counts and top tasks.",
     "inputSchema": {"type": "object", "properties": _CLIENT_ARG, "required": ["client"]}},
    {"name": "get_visibility", "description": "Latest AI answer test for a client: questions named on, top-3 placements, results per engine, who AI names instead, and the questions competitors win.",
     "inputSchema": {"type": "object", "properties": _CLIENT_ARG, "required": ["client"]}},
    {"name": "get_prompt_rates", "description": "How often each prompt named the client across recent tests, per engine.",
     "inputSchema": {"type": "object", "properties": dict(_CLIENT_ARG, runs={"type": "integer", "description": "How many recent tests (default 8)"}), "required": ["client"]}},
    {"name": "get_tasks", "description": "A client's GEO tasks, optionally filtered by status (pending, in_progress, in_review, completed).",
     "inputSchema": {"type": "object", "properties": dict(_CLIENT_ARG, status={"type": "string"}), "required": ["client"]}},
    {"name": "update_task_status", "description": "Move one of a client's tasks to another status.",
     "inputSchema": {"type": "object", "properties": dict(_CLIENT_ARG, task_id={"type": "string"},
                                                          status={"type": "string", "enum": list(TASK_STATUSES)}), "required": ["client", "task_id", "status"]}},
    {"name": "get_reviews", "description": "A client's latest review check: ratings, counts, sentiment, what customers praise and complain about.",
     "inputSchema": {"type": "object", "properties": _CLIENT_ARG, "required": ["client"]}},
    {"name": "get_ai_traffic", "description": "A client's latest AI referral traffic from Google Analytics (visits from ChatGPT, Perplexity, Gemini, Copilot, Claude and others) and Search Console clicks.",
     "inputSchema": {"type": "object", "properties": _CLIENT_ARG, "required": ["client"]}},
    {"name": "get_content", "description": "A client's content pieces (briefs and drafts) with their status.",
     "inputSchema": {"type": "object", "properties": _CLIENT_ARG, "required": ["client"]}},
]


def mcp_call(name, args):
    if name == "list_clients":
        return [{"id": p["id"], "name": p["name"], "site": p["site"]} for p in load_projects()]
    p = _find_client(args.get("client"))
    if not p:
        raise ValueError("No client matches that name. Call list_clients to see the clients.")
    if name == "get_dashboard":
        body, _c = dash_state(p["id"])
        snap = body.get("snapshot") or {}
        return {"client": p["name"], "refreshed_at": body.get("refreshed_at"), "visibility": body.get("visibility"),
                "geo_score": snap.get("geo"), "site_health": (snap.get("health") or {}).get("score"),
                "page_speed": (snap.get("speed") or {}).get("score"), "reviews": (load_reviews(p["id"]).get("latest") or {}).get("summary"),
                "task_counts": body.get("counts"), "top_open_tasks": [{"id": t["id"], "title": t["title"], "priority": t["priority"], "status": t["status"]} for t in body.get("top") or []]}
    if name == "get_visibility":
        cite = _latest_cite_for(p)
        if not cite:
            return {"client": p["name"], "note": "No AI answer test yet."}
        s = cite.get("summary") or cite_summary(cite)
        ok = [r for r in cite.get("results") or [] if not r.get("error") and not r.get("no_answer") and r.get("brand")]
        engines = {}
        for r in ok:
            e = engines.setdefault(DFS_ENGINES.get(r["model"], r["model"]), {"answers": 0, "named": 0})
            e["answers"] += 1
            e["named"] += 1 if r["brand"].get("mentioned") else 0
        rc = _rival_counts(cite)
        return {"client": p["name"], "tested_at": cite.get("started_at"), "questions": s.get("questions"), "named_on_questions": s.get("named_q"),
                "top3_questions": s.get("top3_q"), "visibility_score": s.get("score"), "by_engine": engines,
                "who_ai_names_instead": sorted(({"name": v["name"], "questions": v["q"]} for v in rc["rivals"].values()), key=lambda x: -x["questions"])[:10],
                "questions_competitors_win": _gap_questions(p, cite)[:25]}
    if name == "get_prompt_rates":
        return prompt_rates(_bare_host(p["site"]), args.get("runs") or 8)
    if name == "get_tasks":
        st = args.get("status")
        return [{"id": t["id"], "title": t["title"], "priority": t["priority"], "status": t["status"], "category": t.get("category"),
                 "why": t.get("why"), "action": t.get("action")} for t in load_tasks(p["id"])["tasks"] if not st or t["status"] == st][:100]
    if name == "update_task_status":
        body, code = update_task({"project_id": p["id"], "id": args.get("task_id"), "status": args.get("status")})
        if code != 200:
            raise ValueError(body.get("error") or "Could not update the task.")
        return {"ok": True}
    if name == "get_reviews":
        latest = load_reviews(p["id"]).get("latest")
        if not latest:
            return {"client": p["name"], "note": "No review check yet."}
        return {"client": p["name"], "checked_at": latest.get("at"), "summary": latest.get("summary"), "themes": latest.get("themes"),
                "web_mentions": latest.get("web"), "errors": latest.get("errors")}
    if name == "get_ai_traffic":
        t = load_traffic(p["id"])
        if not t:
            return {"client": p["name"], "note": "No traffic data yet. Link GA4 or Search Console on the AI traffic page and refresh."}
        g = dict(t.get("ga4") or {})
        g.pop("daily", None)
        return {"client": p["name"], "fetched_at": t.get("fetched_at"), "days": t.get("days"), "ga4": g or None,
                "search_console": {k: v for k, v in (t.get("gsc") or {}).items() if k != "pages"} or None, "errors": t.get("errors")}
    if name == "get_content":
        return [{"id": c["id"], "title": c["title"], "kind": c["kind"], "status": c["status"], "updated_at": c.get("updated_at"),
                 "wordpress": c.get("wp_edit")} for c in _load_content(p["id"])]
    raise ValueError(f"Unknown tool: {name}")


def handle_mcp(msg):
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:
        return None
    if method == "initialize":
        want = (msg.get("params") or {}).get("protocolVersion")
        return {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": want if want in MCP_VERSIONS else MCP_VERSIONS[0],
                "capabilities": {"tools": {"listChanged": False}}, "serverInfo": {"name": "clay-visibility-studio", "version": "1.0"},
                "instructions": "AI visibility data for the agency's clients: scores, AI answer tests, competitor gaps, tasks, reviews and content."}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": MCP_TOOLS}}
    if method == "tools/call":
        params = msg.get("params") or {}
        try:
            data = mcp_call(str(params.get("name") or ""), params.get("arguments") or {})
            text, is_err = json.dumps(data, ensure_ascii=False, default=str)[:100000], False
        except Exception as e:
            text, is_err = str(e)[:500], True
        return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": is_err}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def mcp_http(handler, token):
    tok = mcp_token()
    if not tok or not hmac.compare_digest(str(token), tok):
        return handler._json({"error": "Not found"}, 404)
    try:
        length = int(handler.headers.get("Content-Length", 0))
        if length > MAX_BODY:
            return handler._json({"error": "Request too large"}, 413)
        msg = json.loads(handler.rfile.read(length) or b"{}")
    except Exception:
        return handler._json({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, 400)
    if isinstance(msg, list):
        resp = [r for r in (handle_mcp(m) for m in msg) if r is not None]
    else:
        resp = handle_mcp(msg)
    if resp is None or resp == []:
        return handler._send(202, "", "text/plain; charset=utf-8")
    return handler._json(resp)


def set_mcp(action):
    if action == "create":
        save_settings({"mcp_token": secrets.token_urlsafe(24)})
    elif action == "off":
        save_settings({"mcp_token": None})
    return settings_public(), 200


# ---------------------------------------------------------------- AI traffic: Google Analytics 4 and Search Console
G_AUTH_URL = os.environ.get("GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth")
G_TOKEN_URL = os.environ.get("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
GA_ADMIN_URL = os.environ.get("GA_ADMIN_URL", "https://analyticsadmin.googleapis.com/v1beta").rstrip("/")
GA_DATA_URL = os.environ.get("GA_DATA_URL", "https://analyticsdata.googleapis.com/v1beta").rstrip("/")
GSC_URL = os.environ.get("GSC_URL", "https://www.googleapis.com/webmasters/v3").rstrip("/")
G_SCOPES = "openid email https://www.googleapis.com/auth/analytics.readonly https://www.googleapis.com/auth/webmasters.readonly"
AI_SOURCES = [("ChatGPT", r"chatgpt|openai"), ("Perplexity", r"perplexity"), ("Gemini", r"gemini|bard\.google"),
              ("Copilot", r"copilot|edgeservices"), ("Claude", r"claude|anthropic"), ("DeepSeek", r"deepseek"), ("Grok", r"grok|x\.ai"),
              ("Meta AI", r"meta\.ai"), ("Mistral", r"mistral"), ("You.com", r"you\.com"), ("Phind", r"phind"), ("Poe", r"poe\.com")]
AI_REGEX = "|".join(r for _n, r in AI_SOURCES)
QUESTION_RE = r"^(who|what|when|where|why|how|which|best|top|can|should|is|are|do|does)\b"
_G_STATES = {}
_G_TOKEN = {"token": None, "exp": 0}
_G_LOCK = threading.Lock()
_G_LAST = {"error": ""}


def google_cfg():
    g = load_settings().get("google") or {}
    return {"client_id": os.environ.get("GOOGLE_CLIENT_ID") or g.get("client_id", ""),
            "client_secret": os.environ.get("GOOGLE_CLIENT_SECRET") or g.get("client_secret", ""),
            "refresh": g.get("refresh_token", ""), "email": g.get("email", "")}


def google_public():
    c = google_cfg()
    return {"client_id": c["client_id"], "secret_set": bool(c["client_secret"]), "connected": bool(c["refresh"]),
            "email": c["email"], "error": _G_LAST["error"]}


def _g_save(**kw):
    g = dict(load_settings().get("google") or {})
    g.update(kw)
    save_settings({"google": g})
    with _G_LOCK:
        _G_TOKEN.update(token=None, exp=0)


def _g_form(url, form):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=30).read().decode()), None
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode())
        except Exception:
            j = {}
        if j.get("error") == "invalid_grant":
            return None, "Google access was revoked or has expired. Reconnect the Google account in Settings."
        if j.get("error") == "invalid_client":
            return None, "Google rejected the OAuth client ID or secret. Check them in Settings."
        return None, f"Google answered HTTP {e.code}: {j.get('error_description') or j.get('error') or ''}".strip()
    except Exception as e:
        return None, f"Could not reach Google: {type(e).__name__}"


def google_token():
    with _G_LOCK:
        if _G_TOKEN["token"] and time.time() < _G_TOKEN["exp"] - 60:
            return _G_TOKEN["token"], None
    c = google_cfg()
    if not c["refresh"]:
        return None, "Connect a Google account in Settings first."
    j, err = _g_form(G_TOKEN_URL, {"client_id": c["client_id"], "client_secret": c["client_secret"],
                                   "refresh_token": c["refresh"], "grant_type": "refresh_token"})
    if err:
        return None, err
    with _G_LOCK:
        _G_TOKEN.update(token=j.get("access_token"), exp=time.time() + int(j.get("expires_in") or 3600))
    return _G_TOKEN["token"], None


def _g_api(url, payload=None):
    tok, err = google_token()
    if err:
        return None, err
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                 headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read().decode() or "{}"), None
    except urllib.error.HTTPError as e:
        try:
            msg = (json.loads(e.read().decode()).get("error") or {}).get("message", "")
        except Exception:
            msg = ""
        if e.code == 403:
            return None, f"Google refused access: {msg or 'check that the API is enabled and the account can see this property.'}"[:300]
        return None, f"Google answered HTTP {e.code}: {msg}"[:300]
    except Exception as e:
        return None, f"Could not reach Google: {type(e).__name__}"


def google_oauth_start(handler):
    c = google_cfg()
    if not (c["client_id"] and c["client_secret"]):
        return handler._redirect("/#/settings")
    state = secrets.token_urlsafe(24)
    now = time.time()
    for k in [k for k, v in _G_STATES.items() if v[0] < now]:
        _G_STATES.pop(k, None)
    redirect = f"{'https' if handler._secure() else 'http'}://{handler.headers.get('Host', '')}/oauth/google/callback"
    _G_STATES[state] = (now + 600, redirect)
    q = {"client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": G_SCOPES,
         "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state}
    return handler._redirect(G_AUTH_URL + "?" + urllib.parse.urlencode(q))


def google_oauth_callback(handler, query):
    q = urllib.parse.parse_qs(query)
    state, code = (q.get("state") or [""])[0], (q.get("code") or [""])[0]
    entry = _G_STATES.pop(state, None)
    if not entry or entry[0] < time.time():
        _G_LAST["error"] = "The Google sign-in expired or did not match. Try connecting again."
    elif (q.get("error") or [""])[0]:
        _G_LAST["error"] = f"Google sign-in was cancelled ({q['error'][0]})."
    else:
        c = google_cfg()
        j, err = _g_form(G_TOKEN_URL, {"client_id": c["client_id"], "client_secret": c["client_secret"], "code": code,
                                       "redirect_uri": entry[1], "grant_type": "authorization_code"})
        if err:
            _G_LAST["error"] = err
        elif not j.get("refresh_token"):
            _G_LAST["error"] = "Google did not return long-term access. Remove the app's access in your Google account and connect again."
        else:
            email = ""
            try:
                part = (j.get("id_token") or "").split(".")[1]
                email = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("email", "")
            except Exception:
                pass
            _g_save(refresh_token=j["refresh_token"], email=email)
            _G_LAST["error"] = ""
    return handler._redirect("/#/settings")


def google_disconnect():
    _g_save(refresh_token="", email="")
    return settings_public(), 200


def google_properties():
    out, errors = {"ga4": [], "gsc": []}, []
    token = ""
    for _i in range(5):
        j, err = _g_api(f"{GA_ADMIN_URL}/accountSummaries?pageSize=200" + (f"&pageToken={urllib.parse.quote(token)}" if token else ""))
        if err:
            errors.append("Google Analytics: " + err)
            break
        for acc in j.get("accountSummaries") or []:
            for ps in acc.get("propertySummaries") or []:
                out["ga4"].append({"id": ps.get("property"), "name": ps.get("displayName"), "account": acc.get("displayName")})
        token = j.get("nextPageToken") or ""
        if not token:
            break
    j, err = _g_api(f"{GSC_URL}/sites")
    if err:
        errors.append("Search Console: " + err)
    else:
        out["gsc"] = [{"site": s.get("siteUrl"), "permission": s.get("permissionLevel")} for s in j.get("siteEntry") or []
                      if s.get("permissionLevel") != "siteUnverifiedUser"]
    out["errors"] = errors
    return out, 200


def link_google(p):
    pid = str(p.get("project_id", ""))
    ga4, gsc = str(p.get("ga4_property") or "").strip(), str(p.get("gsc_site") or "").strip()[:300]
    if ga4 and not re.match(r"^properties/\d+$", ga4):
        return {"error": "Choose a GA4 property from the list."}, 400
    with _PROJ_LOCK:
        items = load_projects()
        it = next((x for x in items if x.get("id") == pid), None)
        if not it:
            return {"error": "Choose a client first."}, 400
        it["ga4_property"], it["gsc_site"] = ga4, gsc
        _write_projects(items)
    return {"ok": True}, 200


def _ga_rows(rep):
    dims = [h["name"] for h in rep.get("dimensionHeaders") or []]
    mets = [h["name"] for h in rep.get("metricHeaders") or []]
    out = []
    for r in rep.get("rows") or []:
        d = {k: v.get("value") for k, v in zip(dims, r.get("dimensionValues") or [])}
        for k, v in zip(mets, r.get("metricValues") or []):
            try:
                d[k] = float(v.get("value") or 0)
            except ValueError:
                d[k] = 0.0
        out.append(d)
    return out


def _ai_engine(source):
    s = (source or "").lower()
    return next((n for n, rx in AI_SOURCES if re.search(rx, s)), "Other AI")


def _traffic_file(pid):
    return os.path.join(DATA_DIR, "traffic", pid + ".json")


def load_traffic(pid):
    if not PID_RE.match(pid or ""):
        return {}
    try:
        with open(_traffic_file(pid), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _pct_change(cur, prev):
    return None if not prev else round(100 * (cur - prev) / prev)


def traffic_refresh(p):
    pid = str(p.get("project_id", ""))
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    days = 90 if str(p.get("days")) == "90" else 28
    prop, site = proj.get("ga4_property"), proj.get("gsc_site")
    if not prop and not site:
        return {"error": "Link a GA4 property or a Search Console site first."}, 400
    out = {"fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"), "days": days, "ga4": None, "gsc": None, "errors": []}
    cur = {"startDate": f"{days}daysAgo", "endDate": "yesterday"}
    prev = {"startDate": f"{2 * days}daysAgo", "endDate": f"{days + 1}daysAgo"}
    flt = {"filter": {"fieldName": "sessionSource", "stringFilter": {"matchType": "PARTIAL_REGEXP", "value": AI_REGEX, "caseSensitive": False}}}
    if prop:
        base = f"{GA_DATA_URL}/{prop}:runReport"
        a, err = _g_api(base, {"dateRanges": [cur, prev], "dimensions": [{"name": "sessionSource"}], "dimensionFilter": flt, "limit": 250,
                               "metrics": [{"name": "sessions"}, {"name": "engagedSessions"}, {"name": "keyEvents"}, {"name": "totalRevenue"}]})
        if err:
            out["errors"].append("Google Analytics: " + err)
        else:
            b, _e1 = _g_api(base, {"dateRanges": [cur], "dimensions": [{"name": "date"}], "metrics": [{"name": "sessions"}],
                                   "dimensionFilter": flt, "limit": 1000})
            c, _e2 = _g_api(base, {"dateRanges": [cur], "dimensions": [{"name": "landingPage"}], "dimensionFilter": flt, "limit": 15,
                                   "metrics": [{"name": "sessions"}, {"name": "keyEvents"}], "orderBys": [{"metric": {"metricName": "sessions"}, "desc": True}]})
            d, _e3 = _g_api(base, {"dateRanges": [cur, prev], "dimensions": [{"name": "sessionDefaultChannelGroup"}], "limit": 50,
                                   "metrics": [{"name": "sessions"}, {"name": "engagedSessions"}, {"name": "keyEvents"}]})
            eng = {}
            for r in _ga_rows(a):
                e = eng.setdefault(_ai_engine(r.get("sessionSource")), {"sessions": 0, "prev": 0, "engaged": 0, "key_events": 0, "revenue": 0, "sources": set()})
                if r.get("dateRange", "date_range_0") == "date_range_0":
                    e["sessions"] += r.get("sessions", 0)
                    e["engaged"] += r.get("engagedSessions", 0)
                    e["key_events"] += r.get("keyEvents", 0)
                    e["revenue"] += r.get("totalRevenue", 0)
                    e["sources"].add(r.get("sessionSource"))
                else:
                    e["prev"] += r.get("sessions", 0)
            ai_cur = sum(e["sessions"] for e in eng.values())
            ai_prev = sum(e["prev"] for e in eng.values())
            ch = {"cur": {}, "prev": {}}
            for r in _ga_rows(d or {}):
                k = "cur" if r.get("dateRange", "date_range_0") == "date_range_0" else "prev"
                ch[k][r.get("sessionDefaultChannelGroup")] = r
            total_cur = sum(x.get("sessions", 0) for x in ch["cur"].values())
            total_prev = sum(x.get("sessions", 0) for x in ch["prev"].values())
            org = ch["cur"].get("Organic Search") or {}
            org_prev = (ch["prev"].get("Organic Search") or {}).get("sessions", 0)
            engaged = sum(e["engaged"] for e in eng.values())
            out["ga4"] = {
                "property": prop, "ai_sessions": int(ai_cur), "ai_prev": int(ai_prev), "ai_change": _pct_change(ai_cur, ai_prev),
                "all_sessions": int(total_cur), "all_prev": int(total_prev), "share": round(100 * ai_cur / total_cur, 1) if total_cur else None,
                "ai_engagement": round(100 * engaged / ai_cur) if ai_cur else None,
                "organic_sessions": int(org.get("sessions", 0)), "organic_change": _pct_change(org.get("sessions", 0), org_prev),
                "organic_engagement": round(100 * org.get("engagedSessions", 0) / org["sessions"]) if org.get("sessions") else None,
                "key_events": int(sum(e["key_events"] for e in eng.values())), "revenue": round(sum(e["revenue"] for e in eng.values()), 2),
                "engines": sorted([{"name": n, "sessions": int(e["sessions"]), "prev": int(e["prev"]), "change": _pct_change(e["sessions"], e["prev"]),
                                    "engagement": round(100 * e["engaged"] / e["sessions"]) if e["sessions"] else None,
                                    "key_events": int(e["key_events"]), "revenue": round(e["revenue"], 2),
                                    "sources": sorted(s for s in e["sources"] if s)[:5]} for n, e in eng.items()], key=lambda x: -x["sessions"]),
                "daily": sorted(({"date": r.get("date"), "sessions": int(r.get("sessions", 0))} for r in _ga_rows(b or {})), key=lambda x: x["date"] or ""),
                "pages": [{"page": r.get("landingPage"), "sessions": int(r.get("sessions", 0)), "key_events": int(r.get("keyEvents", 0))} for r in _ga_rows(c or {})]}
    if site:
        end = datetime.date.today() - datetime.timedelta(days=3)
        start = end - datetime.timedelta(days=days - 1)
        pend = start - datetime.timedelta(days=1)
        pstart = pend - datetime.timedelta(days=days - 1)
        url = f"{GSC_URL}/sites/{urllib.parse.quote(site, safe='')}/searchAnalytics/query"
        rng = {"startDate": start.isoformat(), "endDate": end.isoformat()}
        tot, err = _g_api(url, dict(rng, dimensions=[]))
        if err:
            out["errors"].append("Search Console: " + err)
        else:
            ptot, _e = _g_api(url, {"startDate": pstart.isoformat(), "endDate": pend.isoformat(), "dimensions": []})
            qs, _e = _g_api(url, dict(rng, dimensions=["query"], rowLimit=25))
            qq, _e = _g_api(url, dict(rng, dimensions=["query"], rowLimit=25, dimensionFilterGroups=[{"filters": [
                {"dimension": "query", "operator": "includingRegex", "expression": QUESTION_RE}]}]))
            pg, _e = _g_api(url, dict(rng, dimensions=["page"], rowLimit=10))
            t0 = ((tot or {}).get("rows") or [{}])[0]
            t1 = ((ptot or {}).get("rows") or [{}])[0]
            row = lambda r: {"key": (r.get("keys") or [""])[0], "clicks": int(r.get("clicks", 0)), "impressions": int(r.get("impressions", 0)),
                             "ctr": round(100 * r.get("ctr", 0), 1), "position": round(r.get("position", 0), 1)}
            out["gsc"] = {"site": site, "from": start.isoformat(), "to": end.isoformat(),
                          "clicks": int(t0.get("clicks", 0)), "clicks_change": _pct_change(t0.get("clicks", 0), t1.get("clicks", 0)),
                          "impressions": int(t0.get("impressions", 0)), "impressions_change": _pct_change(t0.get("impressions", 0), t1.get("impressions", 0)),
                          "ctr": round(100 * t0.get("ctr", 0), 1), "position": round(t0.get("position", 0), 1),
                          "queries": [row(r) for r in (qs or {}).get("rows") or []], "questions": [row(r) for r in (qq or {}).get("rows") or []],
                          "pages": [row(r) for r in (pg or {}).get("rows") or []]}
    os.makedirs(os.path.dirname(_traffic_file(pid)), exist_ok=True)
    with open(_traffic_file(pid), "w", encoding="utf-8") as f:
        json.dump(out, f)
    return out, 200


# ---------------------------------------------------------------- agency portfolio
def portfolio():
    projs = load_projects()
    hosts = {_bare_host(p["site"]) for p in projs}
    cites = {}
    for path in _json_files_newest_first(_cite_dir()):
        try:
            with open(path, encoding="utf-8") as f:
                j = json.load(f)
        except Exception:
            continue
        h = _clean_domain(j.get("domain", ""))
        if h in hosts and j.get("results") and j.get("status") != "running" and len(cites.get(h, [])) < 2:
            s = j.get("summary") or cite_summary(j)
            cites.setdefault(h, []).append(dict(s, at=(j.get("started_at") or "")[:10]))
    rows = []
    for p in projs:
        pid, host = p["id"], _bare_host(p["site"])
        cs = cites.get(host, [])
        vis = cs[0].get("score") if cs else None
        prev = cs[1].get("score") if len(cs) > 1 else None
        tr = load_traffic(pid).get("ga4") or {}
        rv = (load_reviews(pid).get("latest") or {}).get("summary") or {}
        td = load_tasks(pid)
        open_t = [t for t in td["tasks"] if t["status"] in ("pending", "in_progress", "in_review")]
        snap = td.get("snapshot") or {}
        m = monitor_defaults(p.get("monitor"))
        rows.append({"id": pid, "name": p["name"], "site": p["site"],
                     "visibility": vis, "visibility_change": (vis - prev) if vis is not None and prev is not None else None,
                     "named_q": cs[0].get("named_q") if cs else None, "questions": cs[0].get("questions") if cs else None,
                     "tested_at": cs[0].get("at") if cs else "",
                     "ai_visits": tr.get("ai_sessions"), "ai_change": tr.get("ai_change"), "reviews": rv.get("score"),
                     "geo": snap.get("geo"), "speed": (snap.get("speed") or {}).get("score"),
                     "open": len(open_t), "high": sum(1 for t in open_t if t.get("priority") == "high"),
                     "monitor": {k: m.get(k) for k in ("enabled", "frequency", "last_run", "last_summary", "next_run", "scan", "cite", "dashboard", "traffic", "reviews")},
                     "running": MON_RUNNING.get(pid, ""), "alert": bool(re.search(r"problem", m.get("last_summary") or "")),
                     "last_report": ((list_reports(pid)["reports"] or [{}])[0].get("created_at") or "")[:10]})
    return {"clients": rows, "now": time.time()}


# ---------------------------------------------------------------- cost tracker
_COST_LOCK = threading.Lock()
COST_FEATURES = [("/api/onboard/", "Client setup"), ("/api/content/", "Content"), ("/api/market", "Market view"),
                 ("/api/cite/ideas", "Question ideas"), ("/api/cite/outreach", "Outreach drafts"), ("/api/accuracy/", "Accuracy checks"),
                 ("/api/prospects", "Prospect audits"), ("/api/ask", "AI test"), ("/api/ready", "Page rewrites"), ("/api/llms", "llms.txt drafts")]


def _cost_site(v):
    v = str(v or "").strip()
    if not v:
        return ""
    return _bare_host(v) if "://" in v else _clean_domain(v)


def set_cost_ctx(path, payload):
    feature = next((f for pre, f in COST_FEATURES if path.startswith(pre)), "Other")
    site = ""
    pid = str((payload or {}).get("project_id") or "")
    proj = next((x for x in load_projects() if x.get("id") == pid), None) if pid else None
    if proj:
        site = proj["site"]
    site = site or (payload or {}).get("site") or (payload or {}).get("domain") or (payload or {}).get("url") or ""
    try:
        _COST_CTX.set({"feature": feature, "site": _cost_site(site), "pid": proj["id"] if proj else ""})
    except Exception:
        pass


def log_cost(provider, cost, detail=""):
    try:
        cost = float(cost or 0)
    except (TypeError, ValueError):
        return
    if cost <= 0:
        return
    ctx = _COST_CTX.get() or {}
    rec = {"t": int(time.time()), "p": provider, "f": ctx.get("feature") or "Other", "s": ctx.get("site") or "", "pr": ctx.get("pid") or "", "c": round(cost, 6),
           "d": str(detail or "")[:80]}
    try:
        d = os.path.join(DATA_DIR, "costs")
        with _COST_LOCK:
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, time.strftime("%Y-%m") + ".jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
    except Exception:
        pass


def cost_report(month):
    month = month if re.match(r"^\d{4}-\d{2}$", month or "") else time.strftime("%Y-%m")
    d = os.path.join(DATA_DIR, "costs")
    months = sorted((f[:-6] for f in os.listdir(d) if f.endswith(".jsonl")), reverse=True) if os.path.isdir(d) else []
    if time.strftime("%Y-%m") not in months:
        months.insert(0, time.strftime("%Y-%m"))
    recs = []
    try:
        with open(os.path.join(d, month + ".jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    recs.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    projs = load_projects()
    by_pid = {p["id"]: p["name"] for p in projs}
    names = {_bare_host(p["site"]): p["name"] for p in projs}
    names.update({_bare_host(x.get("site", "")): "Prospect: " + (x.get("name") or _bare_host(x.get("site", ""))) for x in _prospect_list() if _bare_host(x.get("site", "")) not in names})
    prov, feat, cli, day = {}, {}, {}, {}
    for r in recs:
        c, p = r.get("c", 0), r.get("p", "Other")
        prov[p] = prov.get(p, 0) + c
        feat[r.get("f", "Other")] = feat.get(r.get("f", "Other"), 0) + c
        name = by_pid.get(r.get("pr")) or names.get(r.get("s"), r.get("s") or "Not linked to a client")
        e = cli.setdefault(name, {"name": name, "OpenRouter": 0, "DataForSEO": 0, "total": 0, "calls": 0})
        e[p] = e.get(p, 0) + c
        e["total"] += c
        e["calls"] += 1
        dd = time.strftime("%d", time.localtime(r.get("t", 0)))
        day[dd] = day.get(dd, 0) + c
    rnd = lambda v: round(v, 4)
    return {"month": month, "months": months, "total": rnd(sum(prov.values())), "calls": len(recs),
            "by_provider": {k: rnd(v) for k, v in prov.items()},
            "by_feature": [{"name": k, "cost": rnd(v)} for k, v in sorted(feat.items(), key=lambda x: -x[1])],
            "by_client": sorted(({**e, "OpenRouter": rnd(e["OpenRouter"]), "DataForSEO": rnd(e["DataForSEO"]), "total": rnd(e["total"])} for e in cli.values()),
                                key=lambda x: -x["total"]),
            "by_day": [{"day": k, "cost": rnd(v)} for k, v in sorted(day.items())]}


def cost_balances():
    out = {}
    key = openrouter_key(None)
    if key:
        try:
            url = OPENROUTER_URL.replace("/chat/completions", "/credits")
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
            j = json.loads(urllib.request.urlopen(req, timeout=30).read().decode())
            dd = j.get("data") or {}
            out["OpenRouter"] = {"balance": round(float(dd.get("total_credits", 0)) - float(dd.get("total_usage", 0)), 2)}
        except Exception as e:
            out["OpenRouter"] = {"error": f"Could not read the balance ({type(e).__name__})."}
    if dfs_public()["ready"]:
        body, err = _dfs_request("/v3/appendix/user_data", None, timeout=30)
        if err:
            out["DataForSEO"] = {"error": err}
        else:
            res = ((body.get("tasks") or [{}])[0].get("result") or [{}])[0] or {}
            out["DataForSEO"] = {"balance": round(float((res.get("money") or {}).get("balance") or 0), 2)}
    return out, 200


# ---------------------------------------------------------------- AI accuracy check
ACC_JOBS = {}
_ACC_LOCK = threading.Lock()


def _acc_file(pid):
    return os.path.join(DATA_DIR, "accuracy", pid + ".json")


def load_accuracy(pid):
    if not PID_RE.match(pid or ""):
        return {"facts": "", "questions": [], "runs": []}
    try:
        with open(_acc_file(pid), encoding="utf-8") as f:
            d = json.load(f)
        d.setdefault("facts", "")
        d.setdefault("questions", [])
        d.setdefault("runs", [])
        return d
    except Exception:
        return {"facts": "", "questions": [], "runs": []}


def _save_accuracy(pid, d):
    os.makedirs(os.path.dirname(_acc_file(pid)), exist_ok=True)
    tmp = _acc_file(pid) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.replace(tmp, _acc_file(pid))


def _acc_name(proj):
    return (proj.get("brand_book") or {}).get("brand_name") or (proj.get("brands") or [proj["name"]])[0]


def _acc_default_questions(proj):
    n = _acc_name(proj)
    return [f"What is {n} and what does it do?", f"Where is {n} located, and which areas does it serve?",
            f"Who owns or founded {n}, and when was it founded?", f"How much does {n} charge?",
            f"What do customers say about {n}? Is it reputable?", f"How can I contact {n}?"]


def _acc_suggested_facts(proj):
    b = proj.get("brand_book") or {}
    lines = [f"Business name: {_acc_name(proj)}", f"Website: {proj['site']}"]
    for k, label in (("industry", "Industry"), ("short_description", "What it is"), ("key_features", "Services")):
        if b.get(k):
            lines.append(f"{label}: {b[k]}")
    loc = ", ".join(x for x in (b.get("city"), b.get("country")) if x) or proj.get("location")
    if loc:
        lines.append(f"Location: {loc}")
    return "\n".join(lines)


def _acc_engines(proj):
    dfs_ok = dfs_public()["ready"]
    return [x for x in (proj.get("engines") or []) if dfs_ok or x not in DFS_ENGINES] or (load_settings().get("models") or [])[:3]


def accuracy_state(pid):
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    d = load_accuracy(pid)
    job = ACC_JOBS.get(pid) or {}
    return {"facts": d["facts"], "suggested": _acc_suggested_facts(proj), "questions": d["questions"] or _acc_default_questions(proj),
            "engines": _acc_engines(proj), "runs": d["runs"][:10], "running": bool(job.get("running")), "done": job.get("done", 0),
            "total": job.get("total", 0), "error": job.get("error", "")}, 200


def accuracy_save(p):
    pid = str(p.get("project_id", ""))
    if not any(x.get("id") == pid for x in load_projects()):
        return {"error": "Choose a client first."}, 400
    with _ACC_LOCK:
        d = load_accuracy(pid)
        if "facts" in p:
            d["facts"] = str(p.get("facts") or "")[:6000]
        if isinstance(p.get("questions"), list):
            d["questions"] = [q for q in (_clean_str(x, 300) for x in p["questions"]) if q][:10]
        _save_accuracy(pid, d)
    return {"ok": True}, 200


def accuracy_draft_facts(p):
    key = openrouter_key(None)
    if not key:
        return {"error": "No OpenRouter API key. Save one in Settings first."}, 400
    proj = next((x for x in load_projects() if x.get("id") == str(p.get("project_id", ""))), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    _t, _d, text = _page_excerpt(proj["site"], 6000)
    parts = urllib.parse.urlsplit(proj["site"])
    about = ""
    for path in ("/about/", "/about-us/", "/contact/", "/contact-us/"):
        _t2, _d2, x = _page_excerpt(f"{parts.scheme}://{parts.netloc}{path}", 3000)
        if len(x) > 200:
            about += f"\n[{path}]\n{x}"
        if len(about) > 5000:
            break
    if not text and not about:
        return {"error": "The website could not be read. Write the facts by hand."}, 400
    system = "You extract verified facts about a business from its own website. Reply with plain text only."
    user = (f"Business details:\n{_acc_suggested_facts(proj)}\n\nWebsite text:\n<<<\n{text}\n{about}\n>>>\n\nWrite a fact sheet with one fact per line as "
            "'Label: value'. Use these labels where the text states them: Business name, Founded, Founders or owners, Headquarters, "
            "Locations or service areas, Phone, Email, Opening hours, Main services, Prices, Certifications or awards, Notable clients or partners. "
            "Only include facts stated in the text; leave out anything not stated. No other text.")
    txt, err = or_chat(key, helper_model(), system, user, temperature=0.1, timeout=120)
    if err:
        return {"error": err}, 502
    lines = [l.strip(" -*•\t") for l in (txt or "").splitlines() if ":" in l and len(l.strip()) > 3]
    return {"facts": "\n".join(lines[:30])}, 200


ACC_FIX = [(r"locat|address|area|city|office|headquart", "Update the Google Business Profile, the contact page and LocalBusiness structured data, and keep the address identical on directories."),
           (r"phone|email|contact|hour|open", "Correct it on the Google Business Profile, the website's contact page and the main directories."),
           (r"price|cost|fee|charge|rate", "Publish clear prices on a page AI can read, for example a pricing or FAQ page."),
           (r"found|owner|ceo|history|year|establish", "State it on the About page and in Organization structured data, and update LinkedIn and Crunchbase."),
           (r"service|product|offer|special", "Describe each service on its own page and in the site's structured data.")]


def _acc_fix(text):
    t = (text or "").lower()
    return next((fix for rx, fix in ACC_FIX if re.search(rx, t)), "Publish the correct fact clearly on the website (About or FAQ page) and in structured data.")


def _acc_eval(key, helper, facts, name, question, answer):
    system = "You fact-check what AI assistants say about a business against its verified fact sheet. Reply with JSON only."
    user = (f"Verified fact sheet for {name}:\n{facts}\n\nQuestion asked: {question}\nAI answer:\n<<<\n{answer[:6000]}\n>>>\n\n"
            "List each factual claim the answer makes about this business (skip general advice and claims about other firms). For each claim: "
            "'correct' if the fact sheet confirms it, 'wrong' if it contradicts the fact sheet, 'unverified' if the fact sheet does not cover it. "
            "For wrong claims give the correct fact from the fact sheet. Also say whether the answer recognised the business at all. "
            'Return only JSON: {"recognised": true, "claims": [{"claim": "...", "verdict": "correct|wrong|unverified", "correct": "...", "topic": "2-3 words"}]}')
    txt, err = or_chat(key, helper, system, user, temperature=0.0, timeout=120)
    j = extract_json(txt) if not err else None
    if not isinstance(j, dict):
        return None
    claims = []
    for c in j.get("claims") or []:
        if isinstance(c, dict) and c.get("claim"):
            v = str(c.get("verdict") or "").lower()
            claims.append({"claim": _clean_str(c["claim"], 300), "verdict": v if v in ("correct", "wrong", "unverified") else "unverified",
                           "correct": _clean_str(c.get("correct"), 300), "topic": _clean_str(c.get("topic"), 40)})
    return {"recognised": j.get("recognised") is not False, "claims": claims[:20]}


def _acc_run(proj, facts, questions, engines):
    pid, host = proj["id"], _bare_host(proj["site"])
    _COST_CTX.set({"feature": "Accuracy checks", "site": host, "pid": pid})
    job = ACC_JOBS[pid]
    try:
        key, helper = openrouter_key(None), helper_model()
        loc = [x.strip() for x in (proj.get("location") or "").split(",")]
        location = {"city": loc[0], "region": loc[1] if len(loc) > 1 else "", "country": loc[2] if len(loc) > 2 else ""} if loc[0] else None
        name = _acc_name(proj)

        def one(task):
            q, e = task
            if e in DFS_ENGINES:
                r = ask_dfs(e, q, proj.get("country") or None, proj.get("language") or None)
            else:
                r = ask_search(key, e, q, "auto", location)
            out = {"question": q, "engine": e, "answer": (r.get("answer") or "")[:5000], "error": r.get("error") or ("" if not r.get("no_answer") else "No answer")}
            if not out["error"] and out["answer"].strip():
                ev = _acc_eval(key, helper, facts, name, q, out["answer"])
                if ev is None:
                    out["error"] = "The answer could not be checked."
                else:
                    out.update(ev)
            job["done"] += 1
            return out

        tasks = [(q, e) for q in questions for e in engines]
        job["total"] = len(tasks)
        with ThreadPoolExecutor(max_workers=CITE_PARALLEL) as ex:
            results = list(ex.map(one, tasks))
        per = {}
        wrong = {}
        for r in results:
            e = per.setdefault(r["engine"], {"correct": 0, "wrong": 0, "unverified": 0, "answers": 0, "unrecognised": 0, "errors": 0})
            if r.get("error"):
                e["errors"] += 1
                continue
            e["answers"] += 1
            if not r.get("recognised", True):
                e["unrecognised"] += 1
            for c in r.get("claims") or []:
                e[c["verdict"]] += 1
                if c["verdict"] == "wrong":
                    k = (c.get("topic") or c["claim"][:60]).lower()
                    w = wrong.setdefault(k, {"topic": c.get("topic") or "", "claim": c["claim"], "correct": c.get("correct"), "engines": set(), "count": 0})
                    w["engines"].add(r["engine"])
                    w["count"] += 1
        for e in per.values():
            judged = e["correct"] + e["wrong"]
            e["accuracy"] = round(100 * e["correct"] / judged) if judged else None
        tc = sum(e["correct"] for e in per.values())
        tw = sum(e["wrong"] for e in per.values())
        wl = sorted(({**w, "engines": sorted(w["engines"]), "fix": _acc_fix(w["topic"] + " " + w["claim"])} for w in wrong.values()), key=lambda x: -x["count"])
        run = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "engines": engines, "questions": questions, "results": results,
               "summary": {"accuracy": round(100 * tc / (tc + tw)) if tc + tw else None, "correct": tc, "wrong": tw,
                           "unverified": sum(e["unverified"] for e in per.values()), "unrecognised": sum(e["unrecognised"] for e in per.values()),
                           "answers": sum(e["answers"] for e in per.values()), "by_engine": per, "wrong_list": wl[:20]}}
        with _ACC_LOCK:
            d = load_accuracy(pid)
            d["runs"] = [run] + d["runs"][:9]
            _save_accuracy(pid, d)
        findings = [_task(f"accuracy:{(w['topic'] or w['claim'][:60]).lower()}", "accuracy",
                          f"Correct what AI says about {w['topic'] or 'the business'}",
                          f"{', '.join(DFS_ENGINES.get(e, e) for e in w['engines'])} said: “{w['claim']}”." + (f" Correct: {w['correct']}." if w.get("correct") else ""),
                          w["fix"], "content", "high") for w in wl[:8]]
        if results and any(not r.get("error") for r in results):
            _merge_tasks(pid, findings, {"accuracy"}, None)
    except Exception as e:
        job["error"] = f"Accuracy check failed: {type(e).__name__}: {e}"[:300]
    finally:
        job["running"] = False


def start_accuracy(p):
    pid = str(p.get("project_id", ""))
    proj = next((x for x in load_projects() if x.get("id") == pid), None)
    if not proj:
        return {"error": "Choose a client first."}, 400
    if not openrouter_key(None):
        return {"error": "The accuracy check needs an OpenRouter key (it checks each answer with your helper model)."}, 400
    d = load_accuracy(pid)
    facts = str(p.get("facts") if "facts" in p else d["facts"]).strip()[:6000]
    if len(facts) < 20:
        return {"error": "Add the fact sheet first: the facts answers are checked against."}, 400
    questions = [q for q in (_clean_str(x, 300) for x in (p.get("questions") or d["questions"] or _acc_default_questions(proj))) if q][:10]
    engines = _acc_engines(proj)
    if not engines:
        return {"error": "Choose AI engines for this client (in its setup) or add models in Settings."}, 400
    if (ACC_JOBS.get(pid) or {}).get("running"):
        return {"ok": True, "running": True}, 200
    with _ACC_LOCK:
        d["facts"], d["questions"] = facts, questions
        _save_accuracy(pid, d)
    ACC_JOBS[pid] = {"running": True, "done": 0, "total": len(questions) * len(engines), "error": ""}
    threading.Thread(target=_acc_run, args=(proj, facts, questions, engines), daemon=True).start()
    return {"ok": True, "running": True}, 200


# ---------------------------------------------------------------- prospect audits
PROS_JOBS = {}
_PROS_LOCK = threading.Lock()
PROS_ID_RE = re.compile(r"^[a-f0-9]{10}$")
COUNTRY_CODES = {"United States": "US", "United Kingdom": "GB", "Canada": "CA", "Australia": "AU", "Ireland": "IE", "New Zealand": "NZ",
                 "India": "IN", "Bangladesh": "BD", "Singapore": "SG", "United Arab Emirates": "AE", "Germany": "DE", "France": "FR",
                 "Spain": "ES", "Italy": "IT", "Netherlands": "NL", "Sweden": "SE", "South Africa": "ZA", "Brazil": "BR", "Mexico": "MX", "Japan": "JP"}


def _pros_dir():
    return os.path.join(DATA_DIR, "prospects")


def _load_prospect(xid):
    if not PROS_ID_RE.match(xid or ""):
        return None
    try:
        with open(os.path.join(_pros_dir(), xid + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _save_prospect(x):
    os.makedirs(_pros_dir(), exist_ok=True)
    tmp = os.path.join(_pros_dir(), x["id"] + ".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(x, f)
    os.replace(tmp, os.path.join(_pros_dir(), x["id"] + ".json"))


def _prospect_list():
    out = []
    for p in _json_files_newest_first(_pros_dir()):
        try:
            with open(p, encoding="utf-8") as f:
                out.append(json.load(f))
        except Exception:
            continue
    return out


def _prospect_engines():
    if dfs_public()["ready"]:
        return ["chatgpt/app", "gemini/app", AIO_ID]
    return (load_settings().get("models") or [])[:3]


def prospects_state():
    rows = []
    for x in _prospect_list():
        job = PROS_JOBS.get(x["id"]) or {}
        rows.append({k: x.get(k) for k in ("id", "name", "site", "created_at", "status", "error", "count", "engines", "report_id", "client_id", "summary")}
                    | {"step": job.get("step") or x.get("step", ""), "running": bool(job.get("running"))})
    return {"prospects": rows, "engines": _prospect_engines(), "dfs": dfs_public()["ready"]}, 200


def start_prospect(p):
    if not openrouter_key(None):
        return {"error": "Prospect audits need an OpenRouter key in Settings."}, 400
    try:
        site = _normalize_url(str(p.get("url", "")))
    except BlockedURL as e:
        return {"error": str(e)}, 400
    if "." not in _bare_host(site):
        return {"error": "Enter the prospect's website, like example.com."}, 400
    engines = _prospect_engines()
    if not engines:
        return {"error": "Add AI models in Settings, or a DataForSEO login for the real ChatGPT and Gemini apps."}, 400
    try:
        count = int(p.get("count", 20))
    except (TypeError, ValueError):
        count = 20
    count = count if count in (10, 20, 30) else 20
    x = {"id": secrets.token_hex(5), "site": site, "name": _bare_host(site), "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
         "status": "running", "step": "Starting", "count": count, "engines": engines, "error": ""}
    _save_prospect(x)
    PROS_JOBS[x["id"]] = {"running": True, "step": "Starting"}
    threading.Thread(target=_prospect_run, args=(x,), daemon=True).start()
    return {"ok": True, "id": x["id"]}, 200


def _pros_step(x, step):
    PROS_JOBS[x["id"]]["step"] = step
    x["step"] = step


def _prospect_run(x):
    host = _bare_host(x["site"])
    _COST_CTX.set({"feature": "Prospect audits", "site": host, "pid": ""})
    job = PROS_JOBS[x["id"]]
    try:
        _pros_step(x, "Reading the website")
        b, code = onboard_brand({"url": x["site"]})
        if code != 200:
            raise RuntimeError(b.get("error") or "The website could not be analysed.")
        brand = b["brand"]
        x.update(brand=brand, read=b.get("read"), name=brand.get("brand_name") or host)
        _pros_step(x, "Writing buyer questions")
        pr, code = onboard_prompts({"brand": brand, "site": x["site"], "count": x["count"], "language": brand.get("language")})
        if code != 200:
            raise RuntimeError(pr.get("error") or "Questions could not be written.")
        x["prompts"] = pr["prompts"]
        _pros_step(x, "Finding competitors")
        cp, code = onboard_competitors({"brand": brand, "site": x["site"], "count": 5})
        x["competitors"] = cp.get("competitors") or [] if code == 200 else []
        _pros_step(x, "Checking the website")
        with ThreadPoolExecutor(max_workers=4) as ex:
            fa, fr, fl, fp = ex.submit(check_access, x["site"]), ex.submit(_readiness, x["site"]), ex.submit(check_llms, x["site"]), ex.submit(pagespeed, x["site"])
            access, acode = fa.result()
            rd_, rcode, _t = fr.result()
            llms_res, lcode = fl.result()
            psi = fp.result()
        checks = {}
        if acode == 200:
            agents = access["agents"]
            blocked = [a["token"] for a in agents if a["verdict"] in ("blocked_robots", "blocked_server")]
            checks["access"] = {"ok": len(agents) - len(blocked), "total": len(agents), "blocked": blocked[:10],
                                "unverified": sum(1 for a in agents if a["verdict"] == "unverified"),
                                "robots": [a["token"] for a in agents if a["verdict"] == "blocked_robots"][:10]}
        if rcode == 200:
            checks["readiness"] = {"score": rd_["score"], "fails": [c["label"] for c in rd_.get("checks") or [] if c["status"] == "fail"][:6]}
        if lcode == 200:
            checks["llms"] = any(f.get("exists") for f in (llms_res or {}).get("files") or [])
        if psi and psi.get("score") is not None:
            checks["speed"] = psi["score"]
        x["checks"] = checks
        _save_prospect(x)
        waited = 0
        while any(j.get("status") == "running" for j in CITES.values()):
            _pros_step(x, "Waiting for another AI answer test to finish")
            time.sleep(10)
            waited += 10
            if waited > 1800:
                raise RuntimeError("Another AI answer test kept running for 30 minutes. Try again later.")
        city = [s.strip() for s in (brand.get("city") or "").split(",") if s.strip()]
        loc = {"city": city[0], "region": city[1] if len(city) > 1 else "", "country": COUNTRY_CODES.get(brand.get("country"), "")} if city else None
        r, code = start_cite({"domain": host, "brands": [x["name"]] + list(brand.get("other_names") or []),
                              "competitors": [f"{c['name']} ({c['domain']})" if c.get("domain") else c["name"] for c in x["competitors"]],
                              "prompts": [q["text"] for q in x["prompts"]], "models": x["engines"], "engine": "auto", "location": loc,
                              "positions": True, "sentiment": False, "language": brand.get("language") or "", "aio_location": brand.get("country") or "",
                              "cost_feature": "Prospect audits"})
        if code != 200:
            raise RuntimeError(r.get("error") or "The AI answer test could not start.")
        x["cite_id"] = r["id"]
        cj = CITES[r["id"]]
        while cj.get("status") == "running":
            _pros_step(x, f"Asking AI assistants: {len(cj.get('results') or [])} of {cj.get('total') or '?'} answers")
            time.sleep(3)
        if cj.get("status") != "finished" and not cj.get("results"):
            raise RuntimeError("The AI answer test did not finish.")
        _pros_step(x, "Writing the snapshot")
        x["summary"] = _prospect_summary(x, cj)
        rid = _render_prospect(x)
        x.update(report_id=rid, status="done", step="Done")
    except Exception as e:
        x.update(status="failed", error=str(e)[:300], step="Failed")
    finally:
        job["running"] = False
        _save_prospect(x)


def _prospect_summary(x, cj):
    s = cj.get("summary") or cite_summary(cj)
    rc = _rival_counts(cj)
    rivals = sorted(({"name": v["name"], "q": v["q"]} for v in rc["rivals"].values()), key=lambda v: -v["q"])[:6]
    proj = {"prompts": x.get("prompts") or []}
    gaps = _gap_questions(proj, cj)
    _n, _sov, _top, opps = _cite_insights(cj)
    comp_domains = [c.get("domain") for c in x.get("competitors") or [] if c.get("domain")]
    opps = [(h, c) for h, c in opps if not any(_domain_match(h, d) for d in comp_domains)]
    ch = x.get("checks") or {}
    fixes = []
    if gaps:
        fixes.append(("Publish pages that answer the questions buyers ask AI",
                      f"AI recommends other firms on {len(gaps)} of {rc['questions']} questions, for example “{gaps[0]['question']}”."))
    acc = ch.get("access") or {}
    if acc.get("blocked"):
        fixes.append(("Let AI crawlers read the website",
                      f"{len(acc['blocked'])} of {acc['total']} AI crawlers are blocked{' by robots.txt' if acc.get('robots') else ' or get an error'}, so AI tools can't use the site."))
    rdy = ch.get("readiness") or {}
    if rdy.get("fails"):
        fixes.append(("Make key pages easy for AI to quote", f"The homepage scores {rdy['score']}/100 for AI readiness: {', '.join(rdy['fails'][:3]).lower()}."))
    if opps:
        fixes.append(("Get listed on the sites AI trusts", f"AI cites {', '.join(h for h, _c in opps[:3])} in this market, but not with this business."))
    if ch.get("speed") is not None and ch["speed"] < 50:
        fixes.append(("Speed up the mobile site", f"Google PageSpeed scores the homepage {ch['speed']}/100 on mobile."))
    if ch.get("llms") is False:
        fixes.append(("Add an llms.txt guide for AI tools", "There is none yet; it points AI tools to the most important pages."))
    if len(fixes) < 5 and rivals:
        fixes.append(("Track visibility against competitors every week", f"{rivals[0]['name']} is named on {rivals[0]['q']} of {rc['questions']} questions today."))
    return {"questions": rc["questions"], "named_q": rc["you"], "top3_q": s.get("top3_q"), "score": s.get("score"),
            "rivals": rivals, "gaps": gaps[:5], "fixes": fixes[:5], "answers": s.get("answers")}


PROS_CSS = """
*{box-sizing:border-box}body{margin:0;font:14px/1.5 'Instrument Sans',system-ui,-apple-system,'Segoe UI',sans-serif;color:#18181b;background:#f4f4f5}
.bar{display:flex;justify-content:flex-end;padding:10px 16px;background:#18181b}.bar a{color:#fff;background:#c2410c;border-radius:8px;padding:7px 14px;text-decoration:none;font-weight:600}
.page{max-width:820px;margin:18px auto;background:#fff;border-radius:14px;padding:30px 36px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
.top{display:flex;justify-content:space-between;align-items:center;border-bottom:2px solid #18181b;padding-bottom:12px}.top img{height:26px}.top span{font-size:12px;color:#71717a}
h1{font:800 28px/1.15 Archivo,'Instrument Sans',sans-serif;font-stretch:110%;margin:18px 0 4px}.sub{color:#71717a;margin:0 0 16px;font-size:13px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:6px 0 18px}.stat{border:1px solid #e4e4e7;border-radius:12px;padding:12px 14px}
.stat b{display:block;font:800 30px/1.1 Archivo,sans-serif}.stat span{font-size:12.5px;color:#52525b}.stat.bad b{color:#b91c1c}.stat.warn b{color:#b45309}.stat.ok b{color:#15803d}
h2{font-size:15px;margin:16px 0 8px}.rows .r{display:grid;grid-template-columns:190px 1fr 40px;gap:10px;align-items:center;margin:4px 0;font-size:13px}
.rows .t{height:12px;background:#f4f4f5;border-radius:6px;overflow:hidden}.rows .f{height:100%;background:#a1a1aa;border-radius:6px}.rows .you .f{background:#c2410c}.rows .you{font-weight:700}
.cols{display:grid;grid-template-columns:1.2fr 1fr;gap:20px}ul{margin:0;padding-left:18px}li{margin:4px 0;font-size:13px}.muted{color:#71717a;font-size:12px}
.chk{display:flex;justify-content:space-between;border-bottom:1px solid #f4f4f5;padding:5px 0;font-size:13px}.ok{color:#15803d;font-weight:700}.no{color:#b91c1c;font-weight:700}
ol.fix{margin:0;padding-left:20px}ol.fix li{margin:6px 0}ol.fix b{display:block;font-size:13.5px}ol.fix span{color:#52525b;font-size:12.5px}
.cta{margin-top:18px;background:#18181b;color:#fff;border-radius:12px;padding:16px 18px}.cta b{font-size:16px;display:block}.cta span{color:#d4d4d8;font-size:13px}
.foot{margin-top:12px;font-size:11px;color:#a1a1aa}
@media print{body{background:#fff}.bar{display:none}.page{margin:0;box-shadow:none;border-radius:0;padding:0;max-width:none}@page{size:A4;margin:12mm}}
@media (max-width:640px){.stats,.cols{grid-template-columns:1fr}.rows .r{grid-template-columns:120px 1fr 30px}.page{padding:20px}}
"""


def _render_prospect(x):
    s = x["summary"]
    st = load_settings()
    agency = (st.get("agency_name") or "").strip() or "Your agency"
    contact = (st.get("agency_contact") or "").strip()
    q, named = s["questions"] or 0, s["named_q"] or 0
    pct = round(100 * named / q) if q else 0
    eng = ", ".join(_eng_label(e) for e in x["engines"])
    top = s["rivals"][0] if s["rivals"] else None
    rows = [{"name": x["name"], "q": named, "you": True}] + [dict(r, you=False) for r in s["rivals"][:5]]
    rows.sort(key=lambda r: -r["q"])
    mx = max([r["q"] for r in rows] + [1])
    bars = "".join(f'<div class="r{" you" if r["you"] else ""}"><span>{_he(r["name"])}{" (you)" if r["you"] else ""}</span>'
                   f'<div class="t"><div class="f" style="width:{round(100 * r["q"] / mx)}%"></div></div><span>{r["q"]}</span></div>' for r in rows)
    gaps = "".join(f'<li>{_he(g["question"])}' + (f' <span class="muted">AI names {_he(", ".join(g["named"][:2]))}</span>' if g.get("named") else "") + "</li>"
                   for g in s["gaps"]) or "<li>None in this sample.</li>"
    ch = x.get("checks") or {}
    def chk(label, good, text):
        return f'<div class="chk"><span>{label}</span><span class="{"ok" if good else "no"}">{_he(text)}</span></div>'
    acc = ch.get("access")
    checks = ((chk("AI crawlers allowed", not acc["blocked"], f'{acc["ok"]} of {acc["total"]}' + (" by robots.txt (not confirmed)" if acc.get("unverified") else "")) if acc else chk("AI crawlers allowed", False, "Not reachable"))
              + (chk("Homepage AI readiness", ch["readiness"]["score"] >= 75, f'{ch["readiness"]["score"]}/100') if ch.get("readiness") else "")
              + (chk("llms.txt guide for AI", ch["llms"], "Yes" if ch["llms"] else "Missing") if "llms" in ch else "")
              + (chk("Mobile page speed", ch["speed"] >= 50, f'{ch["speed"]}/100') if ch.get("speed") is not None else ""))
    fixes = "".join(f"<li><b>{_he(t)}</b><span>{_he(w)}</span></li>" for t, w in s["fixes"])
    logo = logo_data_uri("light")
    date = time.strftime("%d %B %Y")
    rid = re.sub(r"[^A-Za-z0-9_-]", "", secrets.token_urlsafe(24))[:32]
    html_doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>AI visibility snapshot: {_he(x['name'])}</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@100..125,700..800&family=Instrument+Sans:wght@400..700&display=swap">
<style>{PROS_CSS}</style></head><body><div class="bar"><a href="/r/{rid}.pdf">Download PDF</a></div><main class="page">
<div class="top">{f'<img src="{logo}" alt="{_he(agency)}">' if logo else f'<strong>{_he(agency)}</strong>'}<span>AI visibility snapshot · {date}</span></div>
<h1>How AI assistants see {_he(x['name'])}</h1>
<p class="sub">{_he(_bare_host(x['site']))} · {q} questions real buyers ask, put to {_he(eng)}</p>
<div class="stats"><div class="stat {'ok' if pct >= 50 else 'warn' if pct >= 20 else 'bad'}"><b>{named} of {q}</b><span>questions where AI names {_he(x['name'])}</span></div>
<div class="stat {'ok' if (s.get('top3_q') or 0) >= q / 3 else 'warn' if s.get('top3_q') else 'bad'}"><b>{s.get('top3_q') or 0}</b><span>questions where it is in AI's top 3</span></div>
<div class="stat {'bad' if top and top['q'] > named else 'ok'}"><b>{top['q'] if top else 0}</b><span>questions where {_he(top['name']) if top else 'the top competitor'} is named</span></div></div>
<h2>Who AI recommends</h2><div class="rows">{bars}</div>
<div class="cols"><div><h2>Questions you are missing</h2><ul>{gaps}</ul></div><div><h2>Is the website ready for AI?</h2>{checks}</div></div>
<h2>5 fixes we would make in month one</h2><ol class="fix">{fixes}</ol>
<div class="cta"><b>Want the full picture?</b><span>{_he(agency)} tracks AI visibility every week across ChatGPT, Gemini, Google and Claude, fixes what holds you back and reports the progress.{(' ' + _he(contact)) if contact else ''}</span></div>
<p class="foot">AI answers vary between runs; this snapshot reflects the answers given on {date}. Prepared by {_he(agency)}.</p>
</main></body></html>"""
    d = _reports_dir()
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, rid + ".html"), "w", encoding="utf-8") as f:
        f.write(html_doc)
    with open(os.path.join(d, rid + ".json"), "w", encoding="utf-8") as f:
        json.dump({"id": rid, "project_id": "prospect-" + x["id"], "name": x["name"], "site": x["site"], "kind": "prospect",
                   "created_at": time.strftime("%Y-%m-%d %H:%M:%S"), "title": "AI visibility snapshot"}, f)
    return rid


def prospect_convert(p):
    x = _load_prospect(str(p.get("id", "")))
    if not x or x.get("status") != "done":
        return {"error": "Only finished audits can become clients."}, 400
    if x.get("client_id") and any(pr.get("id") == x["client_id"] for pr in load_projects()):
        return {"ok": True, "id": x["client_id"]}, 200
    b = x.get("brand") or {}
    code = COUNTRY_CODES.get(b.get("country"), b.get("country") or "")
    city = [s.strip() for s in (b.get("city") or "").split(",") if s.strip()]
    loc = ", ".join([city[0], city[1] if len(city) > 1 else "", code]) if city else ""
    body, c = save_project({"id": "", "name": (x.get("name") or "")[:80], "site": x["site"], "brands": [x["name"]] + list(b.get("other_names") or []),
                            "location": loc, "questions": [], "competitors": [], "prompts": x.get("prompts") or [],
                            "competitor_meta": x.get("competitors") or [], "engines": x.get("engines") or [], "language": b.get("language") or "en",
                            "country": b.get("country") or "", "brand_book": b})
    if c != 200:
        return body, c
    x["client_id"] = body.get("id")
    _save_prospect(x)
    return {"ok": True, "id": x["client_id"]}, 200


def prospect_delete(p):
    x = _load_prospect(str(p.get("id", "")))
    if not x:
        return {"error": "Not found."}, 404
    if (PROS_JOBS.get(x["id"]) or {}).get("running"):
        return {"error": "Wait for the audit to finish."}, 400
    if x.get("report_id"):
        delete_report(x["report_id"])
    try:
        os.remove(os.path.join(_pros_dir(), x["id"] + ".json"))
    except OSError:
        pass
    return {"ok": True}, 200


# ---------------------------------------------------------------- AI citations
CITES = {}
_CITE_LOCK = threading.Lock()
SEARCH_ENGINES = ("auto", "native", "exa", "parallel", "perplexity", "firecrawl")
URL_IN_TEXT_RE = re.compile(r"https?://[^\s)\]>\"'<]+")
CITE_ID_RE = re.compile(r"^[a-f0-9]{12}$")


def _host(u):
    h = (urllib.parse.urlsplit(u).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def _clean_domain(d):
    d = (d or "").strip().lower()
    if not d:
        return ""
    if "://" not in d:
        d = "http://" + d
    return _host(d)


def _domain_match(host, domain):
    return bool(host) and bool(domain) and (host == domain or host.endswith("." + domain))


def _parse_entity(entry):
    entry = entry.strip()
    m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", entry)
    if m:
        return {"label": entry, "names": [m.group(1).strip()] if m.group(1).strip() else [], "domain": _clean_domain(m.group(2))}
    if "." in entry and " " not in entry:
        return {"label": entry, "names": [], "domain": _clean_domain(entry)}
    return {"label": entry, "names": [entry], "domain": ""}


def _entity_in(entity, text_low, hosts):
    rank = None
    if entity["domain"]:
        rank = next((i + 1 for i, h in enumerate(hosts) if _domain_match(h, entity["domain"])), None)
    mentioned = any(n and re.search(r"(?<!\w)" + re.escape(n.lower()) + r"(?!\w)", text_low) for n in entity["names"])
    if entity["domain"] and entity["domain"] in text_low:
        mentioned = True
    return {"mentioned": bool(mentioned), "cited": rank is not None, "rank": rank}


def _usage_count(usage, word):
    n = 0
    for k in ("server_tool_use", "server_tool_use_details"):
        v = (usage or {}).get(k)
        if isinstance(v, dict):
            n += sum(int(x) for kk, x in v.items() if word in kk and isinstance(x, (int, float)))
    return n


def ask_search(key, model, prompt, engine, location):
    return with_retries(_ask_search_once, key, model, prompt, engine, location)


def _ask_search_once(key, model, prompt, engine, location):
    params = {"engine": engine, "max_uses": 3, "max_results": 8}
    if location:
        params["user_location"] = dict({"type": "approximate"}, **location)
    payload = {"model": model, "temperature": 0.3,
               "messages": [{"role": "system", "content": "You are a helpful assistant. Search the web to answer with current information, and cite your sources."},
                            {"role": "user", "content": prompt}],
               "tools": [{"type": "openrouter:web_search", "parameters": params}], "usage": {"include": True}}
    req = urllib.request.Request(OPENROUTER_URL, data=json.dumps(payload).encode(), headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost", "X-Title": "Clay Visibility Studio"})
    t0 = time.time()
    try:
        try:
            resp = urllib.request.urlopen(req, timeout=240)
        except urllib.error.URLError as e:
            if not isinstance(e, urllib.error.HTTPError) and "CERTIFICATE" in str(e.reason).upper():
                resp = urllib.request.urlopen(req, timeout=240, context=_UNVERIFIED_SSL)
            else:
                raise
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", errors="replace")
        try:
            msg = json.loads(msg).get("error", {}).get("message", msg)
        except Exception:
            pass
        if e.code == 403:
            msg += " Check that Web Search, and this engine, are allowed on OpenRouter's Tools page."
        elif e.code in (400, 404):
            msg += " This model may not support tool calling or this search engine; try another."
        return {"error": f"HTTP {e.code}: {msg}"[:600], "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"[:600], "ms": int((time.time() - t0) * 1000)}
    if "error" in data:
        err = data["error"]
        return {"error": (err.get("message", str(err)) if isinstance(err, dict) else str(err))[:600],
                "ms": int((time.time() - t0) * 1000)}
    log_cost("OpenRouter", (data.get("usage") or {}).get("cost"), model)
    try:
        msg = data["choices"][0]["message"]
    except Exception:
        return {"error": "Unexpected response from OpenRouter.", "ms": int((time.time() - t0) * 1000)}
    content = msg.get("content") or ""
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    cites, seen = [], set()
    for a in msg.get("annotations") or []:
        if not isinstance(a, dict):
            continue
        c = a.get("url_citation") if isinstance(a.get("url_citation"), dict) else a
        u = c.get("url")
        if isinstance(u, str) and u.startswith(("http://", "https://")) and u not in seen:
            seen.add(u)
            cites.append({"url": u, "title": str(c.get("title") or "")[:200]})
    text_links = [u.rstrip(".,;:") for u in URL_IN_TEXT_RE.findall(content)]
    usage = data.get("usage") or {}
    return {"answer": content[:8000], "citations": cites[:40], "text_links": list(dict.fromkeys(text_links))[:40],
            "searches": _usage_count(usage, "search"), "tokens": usage.get("total_tokens"),
            "ms": int((time.time() - t0) * 1000)}


def _cite_public(job):
    return {k: v for k, v in job.items() if k not in ("stop", "key")}


def _cite_dir():
    return os.path.join(DATA_DIR, "cites")


def save_cite(job):
    if not storage_writable():
        return False
    d = _cite_dir()
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, job["id"] + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_cite_public(job), f)
    os.replace(tmp, os.path.join(d, job["id"] + ".json"))
    files = sorted((os.path.join(d, x) for x in os.listdir(d) if x.endswith(".json")), key=os.path.getmtime, reverse=True)
    for old in files[50:]:
        try:
            os.remove(old)
        except Exception:
            pass
    return True


def load_cite(cite_id):
    job = CITES.get(cite_id)
    if job:
        return _cite_public(job)
    if not CITE_ID_RE.match(cite_id or ""):
        return None
    try:
        with open(os.path.join(_cite_dir(), cite_id + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def list_cites():
    keys = ("id", "domain", "status", "total", "done", "started_at")
    out = [{k: j.get(k) for k in keys} for j in list(CITES.values()) if j["status"] == "running"]
    try:
        d = _cite_dir()
        files = sorted((os.path.join(d, x) for x in os.listdir(d) if x.endswith(".json")), key=os.path.getmtime, reverse=True)[:30]
    except Exception:
        files = []
    for p in files:
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
            out.append(dict({k: j.get(k) for k in keys}, summary=j.get("summary") or cite_summary(j), rivals=_rival_counts(j)))
        except Exception:
            pass
    return {"runs": out}


def _run_cite(job):
    _COST_CTX.set({"feature": job.get("cost_feature") or "AI answer tests", "site": job["domain"]})
    brand = {"label": job["domain"], "names": job["brands"], "domain": job["domain"]}
    comps = [_parse_entity(c) for c in job["competitors"]]

    def one(task):
        prompt, model = task
        if model in DFS_ENGINES:
            r = ask_dfs(model, prompt, job.get("aio_location"), job.get("language"))
        else:
            r = ask_search(job["key"], model, prompt, job["engine"], job["location"])
        r.update({"prompt": prompt, "model": model})
        if not r.get("error") and not r.get("no_answer"):
            hosts = []
            for u in [c["url"] for c in r["citations"]] + r["text_links"]:
                h = _host(u)
                if h and h not in hosts:
                    hosts.append(h)
            low = r["answer"].lower()
            r["hosts"] = hosts[:40]
            r["brand"] = _entity_in(brand, low, hosts)
            r["competitors"] = [dict(_entity_in(c, low, hosts), label=c["label"], domain=c["domain"]) for c in comps]
            if job.get("positions") and job["key"] and r["answer"].strip():
                names = extract_entities(job["key"], job["helper"], prompt, r["answer"])
                if names is not None:
                    r["entities"] = names
                    r["brand"]["pos"] = entity_pos(brand, names)
                    if r["brand"]["pos"]:
                        r["brand"]["mentioned"] = True
                    for c, cr in zip(comps, r["competitors"]):
                        cr["pos"] = entity_pos(c, names)
                        if cr["pos"]:
                            cr["mentioned"] = True
                else:
                    r["pos_error"] = True
            if job.get("sentiment") and r["brand"]["mentioned"] and job["key"]:
                r["sentiment"], r["sentiment_reason"] = rate_sentiment(job["key"], job["helper"] if model in DFS_ENGINES else model,
                                                                      job["brands"] or [job["domain"]], job["domain"], r["answer"])
        return r

    try:
        tasks = [(p, m) for p in job["prompts"] for m in job["models"]]
        job["total"] = len(tasks)
        with ThreadPoolExecutor(max_workers=CITE_PARALLEL) as ex:
            futs = {ex.submit(one, t): t for t in tasks}
            for f in as_completed(futs):
                try:
                    job["results"].append(f.result())
                except Exception as e:
                    p, m = futs[f]
                    job["results"].append({"prompt": p, "model": m, "error": f"{type(e).__name__}: {e}"})
                job["done"] += 1
                if job["stop"]:
                    for other in futs:
                        other.cancel()
                    break
        job["status"] = "stopped" if job["stop"] else "finished"
    except Exception as e:
        job["status"] = "failed"
        job["error"] = f"{type(e).__name__}: {e}"
    finally:
        job["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        job["summary"] = cite_summary(job)
        job["key"] = ""
        try:
            if save_cite(job):
                CITES.pop(job["id"], None)
        except Exception:
            pass
        done = [k for k, j in CITES.items() if j["status"] != "running"]
        for k in done[:-5]:
            CITES.pop(k, None)


def _str_list(v, max_items, max_len):
    if isinstance(v, str):
        v = re.split(r"[\n,]", v)
    if not isinstance(v, list):
        return []
    out = []
    for x in v:
        x = str(x).strip()[:max_len]
        if x and x not in out:
            out.append(x)
    return out[:max_items]


def start_cite(p):
    key = openrouter_key(p.get("key"))
    only_aio = bool(p.get("models")) and all(str(m) in DFS_ENGINES for m in p.get("models")) and not p.get("positions", True)
    if not key and not only_aio:
        return {"error": "No OpenRouter API key. Save one in Settings first."}, 400
    domain = _clean_domain(str(p.get("domain", "")))
    if not domain or "." not in domain:
        return {"error": "Enter your site's domain, like example.com."}, 400
    prompts = list(dict.fromkeys(x for x in (str(s).strip()[:300] for s in (p.get("prompts") or []) if isinstance(s, str)) if x))
    if len(prompts) > CITE_MAX_QUESTIONS:
        return {"error": f"Use up to {CITE_MAX_QUESTIONS} questions per test."}, 400
    if not prompts:
        return {"error": "Add at least one question."}, 400
    models = _str_list(p.get("models"), 10, 200)
    if any(m in DFS_ENGINES for m in models) and not dfs_public()["ready"]:
        return {"error": "The ChatGPT and Gemini apps and the Google engines need a DataForSEO login. Add it in Settings."}, 400
    if sum(1 for m in models if m not in DFS_ENGINES) > 6:
        return {"error": "Pick up to 6 AI models, plus any DataForSEO engines."}, 400
    if not models:
        return {"error": "Pick at least one model."}, 400
    engine = p.get("engine") if p.get("engine") in SEARCH_ENGINES else "auto"
    location = None
    loc = p.get("location")
    if isinstance(loc, dict):
        location = {k: str(loc.get(k, "")).strip()[:60] for k in ("city", "region", "country") if str(loc.get(k, "")).strip()}
        location = location or None
    with _CITE_LOCK:
        if any(j["status"] == "running" for j in CITES.values()):
            return {"error": "A citation test is already running. Wait for it to finish, or stop it first."}, 409
        job = {"id": secrets.token_hex(6), "domain": domain, "brands": _str_list(p.get("brands"), 10, 80),
               "competitors": _str_list(p.get("competitors"), 10, 120), "prompts": prompts, "models": models,
               "engine": engine, "location": location, "status": "running", "total": len(prompts) * len(models),
               "cost_feature": str(p.get("cost_feature") or "")[:40] or None,
               "done": 0, "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "finished_at": "", "error": "",
               "results": [], "stop": False, "key": key, "sentiment": bool(p.get("sentiment", True)),
               "positions": bool(p.get("positions", True)), "helper": helper_model(),
               "aio_location": str(p.get("aio_location") or "").strip()[:120] or None,
               "language": (lambda x: x if x in WIZ_LANGS else None)(str(p.get("language") or "")[:2].lower())}
        CITES[job["id"]] = job
    threading.Thread(target=_run_cite, args=(job,), daemon=True).start()
    return {"id": job["id"]}, 200


# ---------------------------------------------------------------- AI helpers: score, sentiment, question ideas, outreach briefs
def or_chat(key, model, system, user, temperature=0.3, timeout=120):
    payload = {"model": model, "temperature": temperature, "usage": {"include": True},
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    req = urllib.request.Request(OPENROUTER_URL, data=json.dumps(payload).encode(), headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost", "X-Title": "Clay Visibility Studio"})
    try:
        try:
            resp = urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.URLError as e:
            if not isinstance(e, urllib.error.HTTPError) and "CERTIFICATE" in str(e.reason).upper():
                resp = urllib.request.urlopen(req, timeout=timeout, context=_UNVERIFIED_SSL)
            else:
                raise
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", errors="replace")
        try:
            msg = json.loads(msg).get("error", {}).get("message", msg)
        except Exception:
            pass
        return None, f"HTTP {e.code}: {msg}"[:400]
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"[:400]
    if "error" in data:
        err = data["error"]
        return None, (err.get("message", str(err)) if isinstance(err, dict) else str(err))[:400]
    log_cost("OpenRouter", (data.get("usage") or {}).get("cost"), model)
    try:
        content = data["choices"][0]["message"]["content"] or ""
    except Exception:
        return None, "Unexpected response from OpenRouter."
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content, None


def extract_json(text):
    if not text:
        return None
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.M)
    for pat in (r"\{.*\}", r"\[.*\]"):
        m = re.search(pat, t, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                pass
    return None


def answer_score(r):
    b = r.get("brand") or {}
    s = 0
    if b.get("mentioned"):
        s += 40 + {"positive": 20, "negative": 0}.get(r.get("sentiment"), 10)
    if b.get("cited"):
        rank = b.get("rank") or 9
        s += 40 if rank == 1 else 30 if rank == 2 else 20 if rank == 3 else 10
    return s


def cite_summary(job):
    ok = [r for r in (job.get("results") or []) if not r.get("error") and r.get("brand")]
    if not ok:
        return {"score": None, "answers": 0, "cited": 0, "named": 0, "positive": 0, "negative": 0, "questions": 0, "named_q": 0, "top3_q": None}
    byq = {}
    for r in ok:
        byq.setdefault(r.get("prompt"), []).append(r)
    has_pos = any("entities" in r for r in ok)
    return {"score": round(sum(answer_score(r) for r in ok) / len(ok)), "answers": len(ok),
            "cited": sum(1 for r in ok if r["brand"].get("cited")), "named": sum(1 for r in ok if r["brand"].get("mentioned")),
            "positive": sum(1 for r in ok if r.get("sentiment") == "positive"),
            "negative": sum(1 for r in ok if r.get("sentiment") == "negative"),
            "questions": len(byq), "named_q": sum(1 for rs in byq.values() if any(x["brand"].get("mentioned") for x in rs)),
            "top3_q": sum(1 for rs in byq.values() if any((x["brand"].get("pos") or 99) <= 3 for x in rs)) if has_pos else None}


def rate_sentiment(key, model, names, domain, answer):
    system = ("You judge how an AI assistant's answer describes one business. Reply with JSON only.")
    user = (f"Business: {', '.join(names)} ({domain})\n\nAnswer to judge:\n<<<\n{answer[:6000]}\n>>>\n\n"
            "How does the answer describe this business? Positive means it is recommended or praised; negative means "
            "it is criticised or warned against; neutral means it is only listed or mentioned.\n"
            'Return only JSON: {"sentiment": "positive" or "neutral" or "negative", "reason": "one short sentence"}')
    txt, err = or_chat(key, model, system, user, temperature=0, timeout=90)
    j = extract_json(txt) if not err else None
    if isinstance(j, dict) and j.get("sentiment") in ("positive", "neutral", "negative"):
        return j["sentiment"], str(j.get("reason", ""))[:300]
    return None, ""


def _page_excerpt(url, n=4000):
    r = http_get(url, CHROME_UA, timeout=15)
    if r["error"] or (r["status"] or 0) >= 400 or not r["html"]:
        return "", "", ""
    p = PageExtractor()
    try:
        p.feed(r["html"])
    except Exception:
        pass
    return re.sub(r"\s+", " ", p.title).strip()[:200], (p.meta.get("description") or "")[:400], p.text()[:n]


def suggest_questions(p):
    key = openrouter_key(None)
    if not key:
        return {"error": "No OpenRouter API key. Save one in Settings first."}, 400
    model = str(p.get("model") or "").strip()[:200]
    if not model:
        return {"error": "Pick a model."}, 400
    try:
        site = _normalize_url(str(p.get("site", "")))
    except BlockedURL as e:
        return {"error": str(e)}, 400
    brands = _str_list(p.get("brands"), 6, 80)
    personas = _str_list(p.get("personas"), 6, 60)
    location = str(p.get("location", "")).strip()[:120]
    try:
        count = max(4, min(100, int(p.get("count", 12))))
    except (TypeError, ValueError):
        count = 12
    title, desc, text = _page_excerpt(site, 3500)
    persona_line = (f"Spread the questions across these customer types and label each with one of them: {', '.join(personas)}."
                    if personas else "Label each question with a short customer type, for example 'homeowner' or 'property manager'.")
    system = "You help a marketing agency test how AI assistants answer real customer questions. Reply with JSON only."
    user = (f"Business website: {site}\nPage title: {title or '(unknown)'}\nDescription: {desc or '(none)'}\n"
            f"Location served: {location or 'not specified'}\nHomepage text (excerpt):\n<<<\n{text or '(the page could not be read)'}\n>>>\n\n"
            f"Write {count} questions that real potential customers would type into an AI assistant such as ChatGPT when looking "
            "for what this business offers. Mix intents: finding a provider, comparing options, cost, and problem or how-to "
            "questions. Include the location in some questions if one is given. Do NOT mention the business or brand name, so the "
            f"test shows whether AI recommends it on its own. {persona_line}\n"
            'Return only JSON: {"questions": [{"question": "...", "persona": "...", "intent": "find a provider or compare or cost or how-to or problem"}]}')
    txt, err = or_chat(key, model, system, user, temperature=0.7, timeout=150)
    if err:
        return {"error": err}, 502
    j = extract_json(txt)
    items = j.get("questions") if isinstance(j, dict) else j if isinstance(j, list) else None
    if not isinstance(items, list):
        return {"error": "The model did not return a usable list. Try again or pick another model."}, 502
    out, seen = [], set()
    low_brands = [b.lower() for b in brands if len(b) >= 3]
    for it in items:
        q = (it.get("question") if isinstance(it, dict) else it) or ""
        q = re.sub(r"\s+", " ", str(q)).strip()[:300]
        if not q or q.lower() in seen or any(b in q.lower() for b in low_brands):
            continue
        seen.add(q.lower())
        out.append({"question": q, "persona": str(it.get("persona", ""))[:60] if isinstance(it, dict) else "",
                    "intent": str(it.get("intent", ""))[:40] if isinstance(it, dict) else ""})
    if not out:
        return {"error": "No usable questions came back. Try again or pick another model."}, 502
    return {"questions": out[:count], "model": model}, 200


def outreach_brief(p):
    key = openrouter_key(None)
    if not key:
        return {"error": "No OpenRouter API key. Save one in Settings first."}, 400
    model = str(p.get("model") or "").strip()[:200]
    if not model:
        return {"error": "Pick a model."}, 400
    try:
        url = _normalize_url(str(p.get("url", "")))
    except BlockedURL as e:
        return {"error": str(e)}, 400
    domain = _clean_domain(str(p.get("domain", "")))
    brands = _str_list(p.get("brands"), 6, 80)
    comps = _str_list(p.get("competitors"), 10, 120)
    question = str(p.get("question", "")).strip()[:300]
    ptitle, _desc, text = _page_excerpt(url, 4000)
    title = ptitle or str(p.get("title", "")).strip()[:200]
    system = "You write short, practical outreach briefs for a marketing agency. Plain text only, no Markdown headings."
    user = (f"Our client: {', '.join(brands) or domain} ({domain})\n"
            f"AI assistants cited this page when answering: \"{question}\"\n"
            f"Page: {title or '(no title)'} - {url}\n"
            f"Competitors named in those AI answers: {', '.join(comps) or 'none'}\n"
            f"Page excerpt:\n<<<\n{text or '(the page could not be fetched)'}\n>>>\n\n"
            "Write a brief with four short parts: 1) what this page is and who seems to run it, based on the excerpt; "
            "2) why our client would fit on it; 3) the best approach, such as a listing request, a review, an expert quote, "
            "or a correction; 4) a first outreach email under 120 words. Do not invent facts about our client: use "
            "placeholders like [service] or [city] where details are missing.")
    txt, err = or_chat(key, model, system, user, temperature=0.5, timeout=150)
    if err:
        return {"error": err}, 502
    return {"brief": (txt or "").strip()[:6000], "model": model}, 200


# ---------------------------------------------------------------- site scan
SCANS = {}
_SCAN_LOCK = threading.Lock()
try:
    SCAN_MAX_PAGES = max(1, min(10000, int(os.environ.get("SCAN_MAX_PAGES") or 2000)))
except ValueError:
    SCAN_MAX_PAGES = 2000
SCAN_ID_RE = re.compile(r"^[a-f0-9]{12}$")
SKIP_EXT_RE = re.compile(r"\.(jpe?g|png|gif|webp|avif|svg|ico|pdf|zip|gz|rar|mp4|mp3|webm|mov|css|js|json|xml|txt|csv|docx?|xlsx?|pptx?)$", re.I)
LOC_RE = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", re.I | re.S)
HREF_RE = re.compile(r'<a\b[^>]*?\bhref\s*=\s*["\']([^"\'#]+)', re.I)


def _bare_host(u):
    h = (urllib.parse.urlsplit(u).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def _page_like(u):
    p = urllib.parse.urlsplit(u)
    return p.scheme in ("http", "https") and not SKIP_EXT_RE.search(p.path)


def _is_sitemap(body):
    return "<urlset" in body or "<sitemapindex" in body


def discover_urls(start_url, limit):
    parts = urllib.parse.urlsplit(start_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    host = _bare_host(start_url)
    given_sitemap = bool(re.search(r"\.xml(\.gz)?$", parts.path, re.I))
    if given_sitemap:
        queue = [start_url]
    else:
        queue = []
        r = http_get(origin + "/robots.txt", CHROME_UA, accept="text/plain,*/*")
        if r["status"] == 200 and r["html"]:
            queue = re.findall(r"(?im)^\s*sitemap\s*:\s*(\S+)", r["html"])
        if not queue:
            for cand in (origin + "/sitemap_index.xml", origin + "/sitemap.xml", origin + "/wp-sitemap.xml"):
                c = http_get(cand, CHROME_UA, accept="application/xml,text/xml,*/*")
                if c["status"] == 200 and _is_sitemap(c["html"] or ""):
                    queue = [cand]
                    break
    urls, seen, used = [], set(), []
    while queue and len(seen) < 200 and len(urls) < SCAN_MAX_PAGES * 5:
        sm = queue.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        r = http_get(sm, CHROME_UA, accept="application/xml,text/xml,*/*")
        body = r["html"] or ""
        if r["status"] != 200 or not _is_sitemap(body):
            continue
        used.append(sm)
        locs = [html_unescape(x).strip() for x in LOC_RE.findall(body)]
        if "<sitemapindex" in body:
            children = [x for x in locs if _bare_host(x) == host]
            children.sort(key=lambda x: 0 if "page" in x.lower() else 1)
            queue = children + queue
        else:
            urls += [u for u in locs if _bare_host(u) == host and _page_like(u)]
    urls = list(dict.fromkeys(u.split("#")[0] for u in urls))
    source = "sitemap"
    if not urls:
        source = "links"
        r = http_get(start_url, CHROME_UA)
        base = r["final_url"] or start_url
        found = [urllib.parse.urljoin(base, h.strip()) for h in HREF_RE.findall(r["html"] or "")]
        urls = list(dict.fromkeys([start_url] + [u.split("#")[0] for u in found if _bare_host(u) == host and _page_like(u)]))
    elif not given_sitemap and not any(urllib.parse.urlsplit(u).path in ("", "/") for u in urls):
        urls.insert(0, origin + "/")
    return urls[:limit], {"source": source, "sitemaps": used[:10], "found": len(urls)}


def _norm_num(v):
    return re.sub(r"[,\s]", "", str(v or ""))


def scan_page(url, bot, rp):
    r = analyze(url, bot, rp)
    s = r.get("structured") or {}
    status = r["status"] or 0
    ok_fetch = not r["error"] and not r["challenge"] and 0 < status < 400
    counters_bad = sum(1 for c in r["counters"] if c["to"] is not None and _norm_num(c["shown"]) != _norm_num(c["to"]))
    robots_meta = (r["meta"].get("robots", "") + " " + (r["x_robots_tag"] or "")).lower()
    issues = []

    def iss(level, code, msg):
        issues.append({"level": level, "code": code, "msg": msg})

    if r["error"]:
        iss("error", "fetch", f"Could not fetch: {r['error']}")
    elif r["challenge"]:
        iss("error", "blocked", f"Got a bot challenge page instead of the content (HTTP {status})")
    elif status in REFUSED and _firewall_name({"server": r.get("server", "")}):
        iss("error", "firewall", f"HTTP {status}: {_firewall_name({'server': r.get('server', '')})} blocked our scanner")
    elif status >= 400:
        iss("error", "http", f"HTTP {status}")
    if r["robots_allowed"] is False:
        iss("error", "robots", f"robots.txt blocks {bot[1]}")
    if ok_fetch:
        if counters_bad:
            iss("error", "counters", f"{counters_bad} of {len(r['counters'])} animated counters show their starting value")
        if "noindex" in robots_meta:
            iss("warning", "noindex", "Marked noindex")
        if r["words"] < 100:
            iss("warning", "thin", f"Only {r['words']} words readable without JavaScript")
        if not r["title"]:
            iss("warning", "title", "No title")
        if not r["meta"].get("description"):
            iss("warning", "description", "No meta description")
        if not s.get("items"):
            iss("warning", "schema", "No structured data")
        elif (s.get("counts") or {}).get("error"):
            n = s["counts"]["error"]
            iss("warning", "schema_errors", f"{n} structured data error{'s' if n != 1 else ''}")
        final = (r["final_url"] or url).rstrip("/")
        if final != url.rstrip("/"):
            iss("info", "redirect", f"Redirects to {r['final_url']}")
    level = ("error" if any(i["level"] == "error" for i in issues)
             else "warning" if any(i["level"] == "warning" for i in issues) else "ok")
    return {"url": url, "final_url": r["final_url"], "status": r["status"], "ms": r["ms"], "words": r["words"],
            "title": (r["title"] or "")[:200], "counters": len(r["counters"]), "counters_bad": counters_bad,
            "schema_items": len(s.get("items") or []), "schema_errors": (s.get("counts") or {}).get("error", 0),
            "issues": issues, "level": level}


def _scan_public(job):
    return {k: v for k, v in job.items() if k != "stop"}


def _scan_dir():
    return os.path.join(DATA_DIR, "scans")


def save_scan(job):
    if not storage_writable():
        return False
    d = _scan_dir()
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, job["id"] + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_scan_public(job), f)
    os.replace(tmp, os.path.join(d, job["id"] + ".json"))
    files = sorted((os.path.join(d, x) for x in os.listdir(d) if x.endswith(".json")), key=os.path.getmtime, reverse=True)
    for old in files[30:]:
        try:
            os.remove(old)
        except Exception:
            pass
    return True


def load_scan(scan_id):
    job = SCANS.get(scan_id)
    if job:
        return _scan_public(job)
    if not SCAN_ID_RE.match(scan_id or ""):
        return None
    try:
        with open(os.path.join(_scan_dir(), scan_id + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def list_scans():
    keys = ("id", "url", "bot_label", "status", "total", "done", "started_at")
    out = [{k: j.get(k) for k in keys} for j in list(SCANS.values()) if j["status"] == "running"]
    try:
        d = _scan_dir()
        files = sorted((os.path.join(d, x) for x in os.listdir(d) if x.endswith(".json")), key=os.path.getmtime, reverse=True)[:20]
    except Exception:
        files = []
    for p in files:
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
            out.append({k: j.get(k) for k in keys})
        except Exception:
            pass
    return {"scans": out}


def _run_scan(job):
    try:
        urls, info = discover_urls(job["url"], job["limit"])
        job.update(info)
        job["total"] = len(urls)
        if not urls:
            job["status"] = "failed"
            job["error"] = "No pages found: there is no sitemap, and the start page has no links to the same site."
            return
        rp, _ = load_robots(urls[0])
        bot = BOT_BY_ID[job["bot"]]
        job["phase"] = "checking"
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(scan_page, u, bot, rp): u for u in urls}
            for f in as_completed(futs):
                try:
                    job["results"].append(f.result())
                except Exception as e:
                    u = futs[f]
                    job["results"].append({"url": u, "final_url": u, "status": None, "ms": None, "words": 0, "title": "",
                                           "counters": 0, "counters_bad": 0, "schema_items": 0, "schema_errors": 0,
                                           "issues": [{"level": "error", "code": "fetch", "msg": f"Check failed: {type(e).__name__}: {e}"}],
                                           "level": "error"})
                job["done"] += 1
                if job["stop"]:
                    for other in futs:
                        other.cancel()
                    break
        res_ = job["results"]
        if res_ and not job["stop"] and all(any(i.get("code") in ("firewall", "blocked") for i in x.get("issues") or []) for x in res_):
            fw = next((i["msg"].split(": ", 1)[1].split(" blocked")[0] for x in res_ for i in x["issues"] if i.get("code") == "firewall"),
                      "The site's firewall")
            job["status"] = "failed"
            job["error"] = (f"{fw} blocks our scanner on this site (HTTP 403 for every page, the sitemap included), so pages can't be checked "
                            "from our server. This doesn't mean AI crawlers are blocked: real crawlers are recognised by their IP addresses. "
                            f"To scan it, ask the owner to allow our server's IP address{(' ' + server_public_ip()) if server_public_ip() else ''} "
                            "(Settings shows the steps).")
        else:
            job["status"] = "stopped" if job["stop"] else "finished"
    except Exception as e:
        job["status"] = "failed"
        job["error"] = f"{type(e).__name__}: {e}"
    finally:
        job["phase"] = "done"
        job["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            if save_scan(job):
                SCANS.pop(job["id"], None)
        except Exception:
            pass
        done = [k for k, j in SCANS.items() if j["status"] != "running"]
        for k in done[:-5]:
            SCANS.pop(k, None)


def start_scan(url, bot_id, limit):
    url = (url or "").strip()
    if not url:
        return {"error": "Enter a site or sitemap URL."}, 400
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    try:
        check_public_url(url)
    except BlockedURL as e:
        return {"error": str(e)}, 400
    if bot_id not in BOT_BY_ID:
        bot_id = "gptbot"
    try:
        limit = max(1, min(SCAN_MAX_PAGES, int(limit)))
    except Exception:
        limit = 50
    with _SCAN_LOCK:
        if any(j["status"] == "running" for j in SCANS.values()):
            return {"error": "A scan is already running. Wait for it to finish, or stop it first."}, 409
        job = {"id": secrets.token_hex(6), "url": url, "bot": bot_id, "bot_label": BOT_BY_ID[bot_id][1],
               "limit": limit, "status": "running", "phase": "discovering", "total": 0, "done": 0, "found": 0,
               "source": "", "sitemaps": [], "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "finished_at": "",
               "error": "", "results": [], "stop": False}
        SCANS[job["id"]] = job
    threading.Thread(target=_run_scan, args=(job,), daemon=True).start()
    return {"id": job["id"]}, 200


# ---------------------------------------------------------------- settings
def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def storage_writable():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        return os.access(DATA_DIR, os.W_OK)
    except Exception:
        return False


def save_settings(updates):
    with _SETTINGS_LOCK:
        data = load_settings()
        data.update(updates)
        data = {k: v for k, v in data.items() if v is not None and v != ""}
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            pass
        os.replace(tmp, SETTINGS_FILE)
        return data


def key_hint(key):
    return f"{key[:8]}…{key[-4:]}" if len(key) > 16 else "set"


def settings_public():
    s = load_settings()
    saved = s.get("openrouter_key", "")
    env = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if saved:
        source, hint = "saved", key_hint(saved)
    elif env:
        source, hint = "env", key_hint(env)
    else:
        source, hint = "none", ""
    return {"key_source": source, "key_hint": hint, "models": s.get("models", []),
            "storage_ok": storage_writable(), "auth": bool(APP_PASSWORD),
            "agency_name": s.get("agency_name", ""), "agency_contact": s.get("agency_contact", ""),
            "smtp": smtp_public(), "scan_max": SCAN_MAX_PAGES, "cite_max": CITE_MAX_QUESTIONS,
            "dataforseo": dfs_public(), "helper_model": s.get("helper_model", ""), "psi_key_set": bool(psi_key()), "mcp_token": mcp_token(), "google": google_public(),
            "logo": {"light": bool(brand_logo("light")[0]), "dark": bool(brand_logo("dark")[0]), "v": s.get("brand_v", 0)}}


# ---------------------------------------------------------------- sessions
def _session_secret():
    base = os.environ.get("SESSION_SECRET") or APP_PASSWORD or "local"
    return hashlib.sha256(("abvc-session|" + APP_USERNAME + "|" + base).encode()).digest()


def make_session():
    exp = str(int(time.time()) + SESSION_DAYS * 86400)
    sig = hmac.new(_session_secret(), exp.encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def valid_session(token):
    try:
        exp, sig = token.split(".", 1)
        if int(exp) < time.time():
            return False
        good = hmac.new(_session_secret(), exp.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, good)
    except Exception:
        return False


def login_allowed(ip):
    now = time.time()
    recent = [t for t in _LOGIN_FAILS.get(ip, []) if now - t < 900]
    _LOGIN_FAILS[ip] = recent
    return len(recent) < 10


def record_login_fail(ip):
    _LOGIN_FAILS.setdefault(ip, []).append(time.time())


# ---------------------------------------------------------------- OpenRouter
def openrouter_key(given):
    return ((given or "").strip() or load_settings().get("openrouter_key", "")
            or os.environ.get("OPENROUTER_API_KEY", "").strip())


FETCH_ENGINES = ("openrouter", "native", "auto", "exa", "parallel", "firecrawl")
OPENROUTER_URL = os.environ.get("OPENROUTER_URL", "https://openrouter.ai/api/v1/chat/completions")


def ask_model(key, model, bot_label, url, text, question, mode="text", engine="openrouter"):
    key = openrouter_key(key)
    if not key:
        return {"model": model, "error": "No OpenRouter API key. Save one in Settings or set OPENROUTER_API_KEY."}
    truncated = False
    tools = None
    if mode == "fetch":
        engine = engine if engine in FETCH_ENGINES else "openrouter"
        host = urllib.parse.urlsplit(url).hostname or ""
        domains = sorted({host, host[4:] if host.startswith("www.") else host} - {""})
        system = (
            "You are an AI assistant with a web fetch tool. Fetch the exact URL the user gives you and answer "
            "the question using ONLY the content you fetched. Do not use outside knowledge about the site or company. "
            "Start your answer with one line: 'Fetch: succeeded' or 'Fetch: failed - <reason>'. "
            "If information is missing, unclear, or looks like a placeholder (such as 0), say so explicitly. "
            "Quote numbers exactly as they appear in the content."
        )
        user = f"URL: {url}\n\nFetch this page, then answer.\n\nQUESTION: {question}"
        tools = [{"type": "openrouter:web_fetch", "parameters": {
            "engine": engine, "max_uses": 3, "max_content_tokens": 30000, "allowed_domains": domains}}]
    else:
        truncated = len(text) > MAX_TEXT_FOR_AI
        content = text[:MAX_TEXT_FOR_AI]
        system = (
            f"You are an AI assistant. Below is the content of one web page exactly as the crawler "
            f"'{bot_label}' received it: the raw HTML converted to text, with no JavaScript executed. "
            "Answer the user's question using ONLY this content. Do not use outside knowledge about the "
            "site or company. If information is missing, unclear, or looks like a placeholder (such as 0), "
            "say so explicitly. Quote numbers exactly as they appear in the content."
        )
        user = (f"URL: {url}\n\nPAGE CONTENT{' (truncated)' if truncated else ''}:\n<<<\n{content}\n>>>\n\n"
                f"QUESTION: {question}")
    payload = {"model": model, "temperature": 0.2,
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if tools:
        payload["tools"] = tools
    req = urllib.request.Request(OPENROUTER_URL, data=json.dumps(payload).encode(), headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost",
        "X-Title": "Clay Visibility Studio",
    })
    t0 = time.time()
    try:
        try:
            resp = urllib.request.urlopen(req, timeout=180)
        except urllib.error.URLError as e:
            if not isinstance(e, urllib.error.HTTPError) and "CERTIFICATE" in str(e.reason).upper():
                resp = urllib.request.urlopen(req, timeout=180, context=_UNVERIFIED_SSL)
            else:
                raise
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", errors="replace")
        try:
            msg = json.loads(msg).get("error", {}).get("message", msg)
        except Exception:
            pass
        if mode == "fetch" and e.code == 403:
            msg += " Check that Web Fetch, and this engine, are allowed on OpenRouter's Tools page."
        elif mode == "fetch" and e.code in (400, 404):
            msg += " This model may not support tool calling; try another model."
        return {"model": model, "error": f"HTTP {e.code}: {msg}", "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"model": model, "error": f"{type(e).__name__}: {e}", "ms": int((time.time() - t0) * 1000)}
    if "error" in data:
        err = data["error"]
        return {"model": model, "error": err.get("message", str(err)) if isinstance(err, dict) else str(err)}
    try:
        answer = data["choices"][0]["message"]["content"] or ""
    except Exception:
        answer = json.dumps(data)[:2000]
    return {"model": model, "answer": answer, "ms": int((time.time() - t0) * 1000),
            "usage": data.get("usage", {}), "truncated": truncated,
            "mode": mode, "engine": engine if mode == "fetch" else None}


def list_models():
    r = http_get("https://openrouter.ai/api/v1/models", CHROME_UA, accept="application/json")
    if r["error"] or r["status"] != 200:
        return {"error": r["error"] or f"HTTP {r['status']}"}
    try:
        data = json.loads(r["html"]).get("data", [])
        return {"models": sorted(m.get("id", "") for m in data if m.get("id"))}
    except Exception as e:
        return {"error": str(e)}


# ---------------------------------------------------------------- web server
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype, headers=None):
        b = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _json(self, obj, code=200, headers=None):
        self._send(code, json.dumps(obj), "application/json; charset=utf-8", headers)

    def _redirect(self, location, cookie=None):
        self.send_response(303)
        self.send_header("Location", location)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _client_ip(self):
        fwd = self.headers.get("X-Forwarded-For", "")
        return fwd.split(",")[0].strip() if fwd else self.client_address[0]

    def _cookie(self, name):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def _secure(self):
        return self.headers.get("X-Forwarded-Proto", "").lower() == "https"

    def _authorized(self):
        if not APP_PASSWORD:
            return True
        return valid_session(self._cookie(SESSION_COOKIE))

    def _deny(self):
        self._json({"error": "Login required", "login": True}, 401)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/health":
            return self._json({"ok": True})
        if path == "/login":
            if self._authorized():
                return self._redirect("/")
            return self._send(200, read_web("login.html"), "text/html; charset=utf-8")
        if path.startswith("/r/"):
            rid = path[3:]
            pdf = rid.endswith(".pdf")
            rid = rid[:-4] if pdf else rid
            src = os.path.join(_reports_dir(), rid + ".html")
            if not REPORT_ID_RE.match(rid) or not os.path.exists(src):
                return self._send(404, "Report not found", "text/plain; charset=utf-8")
            hdrs = {"X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"}
            if pdf:
                data, err = report_pdf(rid)
                if err:
                    return self._send(503, err, "text/plain; charset=utf-8", hdrs)
                try:
                    with open(os.path.join(_reports_dir(), rid + ".json"), encoding="utf-8") as f:
                        meta = json.load(f)
                    fname = re.sub(r"[^A-Za-z0-9.-]+", "-", f"AI-visibility-{'snapshot' if meta.get('kind') == 'prospect' else 'report'}-{meta.get('name', 'client')}-{meta.get('created_at', '')[:10]}") + ".pdf"
                except Exception:
                    fname = "AI-visibility-report.pdf"
                hdrs["Content-Disposition"] = f'attachment; filename="{fname}"'
                return self._send(200, data, "application/pdf", hdrs)
            with open(src, encoding="utf-8") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8", hdrs)
        if path.startswith("/mcp/"):
            return self._json({"error": "This MCP endpoint accepts POST requests (Streamable HTTP)."}, 405)
        if path in ("/oauth/google/start", "/oauth/google/callback"):
            if not self._authorized():
                return self._redirect("/login")
            if path.endswith("start"):
                return google_oauth_start(self)
            return google_oauth_callback(self, urllib.parse.urlsplit(self.path).query)
        if path in ("/brand/logo-light", "/brand/logo-dark"):
            data, mime = brand_logo(path.rsplit("-", 1)[1])
            if not data:
                return self._send(404, "No logo", "text/plain; charset=utf-8")
            return self._send(200, data, mime)
        if path in ("/portal", "/portal/"):
            hdrs = {"X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "same-origin"}
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            preview = (q.get("preview") or [""])[0]
            if preview and self._authorized():
                proj = next((x for x in load_projects() if x.get("id") == preview), None)
                if proj:
                    return self._send(200, render_portal(proj, "Preview", True), "text/html; charset=utf-8", hdrs)
            user = portal_user_from_token(self._cookie(PORTAL_COOKIE))
            proj = next((x for x in load_projects() if user and x.get("id") == user.get("project_id")), None)
            if not user or not proj:
                return self._redirect("/portal/login")
            return self._send(200, render_portal(proj, user.get("name") or user.get("email")), "text/html; charset=utf-8", hdrs)
        if path == "/portal/login":
            if portal_user_from_token(self._cookie(PORTAL_COOKIE)):
                return self._redirect("/portal")
            agency = _he((load_settings().get("agency_name") or "").strip() or "Client portal")
            page = read_web("portal_login.html").decode("utf-8").replace("__AGENCY__", agency)
            return self._send(200, page, "text/html; charset=utf-8", {"X-Robots-Tag": "noindex, nofollow"})
        if path in ("/guide", "/guide/"):
            # public how-to guide, safe to share: no client data, no keys
            agency = _he((load_settings().get("agency_name") or "").strip() or "Clay Visibility Studio")
            page = read_web("guide.html").decode("utf-8").replace("__AGENCY__", agency)
            return self._send(200, page, "text/html; charset=utf-8", {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-cache"})
        if path == "/portal/logout":
            return self._redirect("/portal/login", f"{PORTAL_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
        if path == "/logout":
            return self._redirect("/login", f"{SESSION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
        if not self._authorized():
            return self._deny() if path.startswith("/api/") else self._redirect("/login")
        if path == "/":
            self._send(200, read_web("index.html"), "text/html; charset=utf-8")
        elif path in STATIC_FILES:
            name, ctype = STATIC_FILES[path]
            self._send(200, read_web(name), ctype)
        elif path == "/api/bots":
            self._json([{"id": b[0], "label": b[1], "note": b[4], "default": b[5]} for b in BOTS])
        elif path == "/api/models":
            self._json(list_models())
        elif path == "/api/settings":
            self._json(settings_public())
        elif path == "/api/server-ip":
            self._json({"ip": server_public_ip()})
        elif path == "/api/scan/status":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            job = load_scan((q.get("id") or [""])[0])
            try:
                since = max(0, int((q.get("since") or ["0"])[0]))
            except ValueError:
                since = 0
            if job and since:
                job = dict(job, results=(job.get("results") or [])[since:], results_from=since)
            self._json(job if job else {"error": "Scan not found. It may have been removed."}, 200 if job else 404)
        elif path == "/api/scan/list":
            self._json(list_scans())
        elif path == "/api/cite/status":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            job = load_cite((q.get("id") or [""])[0])
            self._json(job if job else {"error": "Test not found. It may have been removed."}, 200 if job else 404)
        elif path == "/api/cite/list":
            self._json(list_cites())
        elif path == "/api/google/properties":
            body, code = google_properties()
            self._json(body, code)
        elif path == "/api/traffic":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._json(load_traffic((q.get("project") or [""])[0]))
        elif path == "/api/reviews":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            body, code = reviews_state((q.get("project") or [""])[0])
            self._json(body, code)
        elif path == "/api/content":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            body, code = content_state((q.get("project") or [""])[0])
            self._json(body, code)
        elif path == "/api/cite/rates":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._json(prompt_rates((q.get("domain") or [""])[0], (q.get("runs") or ["8"])[0], (q.get("test") or [""])[0]))
        elif path == "/api/prospects":
            body, code = prospects_state()
            self._json(body, code)
        elif path == "/api/costs":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._json(cost_report((q.get("month") or [""])[0]))
        elif path == "/api/costs/balances":
            body, code = cost_balances()
            self._json(body, code)
        elif path == "/api/accuracy":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            body, code = accuracy_state((q.get("project") or [""])[0])
            self._json(body, code)
        elif path == "/api/portfolio":
            self._json(portfolio())
        elif path == "/api/dash":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            body, code = dash_state((q.get("project") or [""])[0])
            self._json(body, code)
        elif path == "/api/tasks":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._json(load_tasks((q.get("project") or [""])[0]))
        elif path == "/api/market":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._json(load_market(_clean_domain((q.get("domain") or [""])[0])))
        elif path == "/api/portal/users":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._json(portal_users_for((q.get("project") or [""])[0]))
        elif path == "/api/monitor":
            self._json(monitor_overview())
        elif path == "/api/monitor/runs":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            pid = (q.get("project") or [""])[0]
            self._json({"runs": (_mon_state(pid).get("runs") or []) if MON_ID_RE.match(pid) else [], "running": MON_RUNNING.get(pid, "")})
        elif path == "/api/reports":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._json(list_reports((q.get("project") or [""])[0]))
        elif path == "/api/compare/list":
            self._json(list_compares())
        elif path == "/api/compare/get":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            job = load_compare((q.get("id") or [""])[0])
            self._json(job if job else {"error": "Comparison not found."}, 200 if job else 404)
        elif path == "/api/projects":
            self._json(projects_with_latest())
        else:
            self._send(404, "Not found", "text/plain")

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/mcp/"):
            return mcp_http(self, path[5:])
        _COST_CTX.set({"feature": "Other", "site": ""})
        if path.startswith("/api/brand/logo/"):
            if not self._authorized():
                return self._deny()
            body, code = save_brand_logo(self, path.rsplit("/", 1)[1])
            return self._json(body, code)
        if path == "/api/logs/analyze":
            if not self._authorized():
                return self._deny()
            try:
                body, code = analyze_log_upload(self)
            except Exception as e:
                body, code = {"error": f"{type(e).__name__}: {e}"}, 500
            return self._json(body, code)
        if "application/json" not in self.headers.get("Content-Type", ""):
            return self._json({"error": "Expected a JSON request"}, 415)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length > MAX_BODY:
                return self._json({"error": "Request too large"}, 413)
            payload = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(payload, dict):
                raise ValueError
        except Exception:
            return self._json({"error": "Invalid request body"}, 400)
        set_cost_ctx(path, payload)

        if path == "/api/portal/login":
            ip = self._client_ip()
            if not login_allowed(ip):
                return self._json({"error": "Too many failed attempts. Try again in 15 minutes."}, 429)
            user = portal_login(str(payload.get("email", "")), str(payload.get("password", "")))
            if user:
                cookie = (f"{PORTAL_COOKIE}={make_portal_session(user)}; Path=/; Max-Age={SESSION_DAYS * 86400}; "
                          f"HttpOnly; SameSite=Lax" + ("; Secure" if self._secure() else ""))
                return self._json({"ok": True}, headers={"Set-Cookie": cookie})
            record_login_fail(ip)
            time.sleep(0.6)
            return self._json({"error": "Wrong email or password."}, 401)
        if path == "/api/login":
            if not APP_PASSWORD:
                return self._json({"ok": True})
            ip = self._client_ip()
            if not login_allowed(ip):
                return self._json({"error": "Too many failed attempts. Try again in 15 minutes."}, 429)
            user = str(payload.get("username", ""))
            pw = str(payload.get("password", ""))
            if (hmac.compare_digest(user.encode(), APP_USERNAME.encode())
                    and hmac.compare_digest(pw.encode(), APP_PASSWORD.encode())):
                cookie = (f"{SESSION_COOKIE}={make_session()}; Path=/; Max-Age={SESSION_DAYS * 86400}; "
                          f"HttpOnly; SameSite=Lax" + ("; Secure" if self._secure() else ""))
                return self._json({"ok": True}, headers={"Set-Cookie": cookie})
            record_login_fail(ip)
            time.sleep(0.6)
            return self._json({"error": "Wrong username or password."}, 401)

        if not self._authorized():
            return self._deny()
        try:
            if path == "/api/check":
                if not payload.get("url"):
                    return self._json({"error": "Enter a URL to check."}, 400)
                return self._json(run_check(payload["url"], payload.get("bots", [])))
            if path == "/api/ask":
                return self._json(ask_model(payload.get("key"), payload.get("model", ""),
                                            payload.get("bot", ""), payload.get("url", ""),
                                            payload.get("text", ""), payload.get("question", ""),
                                            "fetch" if payload.get("mode") == "fetch" else "text",
                                            str(payload.get("engine", "openrouter"))))
            if path == "/api/google/disconnect":
                body, code = google_disconnect()
                return self._json(body, code)
            if path == "/api/google/link":
                body, code = link_google(payload)
                return self._json(body, code)
            if path == "/api/traffic/refresh":
                body, code = traffic_refresh(payload)
                return self._json(body, code)
            if path == "/api/prospects/start":
                body, code = start_prospect(payload)
                return self._json(body, code)
            if path == "/api/prospects/convert":
                body, code = prospect_convert(payload)
                return self._json(body, code)
            if path == "/api/prospects/delete":
                body, code = prospect_delete(payload)
                return self._json(body, code)
            if path == "/api/accuracy/save":
                body, code = accuracy_save(payload)
                return self._json(body, code)
            if path == "/api/accuracy/draft":
                body, code = accuracy_draft_facts(payload)
                return self._json(body, code)
            if path == "/api/accuracy/start":
                body, code = start_accuracy(payload)
                return self._json(body, code)
            if path == "/api/reviews/check":
                body, code = start_reviews(payload)
                return self._json(body, code)
            if path == "/api/mcp/token":
                body, code = set_mcp(str(payload.get("action", "")))
                return self._json(body, code)
            if path == "/api/content/brief":
                body, code = content_brief(payload)
                return self._json(body, code)
            if path == "/api/content/draft":
                body, code = content_draft(payload)
                return self._json(body, code)
            if path == "/api/content/save":
                body, code = content_save(payload)
                return self._json(body, code)
            if path == "/api/wp/save":
                body, code = wp_save(payload)
                return self._json(body, code)
            if path == "/api/wp/test":
                body, code = wp_test(payload)
                return self._json(body, code)
            if path == "/api/wp/publish":
                body, code = wp_publish(payload)
                return self._json(body, code)
            if path == "/api/dash/refresh":
                body, code = start_dash_refresh(str(payload.get("project_id", "")))
                return self._json(body, code)
            if path == "/api/tasks/update":
                body, code = update_task(payload)
                return self._json(body, code)
            if path == "/api/tasks/add":
                body, code = add_task(payload)
                return self._json(body, code)
            if path == "/api/onboard/brand":
                body, code = onboard_brand(payload)
                return self._json(body, code)
            if path == "/api/onboard/prompts":
                body, code = onboard_prompts(payload)
                return self._json(body, code)
            if path == "/api/onboard/competitors":
                body, code = onboard_competitors(payload)
                return self._json(body, code)
            if path == "/api/market":
                body, code = market_mentions(payload)
                return self._json(body, code)
            if path == "/api/dataforseo/check":
                body, code = dfs_check()
                return self._json(body, code)
            if path == "/api/brand/logo-delete":
                body, code = delete_brand_logo(str(payload.get("variant", "")))
                return self._json(body, code)
            if path == "/api/portal/users/add":
                body, code = add_portal_user(payload)
                return self._json(body, code)
            if path == "/api/portal/users/reset":
                body, code = update_portal_user(str(payload.get("id", "")), "reset")
                return self._json(body, code)
            if path == "/api/portal/users/disable":
                body, code = update_portal_user(str(payload.get("id", "")), "disable", payload.get("disabled"))
                return self._json(body, code)
            if path == "/api/portal/users/delete":
                body, code = update_portal_user(str(payload.get("id", "")), "delete")
                return self._json(body, code)
            if path == "/api/monitor/save":
                host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or ""
                app_url = (f"{'https' if self._secure() else 'http'}://{host}" if host else "")
                body, code = save_monitor(payload, app_url)
                return self._json(body, code)
            if path == "/api/monitor/run":
                body, code = run_monitor_now(str(payload.get("project_id", "")))
                return self._json(body, code)
            if path == "/api/email/test":
                to = parse_emails(payload.get("to"))
                if not to:
                    return self._json({"error": "Enter a valid email address."}, 400)
                err = send_email(to, "Test email from Clay Visibility Studio",
                                 "This is a test. Monitoring alerts will arrive like this.",
                                 "<p>This is a test. Monitoring alerts will arrive like this.</p>")
                return self._json({"error": err} if err else {"ok": True, "to": to}, 502 if err else 200)
            if path == "/api/report":
                body, code = build_report(payload)
                return self._json(body, code)
            if path == "/api/reports/delete":
                body, code = delete_report(str(payload.get("id", "")))
                return self._json(body, code)
            if path == "/api/compare":
                body, code = run_compare(payload)
                return self._json(body, code)
            if path == "/api/jsgap":
                body, code = js_gap(payload.get("url", ""))
                return self._json(body, code)
            if path == "/api/readiness":
                body, code = review_readiness(payload.get("url", ""))
                return self._json(body, code)
            if path == "/api/readiness/ai":
                body, code = readiness_ai(payload)
                return self._json(body, code)
            if path == "/api/questions":
                body, code = suggest_questions(payload)
                return self._json(body, code)
            if path == "/api/brief":
                body, code = outreach_brief(payload)
                return self._json(body, code)
            if path == "/api/projects/save":
                body, code = save_project(payload)
                return self._json(body, code)
            if path == "/api/projects/delete":
                body, code = delete_project(str(payload.get("id", "")))
                return self._json(body, code)
            if path == "/api/cite/start":
                body, code = start_cite(payload)
                return self._json(body, code)
            if path == "/api/cite/stop":
                job = CITES.get(str(payload.get("id", "")))
                if job and job["status"] == "running":
                    job["stop"] = True
                return self._json({"ok": True})
            if path == "/api/access":
                body, code = check_access(payload.get("url", ""))
                return self._json(body, code)
            if path == "/api/llms":
                body, code = check_llms(payload.get("url", ""))
                return self._json(body, code)
            if path == "/api/llms/generate":
                body, code = generate_llms(payload.get("url", ""))
                return self._json(body, code)
            if path == "/api/scan/start":
                body, code = start_scan(payload.get("url", ""), str(payload.get("bot", "gptbot")), payload.get("limit", 50))
                return self._json(body, code)
            if path == "/api/scan/stop":
                job = SCANS.get(str(payload.get("id", "")))
                if job and job["status"] == "running":
                    job["stop"] = True
                return self._json({"ok": True})
            if path == "/api/settings":
                if not storage_writable():
                    return self._json({"error": f"The server cannot write to {DATA_DIR}. Add a persistent volume there."}, 500)
                updates = {}
                if payload.get("clear_key"):
                    updates["openrouter_key"] = None
                elif payload.get("openrouter_key"):
                    updates["openrouter_key"] = str(payload["openrouter_key"]).strip()[:500]
                if isinstance(payload.get("models"), list):
                    updates["models"] = [str(m).strip()[:200] for m in payload["models"] if str(m).strip()][:50]
                for k in ("agency_name", "agency_contact"):
                    if k in payload:
                        updates[k] = str(payload.get(k) or "").strip()[:160] or None
                if isinstance(payload.get("smtp"), dict):
                    sm, old = payload["smtp"], dict(load_settings().get("smtp") or {})
                    try:
                        port = max(1, min(65535, int(sm.get("port") or 587)))
                    except (TypeError, ValueError):
                        port = 587
                    new = {"host": str(sm.get("host") or "").strip()[:200], "port": port,
                           "security": sm.get("security") if sm.get("security") in SMTP_SECURITY else "starttls",
                           "user": str(sm.get("user") or "").strip()[:200], "from": str(sm.get("from") or "").strip()[:200],
                           "password": old.get("password", "")}
                    if sm.get("clear_password"):
                        new["password"] = ""
                    elif sm.get("password"):
                        new["password"] = str(sm["password"])[:300]
                    updates["smtp"] = new
                if isinstance(payload.get("dataforseo"), dict):
                    dp, old = payload["dataforseo"], dict(load_settings().get("dataforseo") or {})
                    new = {"login": str(dp.get("login") or "").strip()[:200], "location": str(dp.get("location") or "").strip()[:120],
                           "language": "en", "password": old.get("password", "")}
                    if dp.get("clear_password"):
                        new["password"] = ""
                    elif dp.get("password"):
                        new["password"] = str(dp["password"])[:300]
                    updates["dataforseo"] = new
                if isinstance(payload.get("google_client"), dict):
                    gc, old = payload["google_client"], dict(load_settings().get("google") or {})
                    new_id = _clean_str(gc.get("client_id"), 200)
                    new_secret = str(gc.get("client_secret") or "").strip()[:200]
                    if (new_id != old.get("client_id", "")) or (new_secret and new_secret != old.get("client_secret", "")):
                        old.update(refresh_token="", email="")
                        _G_TOKEN.update(token=None, exp=0)
                    old["client_id"] = new_id
                    if new_secret:
                        old["client_secret"] = new_secret
                    updates["google"] = old
                if "psi_key" in payload:
                    updates["psi_key"] = str(payload.get("psi_key") or "").strip()[:200] or None
                if "helper_model" in payload:
                    updates["helper_model"] = str(payload.get("helper_model") or "").strip()[:200] or None
                save_settings(updates)
                return self._json(settings_public())
        except Exception as e:
            return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        self._send(404, "Not found", "text/plain")

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
STATIC_FILES = {
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "application/javascript; charset=utf-8"),
}


def read_web(name):
    with open(os.path.join(WEB_DIR, name), "rb") as f:
        return f.read()


def main():
    is_local = HOST in LOCAL_HOSTS
    if not is_local and not APP_PASSWORD and not ALLOW_NO_AUTH:
        print("Refusing to start: HOST is public but APP_PASSWORD is not set.\n"
              "Set APP_PASSWORD (recommended) or ALLOW_NO_AUTH=1.", flush=True)
        sys.exit(1)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    if storage_writable():
        threading.Thread(target=_monitor_loop, daemon=True).start()
    url = f"http://localhost:{PORT}"
    print(f"\n  Clay Visibility Studio listening on {HOST}:{PORT}", flush=True)
    print(f"  Login: {'on (user ' + APP_USERNAME + ')' if APP_PASSWORD else 'off'}", flush=True)
    print(f"  Settings folder: {DATA_DIR} ({'writable' if storage_writable() else 'NOT writable'})", flush=True)
    print(f"  Private URLs: {'allowed' if ALLOW_PRIVATE else 'blocked'}", flush=True)
    print("  Press Ctrl+C to stop.\n", flush=True)
    if is_local and not os.environ.get("NO_BROWSER"):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
