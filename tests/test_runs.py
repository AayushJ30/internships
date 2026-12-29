"""Whole daily runs with a fake internet: new postings, closed postings, run health, upgrades.

Nothing here touches the network. FakeWeb answers the few URLs update_jobs.py asks for.
"""
import copy
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from helpers import load

uj = load("update_jobs")
DAY = 86400
T0 = 1_800_000_000


def row(id, title, url, active=True, season="Summer 2027", locs=("Austin, TX",), sponsorship="Other"):
    return {"id": id, "company_name": "ListCo" if "listco" in url else "Acme", "title": title, "url": url,
            "locations": list(locs), "terms": [season], "active": active, "is_visible": True,
            "date_posted": T0 - 1000, "category": "Hardware", "sponsorship": sponsorship}


class FakeWeb:
    def __init__(self):
        simplify, vansh = (s["url"] for s in uj.CONFIG["list_sources"])
        self.simplify, self.vansh = simplify, vansh
        self.lists = {
            simplify: [
                row("A", "Embedded Firmware Intern", "https://boards.greenhouse.io/listco/jobs/101"),
                row("B", "Hardware Engineering Intern", "https://boards.greenhouse.io/listco/jobs/102", locs=("Chicago, IL",)),
                row("C", "Marketing Intern", "https://boards.greenhouse.io/listco/jobs/103"),
            ],
            # a spring posting: not kept, but it tells the script that Acme has a Greenhouse board
            vansh: [row("D", "Electrical Engineering Co-op", "https://boards.greenhouse.io/acme/jobs/999", season="Spring 2027")],
        }
        self.texts = {
            "101": "Write embedded C for STM32. Python scripts. Students graduating in 2028 only.",
            "102": "PCB layout in KiCad, oscilloscope bring-up, embedded firmware, Python. Expected graduation between December 2027 and June 2029.",
            "104": "FPGA and Verilog. Must be a US citizen.",
        }
        self.boards = {"listco": [], "acme": [{
            "id": 555, "title": "Firmware Engineering Intern", "absolute_url": "https://boards.greenhouse.io/acme/jobs/555",
            "location": {"name": "Chicago, IL"}, "first_published": "2026-12-01T00:00:00Z",
            "content": "&lt;p&gt;Embedded C on ARM Cortex-M, SPI and I2C drivers, Python test scripts. Class of 2029.&lt;/p&gt;"}]}
        self.fail = set()
        self.calls = []

    def get(self, url, data=None, timeout=20, as_json=True):
        self.calls.append(url)
        if any(f in url for f in self.fail):
            raise OSError("simulated outage")
        if url in self.lists:
            return copy.deepcopy(self.lists[url])
        m = re.fullmatch(r"https://boards-api\.greenhouse\.io/v1/boards/([^/]+)/jobs\?content=true", url)
        if m and m.group(1) in self.boards:
            return {"jobs": copy.deepcopy(self.boards[m.group(1)])}
        m = re.fullmatch(r"https://boards-api\.greenhouse\.io/v1/boards/([^/]+)/jobs/(\d+)\?pay_transparency=true", url)
        if m and m.group(2) in self.texts:
            return {"content": self.texts[m.group(2)], "pay_input_ranges": [{"min_cents": 3000_00, "max_cents": 4000_00, "title": "/hr"}]}
        raise OSError("not on the fake internet: " + url)


