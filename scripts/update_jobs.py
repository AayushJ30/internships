#!/usr/bin/env python3
"""Daily job refresh. No AI anywhere: plain downloads and keyword rules.

Where jobs come from
  1. Simplify's public Summer internship list (GitHub, updated daily)
  2. vanshb03's public Summer internship list (GitHub, updated daily)
  3. Company job boards directly: every Greenhouse, Lever, Ashby and Workday
     board that has ever posted a hardware/EE internship in those lists (plus
     any you add in config.json -> extra_boards). This catches postings the
     lists haven't picked up yet.

For each posting it reads the job text (where the job site publishes it as
data) and pulls out pay, deadline, graduation window, work-authorization rules,
recruiter contacts and which of your skills it mentions, then works out a fit
score from the weights in config.json -> fit.

Writes, all in data/:
  jobs.json          what the site shows
  details_cache.json posting text already read (the facts pulled out, not the text)
  boards.json        company boards found so far
  seen.json          when each posting was first and last seen
  closed.json        postings that left the lists in the last 120 days
  status.json        how the last run went (boards read/failed, postings read, run time)
"""
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.environ.get("JOBS_CONFIG") or os.path.join(ROOT, "config.json")
with open(CONFIG_PATH, encoding="utf-8") as _f:
    CONFIG = json.load(_f)
DATA = os.path.join(ROOT, "data")
UA = {"User-Agent": "Mozilla/5.0 (personal internship tracker; GitHub Actions)"}
SEASON = CONFIG["season"]                      # e.g. "Summer 2027"
SEASON_WORD, SEASON_YEAR = SEASON.split()
CACHE_V = 2                                    # bump when extract() learns something new; old entries get re-read
CLOSED_KEEP_DAYS = 120
US_STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR".split())
US_STATE_NAMES = "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming"
STATE_CODE = dict(zip(US_STATE_NAMES.split("|"), "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()))
EE_TITLE = re.compile(CONFIG["title_regex"], re.I)
INTERN = re.compile(r"\bintern(ship)?s?\b|co-?op\b|\bstudent\b", re.I)
NOT_EE = re.compile(CONFIG.get("exclude_title_regex", "$^"), re.I)


def log(*a):
    print(*a, file=sys.stderr)


def nap(s):
    time.sleep(s)


def get(url, data=None, timeout=20, as_json=True):
    body = json.dumps(data).encode() if data is not None else None
    hdr = dict(UA, **({"Content-Type": "application/json", "Accept": "application/json"} if body else {}))
    req = urllib.request.Request(url, data=body, headers=hdr)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        final = r.geturl()
    if as_json:
        return json.loads(raw)
    return raw.decode("utf-8", "replace"), final


def strip_html(s):
    s = html.unescape(s or "")
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</div>|</h\d>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"[ \t\r\f\v]+", " ", s).strip()


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj, pretty=False):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        if pretty:
            json.dump(obj, f, indent=1)
        else:
            json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, path)


def as_dict(v):
    return v if isinstance(v, dict) else {}


def dict_of_dicts(v):
    """A data file that should be {id: {...}}; anything else in it is dropped instead of crashing the run."""
    return {str(k): x for k, x in v.items() if isinstance(x, dict)} if isinstance(v, dict) else {}


def str_list(v):
    if isinstance(v, str):
        v = [v]
    return [x.strip() for x in v if isinstance(x, str) and x.strip()] if isinstance(v, (list, tuple)) else []


