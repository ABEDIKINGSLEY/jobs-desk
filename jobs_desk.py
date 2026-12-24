"""
Abedi Kingsley Careers: a daily digest of Nigerian job vacancies.

Every day it:
  1. collects new vacancies from Nigerian job sites (respecting each site's robots.txt),
  2. reads each advert's title, company, location and closing date (from the site's structured job data where
     available, otherwise from the page text),
  3. removes duplicates and expired jobs, and flags likely scams (fees, personal e-mail addresses),
  4. rebuilds a free job list website (GitHub Pages, docs/ folder) with every open job,
  5. sends you a ready-made post with the top new jobs to Telegram for approval,
  6. after your tap, posts to the Abedi Kingsley Careers Facebook Page (directly) and LinkedIn Page (through a
     Make.com scenario).

Modes:  python jobs_desk.py daily | poll | wait | test

GitHub secrets (Settings -> Secrets and variables -> Actions):
  TELEGRAM_BOT_TOKEN      the Abedi Kingsley Careers Desk bot (from @BotFather)
  TELEGRAM_CHAT_ID        your Telegram chat number (same as your other bots)
  CAREERS_FB_PAGE_ID      the Abedi Kingsley Careers Facebook Page ID
  CAREERS_FB_PAGE_TOKEN   a never-expiring Page token for that Page
  MAKE_WEBHOOK_URL        the webhook address of your Make.com scenario that posts to the LinkedIn Page
  EMAIL_ADDRESS           Gmail address that sends the daily jobs e-mail (same as your crypto bot is fine)
  EMAIL_APP_PASSWORD      that Gmail account's 16-letter app password
  EMAIL_TO                who receives it: one address, or several separated by commas

Telegram commands: /draft (fresh post now), /status (sources and job counts)
"""

# ====================================================================== SETTINGS (safe to edit)

BRAND = "Abedi Kingsley Careers"
HASHTAGS = "#NigeriaJobs #JobsInNigeria #Hiring #Careers"
SAFETY_LINE = "Apply only through the official link. Never pay anyone for a job, a form or an interview."
POST_TOP_N = 10                        # jobs listed in the daily post (trimmed automatically to fit LinkedIn)
INCLUDE_LINKS_IN_POST = True           # each job in the post gets its own link
MIN_DAYS_LEFT_FOR_POST = 2             # don't advertise jobs closing in less than this many days
NO_DEADLINE_KEEP_DAYS = 21             # jobs without a stated deadline stay on the site this long
MAX_NEW_PAGES_PER_SOURCE = 60          # job pages read per source per day
REQUEST_PAUSE_SECONDS = 1.0            # politeness pause between requests to the same site
DRAFT_EXPIRY_HOURS = 36
APPROVAL_WAIT_MINUTES = 10
FACEBOOK_GRAPH_VERSION = "v27.0"
SEND_EMAIL_DIGEST = True               # e-mail every new job each morning (needs the three EMAIL_ secrets)
EMAIL_BCC = True                       # with several recipients, hide their addresses from each other

# Where vacancies come from. type "rss" = a feed; type "listing" = listing pages whose job links match "link".
# The test mode reports how each source performs, so sources can be tuned or added here.
SOURCES = [
    {"name": "MyJobMag", "type": "listing",
     "urls": ["https://www.myjobmag.com/jobs", "https://www.myjobmag.com/jobs/2", "https://www.myjobmag.com/jobs/3"],
     "link": r"^https://www\.myjobmag\.com/jobs?/[a-z0-9][a-z0-9\-]{12,}/?$"},
    {"name": "Hot Nigerian Jobs", "type": "listing",
     "urls": ["https://www.hotnigerianjobs.com/", "https://www.hotnigerianjobs.com/hotjobs/"],
     "link": r"^https?://(www\.)?hotnigerianjobs\.com/hotjobs/\d+/[^/?#]+"},
    {"name": "Jobberman", "type": "listing",
     "urls": ["https://www.jobberman.com/jobs", "https://www.jobberman.com/jobs?page=2",
              "https://www.jobberman.com/jobs?page=3"],
     "link": r"^https://www\.jobberman\.com/listings/[a-z0-9\-]+$"},
    {"name": "Jobgurus", "type": "listing",
     "urls": ["https://www.jobgurus.com.ng/jobs"],
     "link": r"^https://www\.jobgurus\.com\.ng/jobs/view/[^?#]+$"},
    {"name": "Jobnow", "type": "rss", "url": "https://jobnow.ng/feed/"},
]

# Round-up posts ("Latest Jobs", "Job Openings") are not single vacancies, so they are skipped.
GENERIC_TITLE = (r"(?i)^(latest|new|current|today'?s|recent|top|hot|fresh)?\s*(job|jobs|vacanc(y|ies)|openings?|"
                 r"recruitments?|careers?|job openings|jobs in nigeria|job vacancies)(\s+in\s+nigeria)?"
                 r"(\s+\w+\s+\d{4})?$|^(job openings|latest jobs|jobs? today)\b")

# ====================================================================== (code below rarely needs editing)

import base64, html, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request, urllib.robotparser, uuid
import smtplib
import xml.etree.ElementTree as ET
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from datetime import date, datetime, timedelta, timezone

UTC = timezone.utc
LAGOS = timezone(timedelta(hours=1))
UA = "Mozilla/5.0 (compatible; AbediKingsleyCareersBot/1.0; +https://github.com)"
DATA, DOCS = "data", "docs"
STATE_FILE = os.path.join(DATA, "state.json")
JOBS_FILE = os.path.join(DATA, "jobs.json")
DRAFT_DIR = os.path.join(DATA, "drafts")
CARD_DIR = os.path.join(DOCS, "cards")
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")


def log(*a):
    print(*a, flush=True)


def today_lagos():
    return datetime.now(LAGOS).date()


# ---------------------------------------------------------------------- web

def http(method, url, *, data=None, json_body=None, headers=None, timeout=30, raw=False):
    headers = dict(headers or {})
    headers.setdefault("User-Agent", UA)
    body = None
    if json_body is not None:
        body = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    elif isinstance(data, dict):
        body = urllib.parse.urlencode(data).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif data is not None:
        body = data
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            content, status, rh = r.read(), r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        content, status, rh = e.read(), e.code, dict(e.headers or {})
    if raw:
        return status, content, rh
    try:
        return status, json.loads(content.decode("utf-8", "replace"))
    except Exception:
        return status, content.decode("utf-8", "replace")


def fetch_text(url, tries=2):
    last = None
    for attempt in range(tries):
        try:
            status, body = http("GET", url, timeout=25)
            if status == 200 and isinstance(body, str):
                return body
            if status == 200:                       # a JSON answer: return it as text
                return json.dumps(body)
            last = f"HTTP {status}"
            if status in (401, 403, 404, 410):
                break
        except Exception as e:
            last = type(e).__name__
        time.sleep(3 * (attempt + 1))
    raise RuntimeError(last)


_robots = {}


def allowed(url):
    """Respect the site's robots.txt rules for this address."""
    parts = urllib.parse.urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if base not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            status, body = http("GET", base + "/robots.txt", timeout=15)
            rp.parse(body.splitlines() if status == 200 and isinstance(body, str) else [])
        except Exception:
            rp.parse([])
        _robots[base] = rp
    return _robots[base].can_fetch(UA, url)


def multipart(fields, files):
    boundary = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out += [f"--{boundary}".encode(), f'Content-Disposition: form-data; name="{k}"'.encode(), b"", str(v).encode()]
    for k, (fn, content, mime) in files.items():
        out += [f"--{boundary}".encode(), f'Content-Disposition: form-data; name="{k}"; filename="{fn}"'.encode(),
                f"Content-Type: {mime}".encode(), b"", content]
    out += [f"--{boundary}--".encode(), b""]
    return b"\r\n".join(out), f"multipart/form-data; boundary={boundary}"


# ---------------------------------------------------------------------- state

def load_json(path, default):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)


def load_state():
    st = load_json(STATE_FILE, {})
    for k, v in {"tg_offset": 0, "drafts": {}, "posted": [], "seen_links": {}, "report": {}}.items():
        st.setdefault(k, v)
    return st