class Runs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.web = FakeWeb()
        self.patches = [mock.patch.object(uj, "get", self.web.get), mock.patch.object(uj, "nap", lambda s: None), mock.patch.object(uj, "log", lambda *a: None),
                        mock.patch.dict(os.environ, {"FETCH_BUDGET": "50", "SOFT_LIMIT_MIN": "45"})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def run_at(self, t):
        uj._list_cache.clear()
        uj._ashby.clear()
        return uj.main(self.dir, now=t)

    def data(self, name):
        with open(os.path.join(self.dir, name + ".json")) as f:
            return json.load(f)

    def jobs(self):
        return {j["id"]: j for j in self.data("jobs")["jobs"]}

    def test_four_days(self):
        # ---- day 1: first run ever
        s = self.run_at(T0)
        jobs = self.jobs()
        self.assertEqual(set(jobs), {"A", "B", "gh-acme-555"})
        self.assertTrue(s["first_run"])
        self.assertEqual(s["new_ids"], [], "first run must not call everything new")
        self.assertEqual((s["boards_read"], s["boards_failed"], s["postings_read"]), (2, 0, 2))
        self.assertEqual([l["ok"] for l in s["lists"]], [True, True])
        a, b, z = jobs["A"], jobs["B"], jobs["gh-acme-555"]
        self.assertFalse(a["grad_fit"])                       # 2028 only rules out May 2029
        self.assertEqual(a["grad_window"]["text"], "2028")
        self.assertTrue(b["grad_fit"])
        self.assertEqual(b["grad_window"]["text"], "Dec 2027 – Jun 2029")
        self.assertIn("+2 preferred state", b["fit_parts"])
        self.assertEqual(b["fit"], len(b["skills"]) + 2 + 2)
        self.assertEqual(a["fit"], len(a["skills"]) - 5)
        self.assertTrue(z["details_read"])
        self.assertIn("SPI / I2C / UART", z["skills"])
        self.assertTrue(z["grad_fit"])
        self.assertEqual(a["pay"], "$3,000–$4,000 /hr")
        self.assertTrue(all(j["first_seen"] == T0 for j in jobs.values()))
        self.assertNotIn("_board", z)
        self.assertEqual(self.data("closed"), {})
        status = self.data("status")
        self.assertEqual(status["jobs"], 3)

        # ---- day 2: A closes, E is new, Acme's board is down (so its posting must NOT count as closed)
        self.web.lists[self.web.simplify][0]["active"] = False
        self.web.lists[self.web.simplify].append(row("E", "FPGA Engineering Intern", "https://boards.greenhouse.io/listco/jobs/104"))
        self.web.fail.add("/boards/acme/jobs?content=true")
        s = self.run_at(T0 + DAY)
        jobs = self.jobs()
        self.assertEqual(set(jobs), {"B", "E"})
        self.assertFalse(s["first_run"])
        self.assertEqual(s["new_ids"], ["E"])
        self.assertEqual(s["closed_ids"], ["A"])
        self.assertEqual((s["boards_failed"], s["failed_boards"]), (1, ["gh|acme"]))
        self.assertEqual(jobs["B"]["first_seen"], T0)
        self.assertEqual(jobs["E"]["first_seen"], T0 + DAY)
        self.assertIn("U.S. citizen / green card required", jobs["E"]["restrictions"])
        closed = self.data("closed")
        self.assertEqual(set(closed), {"A"})
        self.assertEqual(closed["A"]["closed"], T0 + DAY)
        self.assertEqual(closed["A"]["job"]["title"], "Embedded Firmware Intern")   # snapshot from yesterday's list
        seen = self.data("seen")
        self.assertIn("gh-acme-555", seen)
        self.assertNotIn("closed", seen["gh-acme-555"])
        self.assertEqual(set(self.data("details_cache")), {"B", "E"})

        # ---- day 3: Acme's board is back without the posting (closed now); B only drops out of the filters; A reopens
        self.web.fail.clear()
        self.web.boards["acme"] = []
        self.web.lists[self.web.simplify][1]["title"] = "Marketing Intern (Hardware products)"
        self.web.lists[self.web.simplify][1]["category"] = "Marketing"
        self.web.lists[self.web.simplify][0]["active"] = True
        s = self.run_at(T0 + 2 * DAY)
        jobs = self.jobs()
        self.assertEqual(set(jobs), {"A", "E"})
        self.assertEqual(s["closed_ids"], ["gh-acme-555"])
        self.assertEqual(s["new_ids"], [], "a reopened posting isn't new")
        self.assertEqual(jobs["A"]["first_seen"], T0)
        closed = self.data("closed")
        self.assertEqual(set(closed), {"gh-acme-555"})
        self.assertNotIn("B", self.data("seen"), "filtered out, not closed")

        # ---- day 4: Simplify's list fails to download: nothing may be marked closed
        self.web.fail.add(self.web.simplify)
        s = self.run_at(T0 + 3 * DAY)
        self.assertEqual(s["closed_ids"], [])
        self.assertEqual([l["ok"] for l in s["lists"]], [False, True])
        self.assertEqual(set(self.data("closed")), {"gh-acme-555"})

        # ---- 121 days later the closed record is forgotten
        self.web.fail.clear()
        self.run_at(T0 + 2 * DAY + 121 * DAY)
        self.assertEqual(self.data("closed"), {})

    def test_time_limit_still_saves(self):
        with mock.patch.dict(os.environ, {"SOFT_LIMIT_MIN": "0"}):
            s = self.run_at(T0)
        self.assertTrue(s["time_limit_hit"])
        self.assertEqual((s["boards_read"], s["boards_skipped"], s["postings_read"]), (0, 2, 0))
        self.assertEqual(set(self.jobs()), {"A", "B"})
        for name in ("jobs", "seen", "closed", "status", "details_cache", "boards"):
            self.assertTrue(os.path.exists(os.path.join(self.dir, name + ".json")), name)

    def test_fetch_budget(self):
        with mock.patch.dict(os.environ, {"FETCH_BUDGET": "1"}):
            s = self.run_at(T0)
        self.assertEqual(s["postings_read"], 1)
        unread = [j for j in self.jobs().values() if not j["details_read"]]
        self.assertEqual(len(unread), 1)
        self.assertEqual(unread[0]["skills"], uj.skills_in(unread[0]["title"]), "unread postings fall back to skills from the title")

    def test_upgrade_from_the_earlier_version(self):
        # data/ as the earlier version left it: jobs.json without first_seen, no seen.json, cache without "v"
        old_jobs = {"updated": T0 - DAY, "jobs": [{"id": "A", "company": "ListCo", "title": "Embedded Firmware Intern",
                                                   "url": "https://boards.greenhouse.io/listco/jobs/101", "sources": ["Simplify"]}]}
        old_cache = {"A": {"have_text": True, "restrictions": [], "no_sponsorship": False, "opt_cpt_mentioned": False,
                           "pay": None, "deadline": "April 1, 2027", "grad_year": "2030", "contacts": [], "skills": ["Python"]}}
        with open(os.path.join(self.dir, "jobs.json"), "w") as f:
            json.dump(old_jobs, f)
        with open(os.path.join(self.dir, "details_cache.json"), "w") as f:
            json.dump(old_cache, f)
        with mock.patch.dict(os.environ, {"FETCH_BUDGET": "0"}):
            s = self.run_at(T0)
        self.assertFalse(s["first_run"])
        self.assertEqual(sorted(s["new_ids"]), ["B", "gh-acme-555"], "A was already on the board")
        a = self.jobs()["A"]
        self.assertEqual(a["first_seen"], T0 - DAY)
        self.assertEqual(a["deadline_iso"], "2027-04-01")          # filled in from the old cache entry
        self.assertFalse(a["grad_fit"])                            # 2030 from the old grad_year
        # next run with budget: the old entry is re-read with the new rules
        s = self.run_at(T0 + DAY)
        self.assertGreaterEqual(s["postings_read"], 1)
        a = self.jobs()["A"]
        self.assertEqual(a["grad_window"]["text"], "2028")
        self.assertEqual(self.data("details_cache")["A"]["v"], uj.CACHE_V)

    def test_same_job_new_id_is_not_closed_or_new(self):
        self.run_at(T0)
        # the list drops A, but Acme's board now has the same job (same company + title)
        self.web.lists[self.web.simplify][0]["active"] = False
        self.web.lists[self.web.simplify][0]["company_name"] = "Acme"
        self.web.boards["acme"].append({"id": 777, "title": "Embedded Firmware Intern", "absolute_url": "https://boards.greenhouse.io/acme/jobs/777",
                                        "location": {"name": "Austin, TX"}, "content": "embedded"})
        # make yesterday's record of A say Acme too, as if it had been listed under Acme
        seen = self.data("seen")
        seen["A"]["company"] = "Acme"
        with open(os.path.join(self.dir, "seen.json"), "w") as f:
            json.dump(seen, f)
        s = self.run_at(T0 + DAY)
        self.assertEqual(s["closed_ids"], [])
        self.assertEqual(s["new_ids"], [])
        j = self.jobs()["gh-acme-777"]
        self.assertEqual(j["also_ids"], ["A"])
        self.assertEqual(j["first_seen"], T0)


if __name__ == "__main__":
    unittest.main()