def as_ts(v):
    """A posting time as seconds, from seconds, milliseconds or an ISO date; None if it can't be read."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        v = int(v)
        return v // 1000 if v > 10 ** 11 else (v if v > 0 else None)
    if isinstance(v, str) and v.strip():
        if v.strip().isdigit():
            return as_ts(int(v.strip()))
        return _ts(v.strip() if "T" in v else v.strip()[:10] + "T00:00:00+00:00")
    return None


def clean_rec(r):
    """Make one posting record safe to work with: string id/title/url, list of locations, numeric time."""
    r["id"] = str(r["id"])
    r["company"] = str(r.get("company") or "").strip() or "Unknown company"
    r["title"] = str(r.get("title") or "").strip()
    r["url"] = str(r.get("url") or "")
    r["locations"] = str_list(r.get("locations"))
    r["terms"] = str_list(r.get("terms"))
    r["posted"] = as_ts(r.get("posted"))
    return r


# ---------------- filters ----------------
def is_us(locs):
    for loc in str_list(locs):
        l = loc
        if re.search(r"canada|united kingdom|\buk\b|india|germany|mexico|china|taiwan|israel|ireland|netherlands|singapore|japan|korea|france|poland|europe|emea|apac|latam", l, re.I) and not re.search(r",\s*[A-Z]{2}\b", l):
            continue
        if re.search(r"\b(remote|united states|usa|us)\b|u\.s\.", l, re.I):
            return True
        m = re.search(r",\s*([A-Z]{2})\b", l)
        if m and m.group(1) in US_STATES:
            return True
        if re.search(r"\b(" + US_STATE_NAMES + r")\b", l, re.I):
            return True
        if l in ("SF", "NYC", "LA", "Bay Area"):
            return True
    return False


def states_of(locs):
    """US state codes named in the locations, plus whether any says remote."""
    out, remote = set(), False
    for loc in str_list(locs):
        for m in re.finditer(r",\s*([A-Z]{2})\b", loc):
            if m.group(1) in US_STATES:
                out.add(m.group(1))
        for m in re.finditer(r"\b(" + US_STATE_NAMES + r")\b", loc, re.I):
            out.add(STATE_CODE[m.group(1).lower()])
        if loc.strip() in ("SF", "Bay Area", "LA"):
            out.add("CA")
        if loc.strip() == "NYC":
            out.add("NY")
        if re.search(r"\bremote\b", loc, re.I):
            remote = True
    return out, remote


def ee_title(title, category=None):
    if NOT_EE.search(title or ""):
        return False
    return category == "Hardware" or bool(EE_TITLE.search(title or ""))


def season_ok_text(title, text):
    """For boards read directly: keep summer/unspecified internships, drop other seasons/years."""
    years = set(re.findall(r"\b20(2\d)\b", title or ""))
    if years and SEASON_YEAR[-2:] not in years:
        return False
    if re.search(r"\b(fall|spring|winter)\b", title or "", re.I) and not re.search(SEASON_WORD, title or "", re.I):
        return False
    return True


# ---------------- source 1 + 2: public lists ----------------
_list_cache = {}


def list_rows(src):
    if src["url"] not in _list_cache:
        _list_cache[src["url"]] = get(src["url"], timeout=60)
    return _list_cache[src["url"]]


def from_lists(list_status=None):
    """Postings from the public lists. Fills list_status[name] = {"ok", "rows", "kept", "active"}."""
    out = []
    list_status = {} if list_status is None else list_status
    for src in CONFIG["list_sources"]:
        try:
            rows = list_rows(src)
            if not isinstance(rows, list):
                raise ValueError("not a list")
        except Exception as e:
            log("! list failed:", src["name"], e)
            list_status[src["name"]] = {"ok": False, "rows": 0, "kept": 0, "active": set()}
            continue
        n = bad = 0
        active = set()
        for x in rows:
            # a row without an id, title or link can't be shown or tracked; skip it instead of failing the run
            if not isinstance(x, dict) or x.get("id") in (None, "") or not isinstance(x.get("title"), str) \
                    or not isinstance(x.get("url"), str) or not x.get("url"):
                bad += 1
                continue
            if not x.get("active") or not x.get("is_visible", True):
                continue
            active.add(str(x["id"]))
            terms = str_list(x.get("terms")) or ([f"{x['season']} {SEASON_YEAR}"] if isinstance(x.get("season"), str) else [])
            if not any(SEASON in t for t in terms):
                continue
            if not is_us(x.get("locations")) or not ee_title(x.get("title"), x.get("category")):
                continue
            out.append(clean_rec({
                "id": x["id"], "company": x.get("company_name"), "title": x["title"], "url": x["url"],
                "locations": x.get("locations"), "terms": terms, "posted": x.get("date_posted"),
                "source": src["name"], "list_sponsorship": x.get("sponsorship", "Other"),
            }))
            n += 1
        if bad:
            log(f"  {src['name']}: skipped {bad} broken rows")
        list_status[src["name"]] = {"ok": True, "rows": len(rows), "kept": n, "active": active}
        log(f"{src['name']}: {len(rows)} listings, {n} kept")
    return out


# ---------------- source 3: company boards ----------------
def board_of(url):
    p = urllib.parse.urlparse(url)
    h, parts = p.netloc.lower(), [s for s in p.path.split("/") if s]
    if "greenhouse.io" in h and parts and parts[0] not in ("embed", "jobs"):
        return f"gh|{parts[0]}"
    if h == "jobs.lever.co" and parts:
        return f"lever|{parts[0]}"
    if h == "jobs.ashbyhq.com" and parts:
        return f"ashby|{parts[0]}"
    if "myworkdayjobs.com" in h and "job" in parts:
        return f"wd|{h}|{parts[parts.index('job') - 1]}"
    return None


def update_boards(listing_urls_hw, boards_path):
    boards = dict_of_dicts(load_json(boards_path, {}))
    for url, company in listing_urls_hw:
        try:
            b = board_of(url)
        except ValueError:          # a malformed link
            continue
        if b and b not in boards:
            boards[b] = {"company": company, "added": int(time.time())}
    for b in CONFIG.get("extra_boards", []):
        if isinstance(b, dict) and b.get("board") and b.get("company"):
            boards.setdefault(b["board"], {"company": b["company"], "added": int(time.time())})
    with open(boards_path, "w") as f:
        json.dump(boards, f, indent=0)
    return boards


_ashby = {}


def ashby_jobs(org):
    if org not in _ashby:
        _ashby[org] = get(f"https://api.ashbyhq.com/posting-api/job-board/{org}?includeCompensation=true").get("jobs", [])
    return _ashby[org]


def _ts(s):
    if not s:
        return None
    try:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except Exception:
        return None


def _lever_text(j):
    return " ".join([j.get("descriptionPlain", "")] + [l.get("text", "") + " " + strip_html(l.get("content", "")) for l in j.get("lists", [])] + [j.get("additionalPlain", "")])


def _lever_pay(j):
    sr = j.get("salaryRange") or {}
    if not sr or sr.get("min") is None:
        return None
    unit = {"per-hour-wage": "/hr", "per-year-salary": "/yr", "per-month-salary": "/mo", "per-week-salary": "/wk"}.get(sr.get("interval"), "")
    return f"${sr.get('min'):,}–${sr.get('max'):,}{unit}"


def read_board(key, company):
    """Yield (record, text, pay) for EE internships on one company board."""
    kind, *rest = key.split("|")
    if kind == "gh":
        tok = rest[0]
        for j in get(f"https://boards-api.greenhouse.io/v1/boards/{tok}/jobs?content=true").get("jobs", []):
            t = j.get("title", "")
            if INTERN.search(t) and ee_title(t):
                yield ({"id": f"gh-{tok}-{j['id']}", "company": company, "title": t, "url": j.get("absolute_url"),
                        "locations": [(j.get("location") or {}).get("name", "")], "posted": _ts(j.get("first_published") or j.get("updated_at"))},
                       strip_html(j.get("content")), None)
    elif kind == "lever":
        tok = rest[0]
        for j in get(f"https://api.lever.co/v0/postings/{tok}?mode=json"):
            t = j.get("text", "")
            if INTERN.search(t) and ee_title(t):
                cat = j.get("categories") or {}
                locs = cat.get("allLocations") or [cat.get("location", "")]
                yield ({"id": f"lever-{tok}-{j['id']}", "company": company, "title": t, "url": j.get("hostedUrl"),
                        "locations": locs, "posted": (j.get("createdAt") or 0) // 1000},
                       _lever_text(j), _lever_pay(j))
    elif kind == "ashby":
        org = rest[0]
        for j in ashby_jobs(org):
            t = j.get("title", "")
            if INTERN.search(t) and ee_title(t):
                locs = [j.get("location", "")] + [s.get("location", "") for s in j.get("secondaryLocations", []) or []]
                yield ({"id": f"ashby-{org}-{j.get('id')}", "company": company, "title": t, "url": j.get("jobUrl"),
                        "locations": locs, "posted": _ts(j.get("publishedAt"))},
                       j.get("descriptionPlain") or strip_html(j.get("descriptionHtml")),
                       (j.get("compensation") or {}).get("compensationTierSummary"))
    elif kind == "wd":
        host, site = rest
        tenant = host.split(".")[0]
        api = f"https://{host}/wday/cxs/{tenant}/{site}"
        for q in ("intern", "co-op"):
            res = get(f"{api}/jobs", data={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": q})
            for j in res.get("jobPostings", []):
                t = j.get("title", "")
                if not (INTERN.search(t) and ee_title(t)):
                    continue
                path = j.get("externalPath", "")
                yield ({"id": f"wd-{tenant}-{path.rsplit('_', 1)[-1]}", "company": company, "title": t,
                        "url": f"https://{host}/en-US/{site}{path}", "locations": [j.get("locationsText", "")],
                        "posted": None, "_wd_detail": f"{api}{path}"}, None, None)


# ---------------- reading one posting's text ----------------
def fetch_text(url, wd_detail=None):
    """Return (text, pay_hint). (None, None) when the site doesn't publish it as data."""
    try:
        if wd_detail:
            info = get(wd_detail).get("jobPostingInfo", {})
            return strip_html(info.get("jobDescription")), None
        p = urllib.parse.urlparse(url)
        host = p.netloc.lower()
        if host in CONFIG.get("redirect_hosts", []):          # short links: find where they point
            _, url = get(url, as_json=False, timeout=15)
            p = urllib.parse.urlparse(url)
            host = p.netloc.lower()
        parts = [s for s in p.path.split("/") if s]
        if "greenhouse.io" in host and "jobs" in parts:
            board, jid = parts[0], parts[parts.index("jobs") + 1]
            j = get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{jid}?pay_transparency=true")
            pay = "; ".join(f"${r.get('min_cents', 0) // 100:,}–${r.get('max_cents', 0) // 100:,} {r.get('title', '')}".strip()
                            for r in j.get("pay_input_ranges", []) or [])
            return strip_html(j.get("content")), pay or None
        if host == "jobs.lever.co" and len(parts) >= 2:
            j = get(f"https://api.lever.co/v0/postings/{parts[0]}/{parts[1]}")
            return _lever_text(j), _lever_pay(j)
        if host == "jobs.ashbyhq.com" and len(parts) >= 2:
            for j in ashby_jobs(parts[0]):
                if parts[1] in (j.get("id"), (j.get("jobUrl") or "").rstrip("/").split("/")[-1]):
                    return (j.get("descriptionPlain") or strip_html(j.get("descriptionHtml")),
                            (j.get("compensation") or {}).get("compensationTierSummary"))
            return None, None
        if "myworkdayjobs.com" in host and "job" in parts:
            i = parts.index("job")
            info = get(f"https://{host}/wday/cxs/{host.split('.')[0]}/{parts[i - 1]}/{'/'.join(parts[i:])}").get("jobPostingInfo", {})
            return strip_html(info.get("jobDescription")), None
        if "smartrecruiters.com" in host and len(parts) >= 2:
            j = get(f"https://api.smartrecruiters.com/v1/companies/{parts[0]}/postings/{parts[1].split('-')[0]}")
            secs = (j.get("jobAd") or {}).get("sections") or {}
            return strip_html(" ".join(v.get("text", "") for v in secs.values() if isinstance(v, dict))), None
        page, _ = get(url, as_json=False, timeout=15)     # plain page; script-built pages come back empty
        t = strip_html(page)
        return (t if len(t) > 600 else None), None
    except Exception as e:
        log(f"  ! {urllib.parse.urlparse(url).netloc}: {type(e).__name__}")
        return None, None