def save_state(st):
    keep = (datetime.now(UTC) - timedelta(days=60)).isoformat()
    st["seen_links"] = {k: v for k, v in st["seen_links"].items() if v >= keep}
    st["posted"] = st["posted"][-90:]
    old = (datetime.now(UTC) - timedelta(days=4)).isoformat()
    st["drafts"] = {k: v for k, v in st["drafts"].items() if v.get("created", "") >= old}
    save_json(STATE_FILE, st)


# ---------------------------------------------------------------------- reading job pages

def clean(text, n=400):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", text).strip()[:n]


MONTHS = "january february march april may june july august september october november december".split()


def parse_date(s):
    """Understands 2027-01-05, 5 January 2027, 5th Jan, 2027, January 5, 2027, 05/01/2027 (day first)."""
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    t = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s.lower()).replace(",", " ")
    t = re.sub(r"\s+", " ", t).strip()
    mon = lambda w: next((i + 1 for i, n in enumerate(MONTHS) if w.startswith(n[:3])), None)
    m = re.search(r"\b(\d{1,2}) ([a-z]{3,9})\.? (\d{4})\b", t)          # 5 january 2027
    if m and mon(m.group(2)):
        try:
            return date(int(m.group(3)), mon(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    m = re.search(r"\b([a-z]{3,9})\.? (\d{1,2}) (\d{4})\b", t)          # january 5 2027
    if m and mon(m.group(1)):
        try:
            return date(int(m.group(3)), mon(m.group(1)), int(m.group(2)))
        except ValueError:
            pass
    m = re.search(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b", t)      # 05/01/2027, day first (Nigeria)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


DEADLINE_RE = re.compile(r"(?i)(?:application\s+)?(?:deadline|closing\s+date|close[sd]?\s+on|apply\s+(?:by|before)|"
                         r"expires?\s+on|end\s+date)\s*[:\-]?\s*(?:is\s+)?([0-9a-z ,./\-]{6,30})")
LOCATION_RE = re.compile(r"(?i)\b(?:job\s+)?location\s*[:\-]\s*([A-Za-z][A-Za-z ,()/&\-]{1,60})")


def json_ld_jobs(page):
    out = []
    for block in re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack += d
            elif isinstance(d, dict):
                t = d.get("@type")
                if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
                    out.append(d)
                for k in ("@graph", "itemListElement", "item"):
                    if k in d:
                        stack.append(d[k])
    return out


def ld_location(d):
    locs = d.get("jobLocation") or []
    locs = locs if isinstance(locs, list) else [locs]
    parts = []
    for l in locs:
        a = (l or {}).get("address") or {}
        if isinstance(a, str):
            parts.append(a)
        else:
            parts.append(", ".join(x for x in [a.get("addressLocality"), a.get("addressRegion")] if x))
    loc = "; ".join(p for p in parts if p)
    if str(d.get("jobLocationType", "")).upper() == "TELECOMMUTE":
        loc = (loc + "; Remote") if loc else "Remote"
    return loc


def parse_job_page(page, url, source):
    """Return one job dict from an advert page (structured data first, page text as fallback)."""
    body = re.sub(r"(?is)<(script|style|nav|footer|header)[^>]*>.*?</\1>", " ", page)
    text = clean(body, 200000)
    lines = [clean(x, 300) for x in re.split(r"(?i)<(?:/?p|/?div|/?li|br\s*/?|/?h\d|/?tr|/?td)[^>]*>|\n", body)]
    lines = [x for x in lines if x]
    lds = json_ld_jobs(page)
    job = {"link": url, "source": source}
    if lds:
        d = lds[0]
        org = d.get("hiringOrganization") or {}
        job.update(title=clean(d.get("title") or "", 140),
                   company=clean(org.get("name") if isinstance(org, dict) else str(org), 100),
                   location=clean(ld_location(d), 100),
                   deadline=parse_date(d.get("validThrough")),
                   posted=parse_date(d.get("datePosted")),
                   type=clean(" ".join(d["employmentType"]) if isinstance(d.get("employmentType"), list)
                              else str(d.get("employmentType") or ""), 40).replace("_", " ").title(),
                   description=clean(d.get("description") or "", 3000))
        job["structured"] = True
    if not job.get("title"):
        m = re.search(r'(?is)<meta[^>]+property="og:title"[^>]+content="([^"]+)"', page) or \
            re.search(r"(?is)<h1[^>]*>(.*?)</h1>", page)
        job["title"] = clean(m.group(1), 140) if m else ""
        job["title"] = re.sub(r"\s*[|\-–]\s*(MyJobMag|Jobberman|Hot ?Nigerian ?Jobs|NGCareers|Jobgurus|Jobnow).*$", "",
                              job["title"], flags=re.I)
    # "CarePoint Hospital Limited Job Recruitment (4 Positions)" -> company + "4 vacancies"
    m = re.match(r"(?i)^(.{3,90}?)\s+(?:job\s+)?(?:recruitment|vacancies|openings|job\s+openings)"
                 r"(?:\s*\(\s*(\d+)\s*positions?\s*\))?(?:\s*\d{4})?\s*$", job.get("title", ""))
    if m and not job.get("company") and not re.search(GENERIC_TITLE, m.group(1)):
        job["company"] = m.group(1).strip()
        job["title"] = f"{m.group(2)} vacancies" if m.group(2) else "Several vacancies"
    if not job.get("company"):
        m = re.search(r"\b(?:at|@)\s+(.{3,80})$", job["title"])
        job["company"] = m.group(1).strip() if m else ""
        if m:
            job["title"] = job["title"][:m.start()].strip(" -,")
    if not job.get("deadline"):
        for m in DEADLINE_RE.finditer(text):
            d = parse_date(m.group(1))
            if d:
                job["deadline"] = d
                break
    if not job.get("location"):
        for line in lines:                                   # one labelled line at a time
            m = LOCATION_RE.search(line)
            if m:
                loc = re.split(r"(?i)\s+(?:application|deadline|closing|salary|job type|employment|experience|"
                               r"qualification|industry|date)\b", m.group(1))[0]
                job["location"] = tidy_location(loc.strip(" ,.-"))
                break
        else:
            job["location"] = ""
    job.setdefault("description", text[:3000])
    job.setdefault("type", "")
    job.setdefault("posted", None)
    return job


def read_rss(url):
    body = fetch_text(url)
    root = ET.fromstring(body.encode("utf-8"))
    out = []
    for it in root.iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        get = lambda n: next((c for c in it if c.tag.split("}")[-1] == n), None)
        link_el = get("link")
        link = (link_el.text or link_el.get("href", "")) if link_el is not None else ""
        title = clean(getattr(get("title"), "text", ""), 200)
        if link and title:
            out.append({"link": link.strip(), "title": title})
    return out


STATIC_FILE = re.compile(r"(?i)\.(png|jpe?g|gif|svg|webp|ico|css|js|json|woff2?|ttf|xml|pdf)$")


def page_urls(page, base):
    """Every address on a page: links in double, single or no quotes, plus addresses hidden in page data
    (some sites, like NGCareers, keep their job list as data and draw it with JavaScript)."""
    raw = re.findall(r"""href\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>"']+))""", page, re.I)
    found = [a or b or c for a, b, c in raw]
    text = page.replace("\\/", "/").replace("\\u002F", "/").replace("\\u002f", "/")
    found += re.findall(r"https?://[^\s\"'<>\\)]+", text)
    found += re.findall(r'"(/[a-z][a-z0-9\-]*/[^"\s<>]{3,})"', text)
    out = []
    for h in found:
        full = urllib.parse.urljoin(base, html.unescape(h.strip())).split("?")[0].split("#")[0].rstrip(".,;")
        if full.startswith("http") and not STATIC_FILE.search(full) and full not in out:
            out.append(full)
    return out


def listing_links(source):
    pattern = re.compile(source["link"])
    links = []
    for url in source["urls"]:
        if not allowed(url):
            raise RuntimeError("robots.txt asks bots not to read this site (respected)")
        page = fetch_text(url)
        for full in page_urls(page, url):
            if pattern.search(full) and full not in links:
                links.append(full)
        time.sleep(REQUEST_PAUSE_SECONDS)
    return links


# ---------------------------------------------------------------------- tidying: places, sectors, scams

STATES = ["Abia", "Adamawa", "Akwa Ibom", "Anambra", "Bauchi", "Bayelsa", "Benue", "Borno", "Cross River", "Delta",
          "Ebonyi", "Edo", "Ekiti", "Enugu", "Gombe", "Imo", "Jigawa", "Kaduna", "Kano", "Katsina", "Kebbi", "Kogi",
          "Kwara", "Lagos", "Nasarawa", "Niger", "Ogun", "Ondo", "Osun", "Oyo", "Plateau", "Rivers", "Sokoto",
          "Taraba", "Yobe", "Zamfara"]
CITIES = {"abuja": "Abuja (FCT)", "fct": "Abuja (FCT)", "port harcourt": "Rivers", "ikeja": "Lagos", "lekki": "Lagos",
          "victoria island": "Lagos", "ikoyi": "Lagos", "yaba": "Lagos", "ibadan": "Oyo", "benin": "Edo",
          "warri": "Delta", "asaba": "Delta", "uyo": "Akwa Ibom", "calabar": "Cross River", "abeokuta": "Ogun",
          "ota": "Ogun", "owerri": "Imo", "jos": "Plateau", "maiduguri": "Borno", "ilorin": "Kwara", "akure": "Ondo",
          "osogbo": "Osun", "ile-ife": "Osun", "onitsha": "Anambra", "awka": "Anambra", "nnewi": "Anambra",
          "aba": "Abia", "umuahia": "Abia", "yola": "Adamawa", "lokoja": "Kogi", "makurdi": "Benue", "minna": "Niger",
          "lafia": "Nasarawa", "damaturu": "Yobe", "jalingo": "Taraba", "dutse": "Jigawa", "birnin kebbi": "Kebbi",
          "gusau": "Zamfara", "yenagoa": "Bayelsa", "abakaliki": "Ebonyi", "ado ekiti": "Ekiti", "ado-ekiti": "Ekiti",
          "zaria": "Kaduna", "nsukka": "Enugu"}


def find_state(location, title=""):
    low = f" {location} {title} ".lower()
    if re.search(r"\b(remote|work from home|hybrid)\b", low):
        return "Remote / Hybrid"
    for city, st in CITIES.items():
        if re.search(rf"\b{re.escape(city)}\b", low):
            return st
    for st in STATES:
        if re.search(rf"\b{st.lower()}\b", low) and not (st == "Niger" and "niger delta" in low):
            return st
    return "Nigeria (various)"


SECTORS = [
    ("Accounting & Finance", r"account|audit|\btax|treasury|finance|financial|payroll|bookkeep|credit analyst|actuar"),
    ("Banking", r"\bbank|teller|relationship manager|loan officer|microfinance"),
    ("IT & Software", r"software|developer|programmer|devops|\bdata (analyst|scien|engineer)|cyber|\bict\b|"
                      r"\bit support|network (admin|engineer)|frontend|backend|full.?stack|product manager"),
    ("Health & Medical", r"nurse|doctor|medical|pharmac|clinic|hospital|laborator|health|physiother|dentist"),
    ("Education & Teaching", r"teacher|lecturer|tutor|school|academic|instructor|principal"),
    ("NGO & Development", r"\bngo\b|humanitarian|programme officer|program officer|\bm&e\b|monitoring and evaluation|"
                          r"foundation|unicef|undp|\bwho\b|save the children|mercy corps|\birc\b"),
    ("Oil, Gas & Energy", r"\boil\b|\bgas\b|petroleum|drilling|energy|solar|power plant|refinery|upstream"),
    ("Engineering & Technical", r"engineer|technician|mechanical|electrical|civil|maintenance|welder|plumb|"
                                r"surveyor|architect|electrician"),
    ("Sales & Marketing", r"sales|marketing|business development|brand|digital market|merchandis|field agent"),
    ("Customer Service", r"customer (service|care|support|experience)|call cent|front desk"),
    ("Admin, HR & Office", r"admin|secretar|receptionist|human resource|\bhr\b|office assistant|personal assistant|"
                           r"executive assistant|recruit(er|ment officer)"),
    ("Logistics & Driving", r"driver|logistic|dispatch|warehouse|supply chain|procurement|purchas|fleet|store ?keeper"),
    ("Hospitality & Food", r"\bchef|\bcook|hotel|restaurant|waiter|steward|kitchen|barista|housekeep"),
    ("Legal", r"lawyer|legal|counsel|solicitor|paralegal|company secretar"),
    ("Media & Creative", r"writer|editor|journalist|graphic|designer|content|video|photograph|media"),
]
GRADUATE = re.compile(r"(?i)graduate trainee|graduate programme|graduate program|internship|\bintern\b|\bnysc\b|"
                      r"entry.level|fresh graduate|trainee")


def find_sector(title, description=""):
    for name, pat in SECTORS:
        if re.search(pat, title, re.I):
            return name
    for name, pat in SECTORS:
        if re.search(pat, description[:600], re.I):
            return name
    return "Other"


FEE_RE = re.compile(r"(?i)(registration|application|processing|training|form|medical|interview|screening|clearance|"
                    r"handling|documentation)\s+fee|pay(ing)?\s+(a|the)?\s*(sum|fee|amount)\s+of|"
                    r"\bsend\s+(money|payment)|non.?refundable|western union|\bbitcoin|\busdt\b")
PERSONAL_MAIL_RE = re.compile(r"(?i)[\w.+-]+@(gmail|yahoo|ymail|hotmail|outlook|aol)\.(com|co\.uk)")
VISA_RE = re.compile(r"(?i)visa sponsorship|travel abroad|work abroad|relocat\w+ (to|abroad)")


def risk_of(job):
    """('high' -> left out entirely, 'check' -> listed with a warning, '' -> fine), reason"""
    txt = f"{job['title']} {job.get('description', '')}"
    if FEE_RE.search(txt):
        return "high", "asks applicants to pay"
    reasons = []
    if PERSONAL_MAIL_RE.search(job.get("description", "")):
        reasons.append("applications go to a personal e-mail address")
    if VISA_RE.search(txt) and not job.get("company"):
        reasons.append("overseas job with no named employer")
    if not job.get("company") and job.get("source") not in TRUSTED_BOARDS:
        reasons.append("no employer named")
    return ("check", "; ".join(reasons)) if reasons else ("", "")


# Big boards that check employers themselves and often hide the name on purpose ("confidential").
TRUSTED_BOARDS = {"Jobberman", "MyJobMag"}


def tidy_location(loc):
    """'Lagos, Lagos; Enugu, Enugu; ...; Adamawa, Ada' -> 'Lagos, Enugu and 5 more states'."""
    if not loc:
        return ""
    places = []
    for part in re.split(r"\s*[;|/]\s*", loc):
        words = []
        for w in [x.strip(" .-") for x in part.split(",") if x.strip(" .-")]:
            lw = w.lower()
            if any(lw == x.lower() or (2 <= len(lw) <= 4 and x.lower().startswith(lw)) for x in words):
                continue                          # repeated ("Lagos, Lagos") or cut-off ("Adamawa, Ada")
            words.append(w)
        if words:
            place = ", ".join(words)
            if place.lower() not in [x.lower() for x in places]:
                places.append(place)
    if len(places) > 3:
        return f"{places[0]}, {places[1]} and {len(places) - 2} more states"
    return "; ".join(places)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def job_id(job):
    return uuid.uuid5(uuid.NAMESPACE_URL, norm(job["title"]) + "|" + norm(job.get("company"))).hex[:12]


# ---------------------------------------------------------------------- collecting

def collect(st):
    jobs = load_json(JOBS_FILE, {})
    for j in jobs.values():                       # bring jobs saved by older versions up to date
        if j.get("source") in TRUSTED_BOARDS and j.get("risk_reason") == "no employer named":
            j["risk"], j["risk_reason"] = "", ""
        if j.get("location"):
            j["location"] = tidy_location(j["location"])
    today = today_lagos()
    report, new_ids = {}, []
    for src in SOURCES:
        name = src["name"]
        rep = {"links": 0, "read": 0, "new": 0, "with_deadline": 0, "structured": 0, "error": ""}
        try:
            if src["type"] == "rss":
                if not allowed(src["url"]):
                    raise RuntimeError("robots.txt asks bots not to read this site (respected)")
                links = [e["link"] for e in read_rss(src["url"])]
            else:
                links = listing_links(src)
            rep["links"] = len(links)
            fresh = [l for l in links if l not in st["seen_links"]][:MAX_NEW_PAGES_PER_SOURCE]
            for link in fresh:
                st["seen_links"][link] = datetime.now(UTC).isoformat()
                if not allowed(link):
                    continue
                try:
                    page = fetch_text(link, tries=1)
                except Exception as e:
                    log(f"    could not open {link}: {e}")
                    continue
                finally:
                    time.sleep(REQUEST_PAUSE_SECONDS)
                rep["read"] += 1
                job = parse_job_page(page, link, name)
                if not job.get("title") or len(job["title"]) < 4:
                    continue
                if re.search(GENERIC_TITLE, job["title"].strip()):
                    if not job.get("company"):
                        continue                     # a round-up post, not a vacancy
                    job["title"] = "Several vacancies"   # e.g. "Job Openings at Dangote"
                rep["structured"] += 1 if job.get("structured") else 0
                rep["with_deadline"] += 1 if job.get("deadline") else 0
                if job.get("deadline") and job["deadline"] < today:
                    continue                                   # already closed
                job["state"] = find_state(job.get("location", ""), job["title"])
                job["sector"] = find_sector(job["title"], job.get("description", ""))
                job["graduate"] = bool(GRADUATE.search(job["title"]))
                if job["sector"] == "Other" and job["graduate"]:
                    job["sector"] = "Graduate & Internship"
                job["risk"], job["risk_reason"] = risk_of(job)
                if job["risk"] == "high":
                    log(f"    left out (possible scam: {job['risk_reason']}): {job['title']}")
                    continue
                jid = job_id(job)
                if jid in jobs:                                 # same job seen on another site
                    old = jobs[jid]
                    if not old.get("deadline") and job.get("deadline"):
                        old["deadline"] = job["deadline"].isoformat()
                    continue
                job.pop("description", None)
                job.pop("structured", None)
                job.update(id=jid, first_seen=today.isoformat(),
                           deadline=job["deadline"].isoformat() if job.get("deadline") else None,
                           posted=job["posted"].isoformat() if job.get("posted") else None)
                jobs[jid] = job
                new_ids.append(jid)
                rep["new"] += 1
        except Exception as e:
            rep["error"] = str(e)[:150]
            log(f"  {name}: problem: {e}")
        report[name] = rep
        log(f"  {name}: {rep}")

    # remove closed and stale jobs
    for jid in list(jobs):
        j = jobs[jid]
        dl = parse_date(j.get("deadline"))
        if (dl and dl < today) or (not dl and (today - parse_date(j["first_seen"])).days > NO_DEADLINE_KEEP_DAYS):
            del jobs[jid]
    save_json(JOBS_FILE, jobs)
    st["report"] = {"date": today.isoformat(), "sources": report, "new": len(new_ids), "open": len(jobs)}
    return jobs, new_ids, report


# ---------------------------------------------------------------------- website

def site_url():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" not in repo:
        return os.environ.get("CAREERS_SITE_URL", "")
    owner, name = repo.split("/", 1)
    return os.environ.get("CAREERS_SITE_URL") or f"https://{owner.lower()}.github.io/{name}/"


def build_site(jobs):
    os.makedirs(DOCS, exist_ok=True)
    public = sorted(jobs.values(), key=lambda j: (j.get("deadline") or "9999", j["title"]))
    save_json(os.path.join(DOCS, "jobs.json"),
              {"updated": datetime.now(LAGOS).strftime("%d %B %Y, %H:%M"), "brand": BRAND, "jobs": [
                  {k: j.get(k) for k in ("id", "title", "company", "location", "state", "sector", "graduate",
                                         "deadline", "first_seen", "source", "link", "risk", "risk_reason", "type")}
                  for j in public]})
    with open(os.path.join(DOCS, "index.html"), "w") as f:
        f.write(SITE_HTML.replace("{{BRAND}}", html.escape(BRAND)).replace("{{SAFETY}}", html.escape(SAFETY_LINE)))
    open(os.path.join(DOCS, ".nojekyll"), "w").close()


SITE_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{BRAND}}: jobs in Nigeria</title>
<meta name="description" content="Open job vacancies across Nigeria, with closing dates and links to apply. Updated daily.">
<style>
:root{--ink:#1E3A2F;--brass:#B8873B;--paper:#F4EFE6;--card:#fff;--muted:#6E6A60;--line:#E3DCCF;--red:#B3261E}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,Arial,sans-serif;
background:var(--paper);color:#222}header{background:var(--ink);color:#fff;padding:22px 16px}
.wrap{max-width:980px;margin:0 auto}h1{margin:0;font-family:Georgia,serif;font-weight:400;font-size:28px}
h1 b{color:#E6C58A;font-weight:400}.sub{opacity:.85;margin-top:4px;font-size:14px}
.safety{background:#FFF4E5;border-left:4px solid var(--brass);padding:10px 12px;margin:14px 0;font-size:14px}
.controls{display:grid;grid-template-columns:2fr 1fr 1fr 1fr;gap:8px;margin:12px 0}
input,select{width:100%;padding:10px;border:1px solid var(--line);border-radius:8px;font-size:15px;background:#fff}
label.chk{display:flex;gap:6px;align-items:center;font-size:14px;color:var(--muted);margin:4px 0 10px}
.count{color:var(--muted);font-size:14px;margin:6px 0 10px}
.job{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin:10px 0;
display:flex;gap:12px;justify-content:space-between;align-items:flex-start}
.job h3{margin:0 0 4px;font-size:17px;color:var(--ink)}.meta{font-size:14px;color:var(--muted)}
.tags{margin-top:6px}.tag{display:inline-block;font-size:12px;padding:2px 8px;border-radius:99px;background:#EEE7DA;
color:#5a4a2a;margin:2px 4px 0 0}.warn{background:#FDECEA;color:var(--red)}
.dl{white-space:nowrap;text-align:right;font-size:13px;color:var(--muted)}.dl b{display:block;font-size:15px;color:var(--ink)}
.soon b{color:var(--red)}a.apply{display:inline-block;margin-top:8px;background:var(--ink);color:#fff;
text-decoration:none;padding:8px 12px;border-radius:8px;font-size:14px}footer{color:var(--muted);font-size:13px;
padding:24px 0 40px}@media(max-width:700px){.controls{grid-template-columns:1fr 1fr}.controls input{grid-column:1/3}
.job{flex-direction:column}.dl{text-align:left}}
</style></head><body>
<header><div class="wrap"><h1>{{BRAND}}</h1>
<div class="sub">Open job vacancies across Nigeria, with closing dates. Updated daily. <span id="upd"></span></div></div></header>
<main class="wrap" style="padding:0 16px">
<div class="safety"><b>Stay safe:</b> {{SAFETY}} Jobs marked “check carefully” had warning signs.</div>
<div class="controls">
<input id="q" placeholder="Search job title or company, e.g. accountant">
<select id="state"><option value="">All states</option></select>
<select id="sector"><option value="">All sectors</option></select>
<select id="sort"><option value="deadline">Closing soonest</option><option value="new">Newest first</option></select>
</div>
<label class="chk"><input type="checkbox" id="grad" style="width:auto"> Graduate, internship and NYSC roles only</label>
<label class="chk"><input type="checkbox" id="safe" style="width:auto" checked> Hide jobs with warning signs</label>
<div class="count" id="count"></div><div id="list"></div>
<footer>Listings are collected from public Nigerian job sites and link to the original advert. Always confirm details
on the employer's own page before applying. {{BRAND}} is not the employer and does not charge anyone.</footer>
</main>
<script>
let JOBS=[];const $=id=>document.getElementById(id);
const fmt=d=>d?new Date(d+"T00:00:00").toLocaleDateString("en-GB",{day:"numeric",month:"short",year:"numeric"}):"";
function daysLeft(d){if(!d)return null;const t=new Date();t.setHours(0,0,0,0);return Math.round((new Date(d+"T00:00:00")-t)/864e5)}
function esc(s){return (s||"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]))}
function render(){const q=$("q").value.toLowerCase().trim(),st=$("state").value,se=$("sector").value;
let rows=JOBS.filter(j=>(!q||(j.title+" "+(j.company||"")).toLowerCase().includes(q))&&(!st||j.state===st)&&
(!se||j.sector===se)&&(!$("grad").checked||j.graduate)&&(!$("safe").checked||!j.risk));
rows.sort($("sort").value==="new"?(a,b)=>b.first_seen.localeCompare(a.first_seen):
(a,b)=>(a.deadline||"9999").localeCompare(b.deadline||"9999"));
$("count").textContent=rows.length+" open job"+(rows.length===1?"":"s");
$("list").innerHTML=rows.slice(0,600).map(j=>{const n=daysLeft(j.deadline);
const dl=j.deadline?`<div class="dl ${n<=3?"soon":""}"><b>${n===0?"Closes today":n+" day"+(n===1?"":"s")+" left"}</b>Closes ${fmt(j.deadline)}</div>`:
`<div class="dl"><b>Deadline not stated</b>Added ${fmt(j.first_seen)}</div>`;
return `<div class="job"><div><h3>${esc(j.title)}</h3><div class="meta">${esc(j.company||"Employer not named")} · ${esc(j.location||j.state)}</div>
<div class="tags"><span class="tag">${esc(j.sector)}</span><span class="tag">${esc(j.state)}</span>${j.graduate?'<span class="tag">Graduate / entry level</span>':""}
${j.risk?`<span class="tag warn">Check carefully: ${esc(j.risk_reason)}</span>`:""}</div>
<a class="apply" href="${esc(j.link)}" target="_blank" rel="noopener nofollow">View and apply on ${esc(j.source)}</a></div>${dl}</div>`}).join("")}
fetch("jobs.json",{cache:"no-store"}).then(r=>r.json()).then(d=>{JOBS=d.jobs;$("upd").textContent="Last updated "+d.updated+".";
[...new Set(JOBS.map(j=>j.state))].sort().forEach(s=>$("state").add(new Option(s,s)));
[...new Set(JOBS.map(j=>j.sector))].sort().forEach(s=>$("sector").add(new Option(s,s)));render()});
["q","state","sector","sort","grad","safe"].forEach(id=>$(id).addEventListener("input",render));
</script></body></html>"""


# ---------------------------------------------------------------------- the daily post

INTROS = ["Fresh job openings across Nigeria today, {d}.",
          "New vacancies worth a look this {wd}.",
          "Here are some of today's new jobs in Nigeria, {d}.",
          "Hiring now in Nigeria: a selection of new roles for {d}."]


def pick_for_post(jobs, new_ids, st=None):
    """Up to POST_TOP_N jobs: new today, plus any from the last 3 days not yet offered in a post.
    Mixed across job sites (round-robin) and sectors, soonest closing first within each site."""
    today = today_lagos()
    offered = (st or {}).get("offered", {})
    recent = {jid for jid, j in jobs.items() if (j.get("first_seen") or "") >= (today - timedelta(days=3)).isoformat()}
    pool = []
    for jid in list(dict.fromkeys(list(new_ids) + sorted(recent))):
        j = jobs.get(jid)
        if not j or jid in offered:
            continue
        if j.get("risk") and not (j.get("source") in TRUSTED_BOARDS and j.get("risk_reason") == "no employer named"):
            continue
        dl = parse_date(j.get("deadline"))
        if dl and (dl - today).days < MIN_DAYS_LEFT_FOR_POST:
            continue
        pool.append(j)
    by_source = {}
    for j in sorted(pool, key=lambda j: (j.get("deadline") is None, j.get("deadline") or "", j["title"])):
        by_source.setdefault(j["source"], []).append(j)
    order = sorted(by_source, key=lambda s: -len(by_source[s]))
    cap = max(2, -(-POST_TOP_N // max(1, len(order))) + 1)          # no single site dominates the post
    picks, used_sectors, count = [], {}, {s: 0 for s in order}
    while len(picks) < POST_TOP_N and any(by_source[s] and count[s] < cap for s in order):
        for src in order:
            if len(picks) >= POST_TOP_N or not by_source[src] or count[src] >= cap:
                continue
            lst = by_source[src]                 # prefer a sector not yet in the post
            k = min(range(len(lst)), key=lambda i: (used_sectors.get(lst[i]["sector"], 0), lst[i]["sector"] == "Other", i))
            j = lst.pop(k); picks.append(j); count[src] += 1
            used_sectors[j["sector"]] = used_sectors.get(j["sector"], 0) + 1
    return picks


def short_date(iso):
    d = parse_date(iso)
    return f"{d.day} {d:%b}" if d else ""


def build_post(picks, new_count, open_count, n=None):
    n = len(picks) if n is None else n
    today = datetime.now(LAGOS)
    intro = INTROS[today.toordinal() % len(INTROS)].format(d=f"{today.day} {today:%B}", wd=f"{today:%A}")
    lines = [intro, ""]
    for i, j in enumerate(picks[:n], 1):
        where = tidy_location(j.get("location")) or j["state"]
        title = re.sub(r"(?i)\s+job$", "", j["title"]).strip()
        who = f", {j['company']}" if j.get("company") else (", employer confidential" if j.get("source") in TRUSTED_BOARDS else "")
        closes = f"Closes {short_date(j['deadline'])}." if j.get("deadline") else "Deadline not stated."
        lines.append(f"{i}. {title}{who} ({where}). {closes}")
        if INCLUDE_LINKS_IN_POST:
            lines.append(j["link"])
        lines.append("")
    url = site_url()
    lines.append(f"{new_count} new roles were added today. See all {open_count} open jobs by state and sector, "
                 f"with closing dates{': ' + url if url else '.'}")
    lines += ["", SAFETY_LINE, "", HASHTAGS]
    return "\n".join(lines)


def fit_post(picks, new_count, open_count, limit=2900):
    n = len(picks)
    while n > 3:
        text = build_post(picks, new_count, open_count, n)
        if len(text) <= limit:
            return text, n
        n -= 1
    return build_post(picks, new_count, open_count, n), n


def make_card(new_count, open_count, sectors, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties
    f = lambda n: FontProperties(fname=os.path.join(FONT_DIR, n)) if os.path.exists(os.path.join(FONT_DIR, n)) else None
    serif, sans, sans_b = f("DMSerifDisplay-Regular.ttf"), f("Lato-Regular.ttf"), f("Lato-Bold.ttf")
    bg, ink, acc, muted = "#F4EFE6", "#1E3A2F", "#B8873B", "#6E6A60"
    day = datetime.now(LAGOS)
    fig = plt.figure(figsize=(10.8, 10.8), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    fig.patch.set_facecolor(bg)
    t = lambda x, y, s, size, fp, c, **kw: ax.text(x, y, s, fontsize=size, fontproperties=fp, color=c, **kw)
    t(0.08, 0.915, BRAND, 22, serif, ink, va="center")
    t(0.92, 0.915, f"JOBS IN NIGERIA  ·  {day.day} {day:%b %Y}".upper(), 12, sans_b, muted, va="center", ha="right")
    ax.plot([0.08, 0.92], [0.875, 0.875], color=ink, lw=1.2)
    t(0.08, 0.60, f"{new_count}", 150, serif, ink, va="bottom")
    t(0.08, 0.545, "new vacancies today", 30, sans, ink, va="center")
    t(0.08, 0.49, f"{open_count} open jobs on the full list, with closing dates", 17, sans, muted, va="center")
    y = 0.39
    top = sorted(sectors.items(), key=lambda kv: (kv[0] == "Other", -kv[1]))[:4]
    biggest = max([v for _, v in top] or [1])
    for name, v in top:
        t(0.08, y, name, 17, sans_b, ink, va="center")
        ax.add_patch(plt.Rectangle((0.50, y - 0.012), 0.36 * v / biggest, 0.024, color=acc, lw=0))
        t(0.88, y, str(v), 16, sans_b, ink, va="center", ha="right")
        y -= 0.06
    ax.plot([0.08, 0.92], [0.12, 0.12], color=ink, lw=0.8, alpha=0.4)
    t(0.08, 0.08, "Apply only through official links. Never pay for a job.", 15, sans, muted, va="center")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fig.savefig(path, facecolor=bg)
    plt.close(fig)


# ---------------------------------------------------------------------- e-mail

def send_email(subject, html_body, image_path=None):
    user, pwd = os.environ.get("EMAIL_ADDRESS"), os.environ.get("EMAIL_APP_PASSWORD")
    to = [a.strip() for a in (os.environ.get("EMAIL_TO") or user or "").split(",") if a.strip()]
    if not (user and pwd and to):
        log("  (E-mail not set up: EMAIL_ADDRESS / EMAIL_APP_PASSWORD missing)")
        return None
    msg = MIMEMultipart("related")
    msg["Subject"], msg["From"] = subject, formataddr((BRAND, user))
    msg["To"] = user if (EMAIL_BCC and len(to) > 1) else ", ".join(to)
    msg.attach(MIMEText(html_body, "html", "utf-8"))
    if image_path and os.path.exists(image_path):
        with open(image_path, "rb") as f:
            img = MIMEImage(f.read(), "png")
        img.add_header("Content-ID", "<card>")
        img.add_header("Content-Disposition", "inline", filename="jobs.png")
        msg.attach(img)
    host, port = os.environ.get("SMTP_HOST", "smtp.gmail.com"), int(os.environ.get("SMTP_PORT", "465"))
    try:
        with smtplib.SMTP_SSL(host, port, timeout=30) as smtp:
            smtp.login(user, pwd)
            smtp.sendmail(user, to, msg.as_string())
        return f"sent to {len(to)} address{'es' if len(to) > 1 else ''}"
    except Exception as e:
        log(f"  E-mail error: {type(e).__name__}: {e}")
        return f"failed ({type(e).__name__}: {str(e)[:120]})"


def email_digest(jobs, new_ids, image_path, draft_waiting):
    """Every new job, grouped by sector, with links and closing dates."""
    today = today_lagos()
    new = [jobs[j] for j in new_ids if j in jobs]
    good = [j for j in new if not j.get("risk")]
    flagged = [j for j in new if j.get("risk")]
    esc = lambda x: html.escape(x or "")

    def row(j):
        dl = parse_date(j.get("deadline"))
        if dl:
            left = (dl - today).days
            when = f"Closes {dl.day} {dl:%b %Y} ({'today' if left == 0 else f'{left} day' + ('s' if left != 1 else '') + ' left'})"
            colour = "#B3261E" if left <= 3 else "#1E3A2F"
        else:
            when, colour = "Deadline not stated", "#6E6A60"
        extra = f"<br><span style='color:#B3261E'>Check carefully: {esc(j.get('risk_reason'))}</span>" if j.get("risk") else ""
        return (f"<tr><td style='padding:10px 0;border-bottom:1px solid #E3DCCF'>"
                f"<a href='{esc(j['link'])}' style='color:#1E3A2F;font-weight:bold;font-size:15px;text-decoration:none'>"
                f"{esc(j['title'])}</a><br><span style='color:#555'>{esc(j.get('company') or 'Employer not named')}"
                f" · {esc(j.get('location') or j['state'])}</span><br>"
                f"<span style='color:{colour};font-size:13px'>{when}</span> · "
                f"<a href='{esc(j['link'])}' style='color:#B8873B;font-size:13px'>View and apply on {esc(j['source'])}</a>"
                f"{extra}</td></tr>")

    groups = {}
    for j in sorted(good, key=lambda j: (j.get("deadline") or "9999", j["title"])):
        groups.setdefault(j["sector"], []).append(j)
    order = sorted(groups, key=lambda s: (s == "Other", -len(groups[s]), s))
    url = site_url()
    parts = [f"<div style='font-family:Arial,Helvetica,sans-serif;max-width:640px;margin:auto;color:#222'>",
             f"<div style='background:#1E3A2F;color:#fff;padding:18px 20px'><div style='font-family:Georgia,serif;"
             f"font-size:22px'>{esc(BRAND)}</div><div style='opacity:.85;font-size:13px'>Jobs in Nigeria · "
             f"{today.day} {today:%B %Y}</div></div><div style='padding:16px 20px'>",
             f"<p style='font-size:15px'><b>{len(new)} new jobs</b> today · {len(jobs)} open on the full list"
             + (f" (<a href='{esc(url)}' style='color:#B8873B'>open the website</a>)" if url else "") + ".</p>"]
    if draft_waiting:
        parts.append("<p style='background:#FFF4E5;padding:8px 10px;border-left:3px solid #B8873B;font-size:13px'>"
                     "Today's social media post is waiting for your approval in Telegram.</p>")
    if image_path and os.path.exists(image_path):
        parts.append("<img src='cid:card' width='600' style='max-width:100%;border:1px solid #E3DCCF' alt=''>")
    for sec in order:
        parts.append(f"<h3 style='color:#1E3A2F;border-bottom:2px solid #B8873B;padding-bottom:4px;margin-top:22px'>"
                     f"{esc(sec)} ({len(groups[sec])})</h3><table width='100%' cellspacing='0'>"
                     + "".join(row(j) for j in groups[sec]) + "</table>")
    if flagged:
        parts.append(f"<h3 style='color:#B3261E;margin-top:22px'>Check carefully ({len(flagged)})</h3>"
                     "<p style='font-size:13px;color:#555'>These adverts showed warning signs. They are not in social "
                     "posts.</p><table width='100%' cellspacing='0'>" + "".join(row(j) for j in flagged) + "</table>")
    parts.append(f"<p style='font-size:12px;color:#6E6A60;margin-top:24px'>{esc(SAFETY_LINE)} Listings link to the "
                 f"original adverts on public Nigerian job sites.</p></div></div>")
    subject = f"{BRAND}: {len(new)} new jobs in Nigeria, {today.day} {today:%b}"
    return send_email(subject, "".join(parts), image_path)


# ---------------------------------------------------------------------- Telegram

def tg(method, **params):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN missing")
    files = params.pop("_files", None)
    url = f"https://api.telegram.org/bot{token}/{method}"
    for k, v in list(params.items()):
        if isinstance(v, (dict, list)):
            params[k] = json.dumps(v)
    if files:
        body, ctype = multipart(params, files)
        status, r = http("POST", url, data=body, headers={"Content-Type": ctype}, timeout=60)
    else:
        status, r = http("POST", url, data=params, timeout=60)
    if status != 200 or not (isinstance(r, dict) and r.get("ok")):
        raise RuntimeError(f"Telegram {method} failed: {status} {str(r)[:200]}")
    return r["result"]


def tg_text(text, **kw):
    chat = os.environ["TELEGRAM_CHAT_ID"]
    chunks = [text[i:i + 3900] for i in range(0, len(text), 3900)] or [""]
    res = None
    for i, c in enumerate(chunks):
        res = tg("sendMessage", chat_id=chat, text=c, disable_web_page_preview="true", **(kw if i == len(chunks) - 1 else {}))
    return res


def facebook_ready():
    return bool(os.environ.get("CAREERS_FB_PAGE_ID") and os.environ.get("CAREERS_FB_PAGE_TOKEN"))


def buttons(did):
    if not facebook_ready():                         # LinkedIn Page only, until Facebook is added
        return {"inline_keyboard": [[{"text": "✅ Post to LinkedIn Page", "callback_data": f"post:{did}:li"}],
                                    [{"text": "❌ Skip", "callback_data": f"skip:{did}"}]]}
    return {"inline_keyboard": [
        [{"text": "✅ Post to both", "callback_data": f"post:{did}:both"}],
        [{"text": "LinkedIn Page only", "callback_data": f"post:{did}:li"},
         {"text": "Facebook Page only", "callback_data": f"post:{did}:fb"}],
        [{"text": "❌ Skip", "callback_data": f"skip:{did}"}]]}


def report_lines(report):
    out = []
    for name, r in report.items():
        if r.get("error"):
            out.append(f"- {name}: ⚠️ {r['error']}")
        else:
            dl = f"{round(100 * r['with_deadline'] / r['read'])}% with deadline" if r["read"] else "nothing new to read"
            out.append(f"- {name}: {r['new']} new ({r['links']} links, {r['read']} read, {dl})")
    return out


def send_draft(st, d):
    ids = []
    if d.get("image") and os.path.exists(d["image"]):
        with open(d["image"], "rb") as f:
            m = tg("sendPhoto", chat_id=os.environ["TELEGRAM_CHAT_ID"], caption=f"Image for draft {d['id']}",
                   _files={"photo": ("card.png", f.read(), "image/png")})
        ids.append(m["message_id"])
    head = (f"📝 DRAFT {d['id']} ({BRAND}), not posted yet.\n"
            f"Tap a button to publish, or REPLY to this message with corrected text to replace it.\n"
            f"Expires in {DRAFT_EXPIRY_HOURS}h. I respond instantly for {APPROVAL_WAIT_MINUTES} minutes, then taps "
            f"are checked every 30 minutes.\n──────────\n")
    extra = "\n──────────\n\n📊 Today's collection:\n" + "\n".join(report_lines(d.get("report", {})))
    if d.get("flagged"):
        extra += f"\n\n⚠️ {d['flagged']} job(s) had warning signs: kept off the post, marked on the website."
    if d.get("email"):
        extra += f"\n📧 Jobs e-mail: {d['email']}"
    extra += f"\n\n🌐 Full list: {site_url() or '(website address appears after GitHub Pages is switched on)'}"
    msg = tg_text(head + d["post"] + extra, reply_markup=buttons(d["id"]))
    ids.append(msg["message_id"])
    d["tg_message_ids"] = ids


def backup_draft(d):
    os.makedirs(DRAFT_DIR, exist_ok=True)
    save_json(os.path.join(DRAFT_DIR, f"{d['id']}.json"), d)


def find_draft(st, did):
    if did in st["drafts"]:
        return st["drafts"][did]
    path = os.path.join(DRAFT_DIR, f"{did}.json")
    if re.fullmatch(r"[\w-]+", did or "") and os.path.exists(path):
        d = load_json(path, None)
        if d:
            st["drafts"][did] = d
            log(f"  draft {did} restored from backup")
            return d
    return None


# ---------------------------------------------------------------------- posting

def post_facebook(text, image_path):
    page, token = os.environ.get("CAREERS_FB_PAGE_ID"), os.environ.get("CAREERS_FB_PAGE_TOKEN")
    if not (page and token):
        raise RuntimeError("Facebook Page not set up (CAREERS_FB_PAGE_ID / CAREERS_FB_PAGE_TOKEN missing)")
    base = f"https://graph.facebook.com/{FACEBOOK_GRAPH_VERSION}/{page}"
    if image_path and os.path.exists(image_path):
        with open(image_path, "rb") as f:
            body, ctype = multipart({"caption": text, "access_token": token},
                                    {"source": ("card.png", f.read(), "image/png")})
        status, r = http("POST", base + "/photos", data=body, headers={"Content-Type": ctype}, timeout=90)
    else:
        status, r = http("POST", base + "/feed", data={"message": text, "access_token": token})
    if status != 200 or "error" in (r if isinstance(r, dict) else {}):
        err = (r.get("error") or {}).get("message", "") if isinstance(r, dict) else str(r)
        hint = " (token expired or cancelled: make a new Page token, guide Part 3)" if "token" in err.lower() else ""
        raise RuntimeError(f"Facebook post failed ({status}): {err[:200]}{hint}")
    pid = r.get("post_id") or r.get("id", "")
    return f"https://www.facebook.com/{pid}" if pid else "posted"


def image_public_url(image_path):
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not (repo and image_path):
        return ""
    return f"https://raw.githubusercontent.com/{repo}/main/{image_path.replace(os.sep, '/')}"


LITTLE_RESERVED = set("\\|{}@[]()<>#*_~")


def linkedin_little_text(text):
    """LinkedIn's 'little Text Format': brackets, # and similar must be escaped, or LinkedIn cuts the post
    off at the first one. Hashtags become real, clickable hashtags."""
    out, i = [], 0
    while i < len(text):
        m = re.match(r"#([A-Za-z][A-Za-z0-9_]*)", text[i:])
        if m and (i == 0 or not text[i - 1].isalnum()):
            out.append("{hashtag|\\#|" + m.group(1) + "}")
            i += len(m.group(0))
            continue
        ch = text[i]
        out.append("\\" + ch if ch in LITTLE_RESERVED else ch)
        i += 1
    return "".join(out)


def post_linkedin_via_make(text, image_path, did):
    hook = os.environ.get("MAKE_WEBHOOK_URL")
    if not hook:
        raise RuntimeError("LinkedIn Page not set up (MAKE_WEBHOOK_URL missing, guide Part 5)")
    status, r = http("POST", hook, json_body={"text": linkedin_little_text(text), "image_url": image_public_url(image_path),
                                              "draft_id": did, "brand": BRAND}, timeout=60)
    if status >= 400:
        raise RuntimeError(f"Make.com refused the post ({status}): {str(r)[:200]}. Is the scenario switched ON?")
    if isinstance(r, dict) and (r.get("url") or r.get("id")):
        return r.get("url") or f"posted (LinkedIn id {r['id']})"
    return "sent to Make.com, which posts it to the LinkedIn Page within a minute"


def handle_button(st, data):
    parts = data.split(":")
    d = find_draft(st, parts[1]) if len(parts) > 1 else None
    if not d:
        tg_text(f"I can't find draft {parts[1] if len(parts) > 1 else '?'} (it may have expired). Nothing was posted. "
                "Send /draft for a fresh one.")
        return
    if d["status"] != "pending":
        tg_text(f"Draft {d['id']} is already {d['status']}.")
        return
    if datetime.now(UTC) - datetime.fromisoformat(d["created"]) > timedelta(hours=DRAFT_EXPIRY_HOURS):
        d["status"] = "expired"
        backup_draft(d)
        tg_text(f"Draft {d['id']} has expired. Send /draft for a fresh one.")
        return
    if parts[0] == "skip":
        d["status"] = "skipped"
        backup_draft(d)
        tg_text(f"❌ Draft {d['id']} skipped. Nothing was posted. (The website still lists every job.)")
        return
    where = parts[2] if len(parts) > 2 else "both"
    results = []
    for name, key, fn in [("LinkedIn Page", "li", lambda: post_linkedin_via_make(d["post"], d.get("image"), d["id"])),
                          ("Facebook Page", "fb", lambda: post_facebook(d["post"], d.get("image")))]:
        if where not in ("both", key):
            continue
        if key == "fb" and where == "both" and not facebook_ready():
            continue                                     # Facebook not added yet: nothing to report
        try:
            results.append(f"✅ {name}: {fn()}")
        except Exception as e:
            results.append(f"⚠️ {name}: {e}")
    ok = any(r.startswith("✅") for r in results)
    d["status"] = "posted" if ok else "pending"
    if ok:
        st["posted"].append({"id": d["id"], "when": datetime.now(UTC).isoformat(), "results": results})
    backup_draft(d)
    tg_text(f"Draft {d['id']}:\n" + "\n".join(results)
            + ("" if ok else "\n\nNothing was posted. Fix the problem above, then tap the button again."))


def process_update(st, u):
    chat = str(os.environ.get("TELEGRAM_CHAT_ID", ""))
    if "callback_query" in u:
        cq = u["callback_query"]
        if str(cq["from"]["id"]) != chat:
            log(f"  ignored a tap from Telegram id {cq['from']['id']} (TELEGRAM_CHAT_ID is {chat})")
            return
        try:
            tg("answerCallbackQuery", callback_query_id=cq["id"], text="Received")
        except Exception:
            pass
        handle_button(st, cq.get("data", ""))
        return
    m = u.get("message")
    if not m or str(m.get("chat", {}).get("id")) != chat:
        if m:
            log(f"  ignored a message from chat {m.get('chat', {}).get('id')}")
        return
    text = (m.get("text") or "").strip()
    if text.lower().startswith("/draft"):
        st["want_draft"] = True
        tg_text("👍 Collecting today's jobs now. The draft arrives in a few minutes.")
        return
    if text.lower().startswith("/status"):
        r = st.get("report") or {}
        tg_text(f"📊 {BRAND}\nLast collection: {r.get('date', 'never')}\nNew that day: {r.get('new', 0)} · "
                f"Open on the website: {r.get('open', 0)}\n" + "\n".join(report_lines(r.get("sources", {})))
                + f"\n\n🌐 {site_url()}")
        return
    rep = m.get("reply_to_message")
    if rep and text:
        cands = list(st["drafts"].values())
        if os.path.isdir(DRAFT_DIR):
            cands += [find_draft(st, n[:-5]) for n in sorted(os.listdir(DRAFT_DIR), reverse=True)[:20]
                      if n.endswith(".json")]
        d = next((c for c in cands if c and rep["message_id"] in c.get("tg_message_ids", [])
                  and c["status"] == "pending"), None)
        if d:
            d["post"] = text
            backup_draft(d)
            tg_text(f"✏️ Draft {d['id']} updated with your text. Here it is again:")
            send_draft(st, d)
        else:
            tg_text("That draft has already been posted, skipped or expired.")


# ---------------------------------------------------------------------- modes

def run_daily():
    st = load_state()
    log(f"Collecting jobs for {today_lagos()}…")
    jobs, new_ids, report = collect(st)
    build_site(jobs)
    log(f"{len(new_ids)} new jobs, {len(jobs)} open on the website")
    picks = pick_for_post(jobs, new_ids, st)
    if len(picks) < 3:
        mail = email_digest(jobs, new_ids, None, False) if (SEND_EMAIL_DIGEST and new_ids) else None
        tg_text(f"📰 {BRAND}: only {len(picks)} new jobs suitable for a post today, so no draft. The website still "
                f"has {len(jobs)} open jobs." + (f"\n📧 Jobs e-mail: {mail}" if mail else "") + "\n\n"
                + "\n".join(report_lines(report)))
        save_state(st)
        return
    post, n = fit_post(picks, len(new_ids), len(jobs))
    did = datetime.now(UTC).strftime("%m%d%H%M")
    sectors = {}
    for jid in new_ids:
        if jid in jobs:
            sectors[jobs[jid]["sector"]] = sectors.get(jobs[jid]["sector"], 0) + 1
    img = os.path.join(CARD_DIR, f"{did}.png")
    try:
        make_card(len(new_ids), len(jobs), sectors, img)
    except Exception as e:
        log(f"card failed: {e}")
        img = None
    d = {"id": did, "post": post, "image": img, "created": datetime.now(UTC).isoformat(), "status": "pending",
         "report": report, "flagged": sum(1 for j in new_ids if jobs.get(j, {}).get("risk")),
         "jobs": [j["id"] for j in picks[:n]]}
    if SEND_EMAIL_DIGEST:
        d["email"] = email_digest(jobs, new_ids, img, True)
    st["drafts"][did] = d
    off = st.setdefault("offered", {})
    for j in picks[:n]:
        off[j["id"]] = today_lagos().isoformat()
    for k in [k for k, v in off.items() if v < (today_lagos() - timedelta(days=45)).isoformat()]:
        off.pop(k)
    send_draft(st, d)
    backup_draft(d)
    st["wait_for"] = did
    save_state(st)
    log(f"Draft {did} sent.")


def run_poll():
    st = load_state()
    updates = tg("getUpdates", offset=st.get("tg_offset", 0), timeout=0, allowed_updates=["message", "callback_query"])
    for u in updates:
        st["tg_offset"] = u["update_id"] + 1
        log(f"  update {u['update_id']}: {'button tap' if 'callback_query' in u else 'message'}")
        process_update(st, u)
        save_state(st)
    for d in st["drafts"].values():
        if d["status"] == "pending" and datetime.now(UTC) - datetime.fromisoformat(d["created"]) \
                > timedelta(hours=DRAFT_EXPIRY_HOURS):
            d["status"] = "expired"
            backup_draft(d)
    save_state(st)
    if st.pop("want_draft", None):
        save_state(st)
        run_daily()
    log(f"Poll done ({len(updates)} updates).")


def run_wait():
    st = load_state()
    did = st.pop("wait_for", None)
    save_state(st)
    if not did:
        return
    deadline = time.time() + APPROVAL_WAIT_MINUTES * 60
    while time.time() < deadline and st["drafts"].get(did, {}).get("status") == "pending":
        try:
            updates = tg("getUpdates", offset=st.get("tg_offset", 0), timeout=25,
                         allowed_updates=["message", "callback_query"])
        except Exception as e:
            log(f"waiting stopped: {e}")
            break
        for u in updates:
            st["tg_offset"] = u["update_id"] + 1
            process_update(st, u)
            save_state(st)
    save_state(st)


def diagnose(src):
    """Short summary of the kinds of links on a listing page, so the link pattern can be fixed."""
    try:
        page = fetch_text(src["urls"][0], tries=1)
    except Exception as e:
        return f"(page could not be opened: {e})"
    shapes = {}
    host = urllib.parse.urlsplit(src["urls"][0]).netloc.replace("www.", "")
    for full in page_urls(page, src["urls"][0]):
        parts = urllib.parse.urlsplit(full)
        if host not in parts.netloc:
            continue
        segs = [re.sub(r"\d+", "N", x) if re.search(r"\d", x) and len(x) < 12 else ("*" if len(x) > 12 else x)
                for x in parts.path.strip("/").split("/")]
        key = parts.netloc + "/" + "/".join(segs)
        shapes.setdefault(key, [0, full])[0] += 1
    top = sorted(shapes.items(), key=lambda kv: (-(kv[0].count("/") >= 2 and kv[1][0] >= 3), -kv[1][0]))[:5]
    return f"page {len(page) // 1000}kB; link types: " + "; ".join(f"{n}× {ex}" for _, (n, ex) in top)


def run_test():
    st = load_state()
    lines = [f"🔔 {BRAND} test (nothing will be posted)"]
    for src in SOURCES:
        try:
            if src["type"] == "rss":
                links = [e["link"] for e in read_rss(src["url"])]
            else:
                links = listing_links(src)
            sample = []
            for link in links[:3]:
                if allowed(link):
                    try:
                        sample.append(parse_job_page(fetch_text(link, tries=1), link, src["name"]))
                    except Exception:
                        pass
                    time.sleep(REQUEST_PAUSE_SECONDS)
            ok_dl = sum(1 for j in sample if j.get("deadline"))
            generic = sum(1 for j in sample if re.search(GENERIC_TITLE, (j.get("title") or "").strip())
                          and not j.get("company"))
            ex = f' e.g. "{sample[0]["title"][:50]}"' if sample else ""
            good = links and generic < len(sample)
            lines.append(f"{'✅' if good else '⚠️'} {src['name']}: {len(links)} job links, "
                         f"{ok_dl}/{len(sample)} samples with a deadline{ex}")
            if not good and src["type"] == "listing":
                lines.append("   " + diagnose(src))
        except Exception as e:
            lines.append(f"⚠️ {src['name']}: {str(e)[:120]}")
    page, token = os.environ.get("CAREERS_FB_PAGE_ID"), os.environ.get("CAREERS_FB_PAGE_TOKEN")
    if page and token:
        s, r = http("GET", f"https://graph.facebook.com/{FACEBOOK_GRAPH_VERSION}/{page}?fields=name&access_token={token}")
        lines.append(f"Facebook Page: ✅ connected to '{r.get('name')}'" if s == 200 and isinstance(r, dict) and
                     r.get("name") else f"Facebook Page: ⚠️ {str(r)[:150]}")
    else:
        lines.append("Facebook Page: not added yet (optional, see the guide's appendix)")
    lines.append("LinkedIn Page (Make.com): " + ("✅ webhook address saved (send a real post to test it)"
                                                if os.environ.get("MAKE_WEBHOOK_URL") else "not set up yet"))
    if os.environ.get("EMAIL_ADDRESS") and os.environ.get("EMAIL_APP_PASSWORD"):
        res = send_email(f"{BRAND}: test e-mail", f"<p>This is a test from {html.escape(BRAND)}. "
                         "If you can read it, the daily jobs e-mail is set up.</p>")
        lines.append(f"E-mail: {'✅ ' if res and res.startswith('sent') else '⚠️ '}{res}")
    else:
        lines.append("E-mail: not set up yet (optional)")
    lines.append(f"Website: {site_url() or 'not known yet'}")
    tg_text("\n".join(lines))
    log("\n".join(lines))
    save_state(st)


def run_makesample():
    """Send one sample to Make.com so it can learn the fields. Only do this while Make is 'waiting for data'."""
    hook = os.environ.get("MAKE_WEBHOOK_URL")
    if not hook:
        raise SystemExit("MAKE_WEBHOOK_URL secret is missing")
    sample = {"text": f"Sample post from {BRAND}. (Setting up Make.com: this is not published.)",
              "image_url": "https://raw.githubusercontent.com/" + os.environ.get("GITHUB_REPOSITORY", "") +
                           "/main/docs/cards/sample.png", "draft_id": "sample", "brand": BRAND}
    status, r = http("POST", hook, json_body=sample, timeout=30)
    log(f"Make.com answered {status}: {str(r)[:200]}")
    try:
        tg_text(f"🧪 Sample sent to Make.com (answer {status}). Go back to Make and continue the guide.")
    except Exception:
        pass


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "test"
    {"daily": run_daily, "poll": run_poll, "wait": run_wait, "test": run_test, "makesample": run_makesample}[mode]()
