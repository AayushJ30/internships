#!/usr/bin/env python3
"""Opens one GitHub issue a day listing new postings that match your skills, so GitHub emails you.

Runs after update_jobs.py in the daily workflow. No AI, no extra services: it uses the
workflow's own GITHUB_TOKEN (permission "issues: write") and GitHub's REST API.

  1. Closes yesterday's alert issue (any open issue this script opened, by its title).
  2. Reads data/status.json for the postings first seen this run, keeps the ones with at least
     config.json -> alerts.min_skills skill matches, and opens a new issue listing them.
     With none, no issue is opened.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TITLE_PREFIX = "New EE internships"
API = "https://api.github.com"


def log(*a):
    print(*a, file=sys.stderr)


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def md(s):
    """Plain text that can't break the Markdown list (or ping anyone)."""
    s = " ".join(str(s or "").split())
    for ch in "\\`*_[]<>|#":
        s = s.replace(ch, "\\" + ch)
    return s.replace("@", "@\u200b")


def site_url(repo):
    owner, name = repo.split("/", 1)
    if name.lower() == f"{owner.lower()}.github.io":
        return f"https://{owner.lower()}.github.io/"
    return f"https://{owner.lower()}.github.io/{name}/"


def pick(jobs_doc, status, cfg):
    """The new postings worth an alert, best fit first."""
    a = cfg.get("alerts", {})
    min_skills = int(a.get("min_skills", 4))
    new = set(status.get("new_ids") or []) if isinstance(status, dict) else set()
    jobs = jobs_doc.get("jobs") if isinstance(jobs_doc, dict) else None
    out = []
    for j in jobs if isinstance(jobs, list) else []:
        if not isinstance(j, dict) or j.get("id") not in new or len(j.get("skills") or []) < min_skills:
            continue
        if a.get("skip_restricted", True) and j.get("restrictions"):
            continue
        out.append(j)
    def fit(j):
        f = j.get("fit")
        return f if isinstance(f, (int, float)) and not isinstance(f, bool) else len(j.get("skills") or [])
    out.sort(key=lambda j: (-fit(j), str(j.get("company") or "")))
    return out


def build_issue(jobs, cfg, repo=None, owner=None, when=None):
    """(title, body) for the alert issue, or None when there is nothing to send."""
    if not jobs:
        return None
    a = cfg.get("alerts", {})
    min_skills = int(a.get("min_skills", 4))
    limit = int(a.get("max_listed", 60))
    when = when or datetime.now(timezone.utc)
    day = f"{when:%b} {when.day}"
    n = len(jobs)
    title = f"{TITLE_PREFIX} for {day}: {n} with {min_skills}+ skill matches"
    lines = [f"{n} new posting{'s' if n != 1 else ''} since yesterday match{'' if n != 1 else 'es'} at least {min_skills} of your skills.", ""]
    for j in jobs[:limit]:
        bits = [f"fit {j['fit']}" if j.get("fit") is not None else None,
                f"{len(j.get('skills') or [])} skills"]
        locs = [l for l in j.get("locations") or [] if isinstance(l, str)]
        if locs:
            bits.append(md(", ".join(locs[:2])) + (f" +{len(locs) - 2}" if len(locs) > 2 else ""))
        if j.get("pay"):
            bits.append(md(j["pay"]))
        if j.get("deadline"):
            bits.append("deadline " + md(j["deadline"]))
        if isinstance(j.get("grad_window"), dict) and j["grad_window"].get("text"):
            bits.append("grad " + md(j["grad_window"]["text"]) + (" (fits)" if j.get("grad_fit") else " (check)" if j.get("grad_fit") is None else " (doesn't fit)"))
        if j.get("no_sponsorship"):
            bits.append("says no sponsorship")
        url = str(j.get("url") or "")
        link = f"[{md(j.get('title'))}]({url})" if url.startswith(("https://", "http://")) and ")" not in url and " " not in url else md(j.get("title"))
        lines.append(f"- **{md(j.get('company'))}**: {link} · " + " · ".join(b for b in bits if b))
    if n > limit:
        lines.append(f"- …and {n - limit} more on the board.")
    lines.append("")
    if repo:
        lines.append(f"Open the board: {site_url(repo)}")
    lines.append("This issue closes by itself when tomorrow's list arrives.")
    if owner and a.get("mention_owner", True):
        lines.append("")
        lines.append(f"cc @{owner}")
    return title, "\n".join(lines)


def call(method, url, token, data=None, opener=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(data).encode() if data is not None else None, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ee-internship-board",
        **({"Content-Type": "application/json"} if data is not None else {})})
    with (opener or urllib.request.urlopen)(req, timeout=30) as r:
        raw = r.read()
    return json.loads(raw) if raw else None


def run(root=ROOT, env=None, opener=None, when=None):
    env = os.environ if env is None else env
    cfg = load(os.path.join(root, "config.json"), {})
    if not cfg.get("alerts", {}).get("enabled", True):
        log("Alerts are turned off in config.json")
        return "off"
    token, repo = env.get("GITHUB_TOKEN"), env.get("GITHUB_REPOSITORY")
    if not token or not repo:
        log("No GITHUB_TOKEN / GITHUB_REPOSITORY, so no issue (this only runs inside GitHub Actions)")
        return "no-token"
    owner = env.get("GITHUB_REPOSITORY_OWNER") or repo.split("/")[0]
    status = load(os.path.join(root, "data", "status.json"), {})
    jobs_doc = load(os.path.join(root, "data", "jobs.json"), {})
    base = f"{API}/repos/{repo}/issues"
    try:
        # 1. close yesterday's alert(s)
        q = urllib.parse.urlencode({"state": "open", "creator": "github-actions[bot]", "per_page": 100})
        for iss in call("GET", f"{base}?{q}", token, opener=opener) or []:
            if "pull_request" in iss or not str(iss.get("title", "")).startswith(TITLE_PREFIX):
                continue
            call("PATCH", f"{base}/{iss['number']}", token, {"state": "closed", "state_reason": "completed"}, opener=opener)
            log(f"Closed issue #{iss['number']}")
        # 2. open today's
        if status.get("first_run"):
            log("First run: everything is new, so no alert today")
            return "first-run"
        issue = build_issue(pick(jobs_doc, status, cfg), cfg, repo, owner, when)
        if not issue:
            log("No new postings with enough skill matches today")
            return "none"
        made = call("POST", base, token, {"title": issue[0], "body": issue[1]}, opener=opener)
        log(f"Opened issue #{made.get('number')}: {issue[0]}")
        return "opened"
    except urllib.error.HTTPError as e:
        if e.code == 410:
            log("Issues are turned off for this repo (Settings > General > Features > Issues), so no alert")
            return "issues-off"
        raise


if __name__ == "__main__":
    run()