# ---------------- pulling facts out of the text ----------------
# These rule you out, so the site hides them by default.
RESTRICT = [
    (r"\bsecurity clearance\b|\b(secret|TS/SCI|top secret) clearance\b|\bclearance (is )?required\b|\bobtain (and maintain )?(a|an) [^.]{0,30}clearance", "Security clearance"),
    (r"\bITAR\b|\bUS persons?\b", "Export-control (ITAR / U.S. person)"),
]
# A plain "export control" / "export license" line is often just a license review that
# international students can pass (Analog Devices, many chip companies). Flag it, don't hide it.
EXPORT_NOTE = r"\bexport[- ]control|\bexport licen[cs]e|\bdeemed export"
CITIZEN = r"\b(US citizens?|citizenship|permanent residen|green card)"
MUST = r"\b(must|required|requires?|only|eligible|eligibility)\b"
OPENS = r"authori[sz]ed to work|work authori[sz]ation|visa|F-?1|\bCPT\b|\bOPT\b|or (any|other) (status|individuals?)"
# Equal-opportunity lines ("without regard to ... citizenship status") aren't requirements
EEO = r"without regard to|regardless of|equal (employment )?opportunity|discriminat|protected (by law|characteristic|veteran)"
NO_SPONSOR = r"(not|unable to|cannot|won.t|will not)\s+(be able to\s+)?(provide|offer|support)?\s*(visa\s+|immigration\s+)?sponsor|without (the need for )?(current or future )?(visa |employer |immigration )?sponsorship|sponsorship (is )?not (available|offered|provided)"
OPT_OK = r"\b(CPT|OPT|F-?1|curricular practical training|optional practical training)\b"
PAY = r"\$\s?\d{1,3}(?:[,.]\d{3})*(?:\.\d+)?\s*k?\b(?:\s*(?:-|–|—|to)\s*\$?\s?\d{1,3}(?:[,.]\d{3})*(?:\.\d+)?\s*k?\b)?\s*(?:/\s?h(?:ou)?r|per hour|an hour|hourly|/\s?yr|per year|annually|/year)?"
DEADLINE = r"(?:apply by|application deadline|deadline(?: to apply)?|applications? (?:will )?close|accepting applications until|posting (?:will )?close[sd]?(?: on)?)[:\s]*([A-Z][a-z]+\.? \d{1,2}(?:st|nd|rd|th)?,? \d{4}|\d{1,2}/\d{1,2}/\d{2,4})"
GRAD = r"(?:graduat(?:e|ion|ing)|grad date)[^.]{0,60}?\b(20\d\d)\b"
EMAIL = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
RECRUITER = r"(?i:recruiter|recruiting contact|talent acquisition partner|university recruiter|campus recruiter|contact)[:\s,-]+((?:[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?\s){1,2}[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?)"
BAD_EMAIL = r"accommodat|privacy|noreply|no-reply|eeo|\bada\b|benefits|^careers@|^jobs@|^hr@|^talent@|^recruiting@|example|reasonable|disabilit|applicant|fraud|security@"

MONTH_NUM = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
             "spring": 5, "summer": 8, "fall": 12, "autumn": 12, "winter": 12}
MONTH_NAME = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_MON = r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|spring|summer|fall|autumn|winter"
GRAD_KEY = r"graduat(?:e|es|ed|ion|ing)\b|\bgrad(?:uation)? date|\bclass of\b|degree completion|completion of (?:your|their|the) degree"
GRAD_TOKEN = re.compile(rf"\b(?:({_MON})\.?,?\s+(?:of\s+)?)?(20[2-4]\d)\b|\b(\d{{1,2}})/(20[2-4]\d)\b", re.I)
AFTER_WORDS = r"(?:after|no earlier than|not earlier than|on or after|from|beyond|later than)\s*$"
BEFORE_WORDS = r"(?:before|by|no later than|not later than|prior to|on or before|until|through)\s*$"
OR_LATER = r"^\s*(?:or (?:later|after|beyond)|and (?:later|after|beyond)|onwards?|\+)"


def _ym(y, m):
    return f"{y:04d}-{m:02d}"


def _month_of(word):
    w = word.lower()
    return MONTH_NUM.get(w) or MONTH_NUM.get(w[:3])


def _token_span(m):
    """(start, end) as (year, month) for one date token; a bare year covers the whole year."""
    if m.group(2):
        y = int(m.group(2))
        if m.group(1):
            n = _month_of(m.group(1))
            return (y, n), (y, n)
        return (y, 1), (y, 12)
    y, n = int(m.group(4)), int(m.group(3))
    if not 1 <= n <= 12:
        return None
    return (y, n), (y, n)


def _shift(ym, months):
    y, m = ym
    t = y * 12 + (m - 1) + months
    return (t // 12, t % 12 + 1)


def ym_label(s):
    if not s:
        return ""
    y, m = s.split("-")
    return f"{MONTH_NAME[int(m)]} {y}"


def window_text(win):
    lo, hi = win.get("min"), win.get("max")
    if lo and hi:
        if lo == hi:
            return ym_label(lo)
        if lo.endswith("-01") and hi.endswith("-12"):
            return lo[:4] if lo[:4] == hi[:4] else f"{lo[:4]} – {hi[:4]}"
        return f"{ym_label(lo)} – {ym_label(hi)}"
    if lo:
        return f"{ym_label(lo)} or later"
    if hi:
        return f"{ym_label(hi)} or earlier"
    return ""


def grad_window(text):
    """The graduation window a posting asks for, or None.

    Returns {"min": "YYYY-MM" or None, "max": "YYYY-MM" or None, "text": "Dec 2027 – Jun 2029"}.
    A year on its own covers that whole year. "or later" / "after" leaves the top open, "before" /
    "by" leaves the bottom open. The internship's own season ("Summer 2027") is ignored.
    """
    t = re.sub(r"\bU\.\s?S\.(?:\s?A\.)?", "US", (text or "")[:MAX_TEXT])
    season_tok = re.compile(rf"^{SEASON_WORD}\s+{SEASON_YEAR}$", re.I)
    for k in re.finditer(GRAD_KEY, t, re.I):
        seg = t[k.start(): k.start() + 140]
        seg = re.split(r"(?<=[.;!?\n])\s", seg)[0]
        toks = []
        for m in GRAD_TOKEN.finditer(seg):
            if season_tok.match(m.group(0).strip()):
                continue
            sp = _token_span(m)
            if sp:
                toks.append((m, sp))
        if not toks:
            continue
        if len(toks) >= 2:
            lo = min(sp[0] for _, sp in toks)
            hi = max(sp[1] for _, sp in toks)
        else:
            m, (lo, hi) = toks[0]
            before, after = seg[: m.start()], seg[m.end():]
            if re.search(OR_LATER, after, re.I) or re.search(AFTER_WORDS, before, re.I):
                if re.search(r"(?:\bafter|later than)\s*$", before, re.I) and not re.search(r"on or after\s*$", before, re.I):
                    lo = _shift(hi, 1)          # "after December 2027" -> Jan 2028
                hi = None
            elif re.search(BEFORE_WORDS, before, re.I):
                if re.search(r"(?:\bbefore|prior to)\s*$", before, re.I) and not re.search(r"on or before\s*$", before, re.I):
                    hi = _shift(lo, -1)         # "before June 2029" -> May 2029
                lo = None
        win = {"min": _ym(*lo) if lo else None, "max": _ym(*hi) if hi else None}
        if win["min"] and win["max"] and win["min"] > win["max"]:
            continue
        win["text"] = window_text(win)
        return win
    return None


def window_from_year(y):
    if not y or not re.fullmatch(r"20\d\d", str(y)):
        return None
    win = {"min": f"{y}-01", "max": f"{y}-12"}
    win["text"] = window_text(win)
    return win


def grad_fits(win, my_grad=None):
    """True if your graduation date is inside the window, False if outside, None if no window."""
    my_grad = my_grad or CONFIG.get("my_grad", "2029-05")
    if not win:
        return None
    if win.get("min") and my_grad < win["min"]:
        return False
    if win.get("max") and my_grad > win["max"]:
        return False
    return True


def parse_deadline(s):
    """'March 15, 2027' / 'Mar. 15th 2027' / '3/15/2027' / '3/15/27' -> '2027-03-15' (or None)."""
    if not s:
        return None
    s = s.strip()
    m = re.fullmatch(r"([A-Za-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", s)
    try:
        if m:
            mon = m.group(1).lower()
            if mon in ("spring", "summer", "fall", "autumn", "winter"):
                return None
            n = MONTH_NUM.get(mon[:3])
            if not n:
                return None
            d = date(int(m.group(3)), n, int(m.group(2)))
        else:
            m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})", s)
            if not m:
                return None
            y = int(m.group(3))
            y = y + 2000 if y < 100 else y
            d = date(y, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None
    if not 2020 <= d.year <= 2040:
        return None
    return d.isoformat()


def skills_in(text):
    low = (text or "").lower()
    return [s["label"] for s in CONFIG["skills"] if any(re.search(k, low) for k in s["patterns"])]


MAX_TEXT = 200_000      # a real posting is far shorter; this keeps one broken page from slowing the run


def find_emails(t):
    """Emails in the text. Looks only at words with an @ in them, so a huge page can't stall the run."""
    out = []
    for w in t.split():
        if "@" in w and len(w) <= 320:
            out += re.findall(EMAIL, w)
    return out


def extract(text, pay_hint):
    t = re.sub(r"\bU\.\s?S\.(?:\s?A\.)?", "US", (text or "")[:MAX_TEXT])      # "U.S." would split sentences
    found = set()
    for sent in re.split(r"(?<=[.;!?\n])\s+", t):
        for pat, label in RESTRICT:
            if re.search(pat, sent, re.I):
                found.add(label)
        if (re.search(CITIZEN, sent, re.I) and re.search(MUST, sent, re.I)
                and not re.search(OPENS, sent, re.I) and not re.search(EEO, sent, re.I)):
            found.add("U.S. citizen / green card required")
    out = {"v": CACHE_V,
           "restrictions": sorted(found),
           "export_note": bool(re.search(EXPORT_NOTE, t, re.I)),
           "no_sponsorship": bool(re.search(NO_SPONSOR, t, re.I)),
           "opt_cpt_mentioned": bool(re.search(OPT_OK, t))}
    pays = [m.group(0).strip() for m in re.finditer(PAY, t, re.I)]
    pays = [p for p in pays if re.search(r"hour|hr|year|yr|annual|-|–|to\b", p, re.I)]
    out["pay"] = pay_hint or (pays[0] if pays else None)
    m = re.search(DEADLINE, t, re.I)
    out["deadline"] = m.group(1) if m else None
    out["deadline_iso"] = parse_deadline(out["deadline"])
    m = re.search(GRAD, t, re.I)
    out["grad_year"] = m.group(1) if m else None
    out["grad_window"] = grad_window(t)
    names = [m.group(1).strip() for m in re.finditer(RECRUITER, t)
             if not re.search(r"\b(Us|The|Our|We|Please|Equal|Team|Information|Center|Your|Human|Resources|Recruiting)\b", m.group(1))]
    emails = [e for e in find_emails(t) if not re.search(BAD_EMAIL, e, re.I)]
    out["contacts"] = list(dict.fromkeys(names + emails))[:3]
    out["skills"] = skills_in(t)
    return out


def upgrade_cached(c):
    """Fill fields that older cache entries (from before CACHE_V 2) don't have, as far as we can without the text."""
    c = dict(c)
    for k in ("pay", "deadline", "grad_year"):
        c.setdefault(k, None)
    c.setdefault("deadline_iso", parse_deadline(c.get("deadline")))
    if "grad_window" not in c:
        c["grad_window"] = window_from_year(c.get("grad_year"))
    for k in ("export_note", "no_sponsorship", "opt_cpt_mentioned"):
        c.setdefault(k, False)
    for k in ("contacts", "restrictions", "skills"):
        c.setdefault(k, [])
    return c


# ---------------- fit score ----------------
def _signed(x):
    x = float(x)
    s = f"{x:g}"
    return s if x < 0 else "+" + s


def fit_of(skills, locations, grad_fit):
    """Weighted score from config.json -> fit. Returns (score, [plain-words parts])."""
    f = CONFIG.get("fit", {})
    per_skill = float(f.get("per_skill", 1))
    score = per_skill * len(skills)
    parts = [f"{len(skills)} skill{'s' if len(skills) != 1 else ''}"]
    states, remote = states_of(locations)
    pref = {s.upper() for s in f.get("preferred_states", [])}
    if pref & states and f.get("state_bonus", 0):
        score += float(f["state_bonus"])
        parts.append(f"{_signed(f['state_bonus'])} preferred state")
    elif remote and f.get("remote_bonus", 0):
        score += float(f["remote_bonus"])
        parts.append(f"{_signed(f['remote_bonus'])} remote")
    if grad_fit is True and f.get("grad_fit_bonus", 0):
        score += float(f["grad_fit_bonus"])
        parts.append(f"{_signed(f['grad_fit_bonus'])} grad year fits")
    elif grad_fit is False and f.get("grad_miss_penalty", 0):
        score += float(f["grad_miss_penalty"])
        parts.append(f"{_signed(f['grad_miss_penalty'])} grad year doesn't fit")
    score = round(score, 1)
    if score == int(score):
        score = int(score)
    return score, parts


# ---------------- seen / closed postings ----------------
def track_seen(seen, closed, prev_jobs, jobs, now, list_status, board_ok, first_run):
    """Update seen.json / closed.json in place. Returns (new_ids, closed_today_ids).

    A posting that left the lists counts as closed only when every place it came from was read
    fine this run, so a failed download never marks everything closed. A posting the lists still
    show as active (it only dropped out because of your filters) is forgotten, not closed.
    """
    current = {j["id"]: j for j in jobs}
    by_key = {(norm(j["company"]), norm(j["title"])): j for j in jobs}
    new_ids, closed_today = [], []

    # postings that are gone this run
    for jid, e in list(seen.items()):
        if jid in current or e.get("closed"):
            continue
        key = (norm(e.get("company")), norm(e.get("title")))
        if key in by_key:                         # same job under a new id (e.g. it moved from a list to a board)
            j = by_key[key]
            if j["id"] not in seen:
                seen[j["id"]] = {**e, "last_seen": now}
            aka = j.setdefault("also_ids", [])
            if jid not in aka:
                aka.append(jid)
            del seen[jid]
            continue
        sources = e.get("sources") or []
        decided, still_active = bool(sources), False
        for s in sources:
            if s == "company board":
                if e.get("board") not in board_ok:
                    decided = False
            else:
                st = list_status.get(s)
                if not st or not st.get("ok"):
                    decided = False
                elif jid in st.get("active", ()):
                    still_active = True
        if still_active:
            del seen[jid]                         # filtered out, not closed
        elif decided:
            e["closed"] = now
            closed[jid] = {"closed": now, "job": prev_jobs.get(jid) or {
                "id": jid, "company": e.get("company", ""), "title": e.get("title", ""), "url": e.get("url", ""),
                "locations": [], "terms": [], "sources": sources}}
            closed_today.append(jid)

    # postings here now
    for jid, j in current.items():
        e = seen.get(jid)
        if e is None:
            e = seen[jid] = {"first_seen": now}
            if not first_run:
                new_ids.append(jid)
        if not isinstance(e.get("first_seen"), int):
            e["first_seen"] = now
        e.pop("closed", None)
        closed.pop(jid, None)
        e.update(last_seen=now, company=j["company"], title=j["title"], url=j["url"], sources=j["sources"])
        if j.get("_board"):
            e["board"] = j["_board"]
        j["first_seen"] = e["first_seen"]

    # forget old ones
    cutoff = now - CLOSED_KEEP_DAYS * 86400
    num = lambda x: x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0
    for jid in [k for k, v in closed.items() if num(v.get("closed")) < cutoff]:
        del closed[jid]
    for jid in [k for k, v in seen.items() if (num(v.get("closed")) or num(v.get("last_seen")) or now) < cutoff]:
        del seen[jid]
    return new_ids, closed_today


def seen_from_prev_jobs(prev):
    """First run of this version: treat everything already on the board as seen before."""
    seen = {}
    t = prev.get("updated") or int(time.time())
    for j in prev.get("jobs", []):
        seen[str(j["id"])] = {"first_seen": j.get("first_seen") if isinstance(j.get("first_seen"), int) else t, "last_seen": t, "company": j.get("company", ""),
                         "title": j.get("title", ""), "url": j.get("url", ""), "sources": j.get("sources", [])}
    return seen


# ---------------- main ----------------
def main(data_dir=None, now=None):
    data_dir = data_dir or DATA
    os.makedirs(data_dir, exist_ok=True)
    P = {k: os.path.join(data_dir, f"{k}.json") for k in ("jobs", "details_cache", "boards", "seen", "closed", "status")}
    started = time.time()
    now = int(now or started)
    # stop reading new postings before GitHub's time limit, so the run always saves something
    soft_limit = int(os.environ.get("SOFT_LIMIT_MIN", CONFIG.get("soft_limit_minutes", 45))) * 60
    cache = dict_of_dicts(load_json(P["details_cache"], {}))
    budget = int(os.environ.get("FETCH_BUDGET", CONFIG.get("fetch_budget", 400)))
    prev = as_dict(load_json(P["jobs"], {}))
    prev["jobs"] = [j for j in prev.get("jobs") or [] if isinstance(j, dict) and j.get("id") is not None] if isinstance(prev.get("jobs"), list) else []
    if not isinstance(prev.get("updated"), int):
        prev["updated"] = None
    seen = load_json(P["seen"], None)
    first_run = False
    if not isinstance(seen, dict):
        seen = seen_from_prev_jobs(prev) if prev["jobs"] else {}
        first_run = not prev["jobs"]
    seen = dict_of_dicts(seen)
    closed = dict_of_dicts(load_json(P["closed"], {}))
    fetched = with_text = 0

    list_status = {}
    records = from_lists(list_status)

    # find company boards from every EE listing in the lists (any season, so boards stay known)
    hw_urls = []
    for src in CONFIG["list_sources"]:
        try:
            hw_urls += [(x["url"], str(x.get("company_name") or "")) for x in list_rows(src)
                        if isinstance(x, dict) and isinstance(x.get("url"), str) and ee_title(x.get("title"), x.get("category"))]
        except Exception:
            pass
    boards = update_boards(hw_urls, P["boards"])
    keys = sorted(boards)[: CONFIG.get("max_boards", 500)]
    log(f"Reading {len(keys)} company boards")
    direct = 0
    board_ok, board_failed, skipped = set(), [], 0
    for k in keys:
        if time.time() - started > soft_limit * 0.6:
            skipped = len(keys) - len(board_ok) - len(board_failed)
            log(f"  time check: skipping the other {skipped} company boards this run")
            break
        try:
            for rec, text, pay in read_board(k, boards[k].get("company") or k.split("|")[-1]):
                if not is_us(rec["locations"]) or not season_ok_text(rec["title"], text):
                    continue
                rec.update(terms=[SEASON], source="company board", list_sponsorship="Other", _board=k)
                clean_rec(rec)
                if text is not None and (rec["id"] not in cache or cache[rec["id"]].get("v", 1) < CACHE_V):
                    cache[rec["id"]] = {"have_text": True, "tried": now, **extract(text, pay)}
                records.append(rec)
                direct += 1
            board_ok.add(k)
        except Exception as e:
            board_failed.append(k)
            log(f"  ! board {k}: {type(e).__name__}")
        nap(0.25)
    log(f"Company boards: {direct} EE internships ({len(board_ok)} read, {len(board_failed)} failed)")

    # merge duplicates (same company + title); list entries come first
    merged, by_key, ids = [], {}, set()
    for r in records:
        key = (norm(r["company"]), norm(r["title"]))
        if key not in by_key and r["id"] in ids:      # same id, different title: keep the first, so ids stay unique
            continue
        if key in by_key:
            prev_r = by_key[key]
            prev_r["sources"] = sorted(set(prev_r["sources"]) | {r["source"]})
            if r.get("_wd_detail") and not prev_r.get("_wd_detail"):
                prev_r["_wd_detail"] = r["_wd_detail"]
            if r.get("_board") and not prev_r.get("_board"):
                prev_r["_board"] = r["_board"]
            if r["id"] in cache and (prev_r["id"] not in cache or cache[prev_r["id"]].get("v", 1) < cache[r["id"]].get("v", 1)):
                cache[prev_r["id"]] = cache[r["id"]]
            continue
        r["sources"] = [r["source"]]
        by_key[key] = r
        ids.add(r["id"])
        merged.append(r)
    merged.sort(key=lambda r: -(r.get("posted") or 0))

    # read posting text: new ones first, then weekly retries of failed reads, then upgrades of old cache entries
    def need(r):
        c = cache.get(r["id"])
        if c is None:
            return 0
        if not c.get("have_text") and now - c.get("tried", 0) > 7 * 86400:
            return 1
        if c.get("have_text") and c.get("v", 1) < CACHE_V:
            return 2
        return None
    todo = []
    for i, r in enumerate(merged):
        p = need(r)
        if p is not None:
            todo.append((p, i, r))
    todo.sort(key=lambda x: (x[0], x[1]))
    soft_hit = False
    for _, _, r in todo:
        if fetched >= budget:
            break
        if time.time() - started >= soft_limit:
            soft_hit = True
            break
        old = cache.get(r["id"])
        text, pay = fetch_text(r["url"], r.get("_wd_detail"))
        fetched += 1
        if text:
            with_text += 1
            cache[r["id"]] = {"have_text": True, "tried": now, **extract(text, pay)}
        elif old and old.get("have_text"):
            cache[r["id"]] = {**upgrade_cached(old), "v": CACHE_V}   # read failed this time; keep what we had
        else:
            cache[r["id"]] = {"have_text": False, "tried": now, **extract("", pay)}
        nap(0.4)

    my_grad = CONFIG.get("my_grad", "2029-05")
    if not isinstance(my_grad, str) or not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", my_grad):
        log(f"! my_grad in config.json should look like 2029-05; using 2029-05")
        my_grad = "2029-05"
    jobs = []
    for r in merged:
        c = cache.get(r["id"])
        c = upgrade_cached(c) if c is not None else {"have_text": False, **extract("", None)}
        skills = c["skills"] if c.get("have_text") else skills_in(r["title"])
        sp = r.get("list_sponsorship", "Other")
        restr = list(c["restrictions"])
        if sp == "U.S. Citizenship is Required" and "U.S. citizen / green card required" not in restr:
            restr.append("U.S. citizen / green card required")
        locs = [l for l in r["locations"] if l]
        gfit = grad_fits(c.get("grad_window"), my_grad)
        fit, fit_parts = fit_of(skills, locs, gfit)
        job = {
            "id": r["id"], "company": r["company"], "title": r["title"], "url": r["url"],
            "locations": locs, "terms": r["terms"], "posted": r.get("posted"),
            "sources": r["sources"], "details_read": bool(c.get("have_text")), "pay": c["pay"], "deadline": c["deadline"],
            "deadline_iso": c.get("deadline_iso"), "grad_year": c["grad_year"], "grad_window": c.get("grad_window"),
            "grad_fit": gfit, "contacts": c["contacts"], "skills": skills, "fit": fit, "fit_parts": fit_parts,
            "restrictions": restr, "export_note": c.get("export_note", False),
            "no_sponsorship": c["no_sponsorship"] or sp == "Does Not Offer Sponsorship",
            "opt_cpt": c["opt_cpt_mentioned"] or sp == "Offers Sponsorship",
        }
        if r.get("_board"):
            job["_board"] = r["_board"]
        jobs.append(job)

    prev_jobs = {str(j["id"]): j for j in prev["jobs"]}
    new_ids, closed_today = track_seen(seen, closed, prev_jobs, jobs, now, list_status, board_ok, first_run)
    for j in jobs:
        j.pop("_board", None)

    live = {j["id"] for j in jobs}
    write_json(P["details_cache"], {k: v for k, v in cache.items() if k in live})
    write_json(P["seen"], seen)
    write_json(P["closed"], closed)
    write_json(P["jobs"], {"updated": now, "season": SEASON, "skills_total": len(CONFIG["skills"]),
                           "boards_checked": len(board_ok) + len(board_failed), "my_grad": my_grad,
                           "my_grad_label": ym_label(my_grad), "jobs": jobs})
    minutes = round((time.time() - started) / 60, 1)
    status = {
        "finished": int(time.time()), "updated": now, "run_minutes": minutes, "first_run": first_run,
        "lists": [{"name": n, "ok": s["ok"], "rows": s["rows"], "kept": s["kept"]} for n, s in list_status.items()],
        "boards_total": len(keys), "boards_read": len(board_ok), "boards_failed": len(board_failed),
        "failed_boards": board_failed[:40], "boards_skipped": skipped,
        "postings_read": fetched, "postings_with_text": with_text, "fetch_budget": budget,
        "time_limit_hit": soft_hit or bool(skipped), "jobs": len(jobs),
        "new_count": len(new_ids), "new_ids": new_ids, "closed_count": len(closed_today), "closed_ids": closed_today,
    }
    write_json(P["status"], status, pretty=True)
    log(f"Wrote {len(jobs)} jobs ({len(new_ids)} new, {len(closed_today)} closed); "
        f"read {fetched} postings this run ({minutes} min)")
    return status


if __name__ == "__main__":
    main()
