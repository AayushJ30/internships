"""Edge cases for the daily script: broken list rows, broken data files, odd values, huge pages, empty repo."""
import itertools
import json
import os
import tempfile
import time
import unittest
import urllib.error
from datetime import datetime, timezone
from unittest import mock

from helpers import load

uj = load("update_jobs")
di = load("daily_issue")
T0 = 1_800_000_000
GOOD = {"id": "A", "company_name": "Co", "title": "Firmware Intern", "url": "https://boards.greenhouse.io/co/jobs/1",
        "locations": ["Austin, TX"], "terms": ["Summer 2027"], "active": True, "date_posted": T0 - 100}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "data")      # doesn't exist yet: like a brand-new repo
        self.simplify, self.vansh = (s["url"] for s in uj.CONFIG["list_sources"])
        self.lists = {self.simplify: [GOOD], self.vansh: []}
        self.patches = [mock.patch.object(uj, "get", self.get), mock.patch.object(uj, "nap", lambda s: None),
                        mock.patch.object(uj, "log", lambda *a: None),
                        mock.patch.dict(os.environ, {"FETCH_BUDGET": "0", "SOFT_LIMIT_MIN": "45"})]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def get(self, url, data=None, timeout=20, as_json=True):
        if url in self.lists:
            v = self.lists[url]
            if isinstance(v, Exception):
                raise v
            return json.loads(json.dumps(v))
        if url.endswith("/jobs?content=true"):
            return {"jobs": []}
        raise OSError("offline")

    def run_at(self, t=T0):
        uj._list_cache.clear()
        uj._ashby.clear()
        return uj.main(self.dir, now=t)

    def jobs(self):
        with open(os.path.join(self.dir, "jobs.json")) as f:
            return json.load(f)["jobs"]

    def put(self, name, text):
        os.makedirs(self.dir, exist_ok=True)
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(text)


class BrokenListRows(Base):
    def test_rows_that_cant_be_used_are_skipped(self):
        self.lists[self.simplify] = [GOOD, None, "text", 5, [], {"title": "EE Intern", "active": True},
                                     {**GOOD, "id": "B", "url": None}, {**GOOD, "id": "C", "title": None},
                                     {**GOOD, "id": "", "title": "Hardware Intern"}]
        s = self.run_at()
        self.assertEqual([j["id"] for j in self.jobs()], ["A"])
        self.assertEqual(s["jobs"], 1)

    def test_odd_locations(self):
        self.lists[self.simplify] = [{**GOOD, "locations": [None, 7, "", "Austin, TX"]},
                                     {**GOOD, "id": "B", "title": "Hardware Intern", "locations": "Chicago, IL"},
                                     {**GOOD, "id": "C", "title": "RF Intern", "locations": None},
                                     {**GOOD, "id": "D", "title": "PCB Intern", "locations": ["Remote - Europe"]},
                                     {**GOOD, "id": "E", "title": "ASIC Intern", "locations": ["São Paulo, Brazil", "Zürich, CH"]}]
        jobs = {j["id"]: j for j in self.run_at() and self.jobs()}
        self.assertEqual(set(jobs), {"A", "B"})
        self.assertEqual(jobs["A"]["locations"], ["Austin, TX"])
        self.assertEqual(jobs["B"]["locations"], ["Chicago, IL"])

    def test_posted_in_any_format(self):
        ms, iso = (T0 - 5) * 1000, "2026-12-01T10:00:00Z"
        self.lists[self.simplify] = [{**GOOD, "date_posted": ms}, {**GOOD, "id": "B", "title": "Hardware Intern", "date_posted": iso},
                                     {**GOOD, "id": "C", "title": "RF Intern", "date_posted": "2026-11-30"},
                                     {**GOOD, "id": "D", "title": "PCB Intern", "date_posted": "soon"},
                                     {**GOOD, "id": "E", "title": "FPGA Intern", "date_posted": str(T0)}]
        self.run_at()
        posted = {j["id"]: j["posted"] for j in self.jobs()}
        self.assertEqual(posted["A"], T0 - 5)
        utc = lambda *a: int(datetime(*a, tzinfo=timezone.utc).timestamp())
        self.assertEqual(posted["B"], utc(2026, 12, 1, 10))
        self.assertEqual(posted["C"], utc(2026, 11, 30))
        self.assertIsNone(posted["D"])
        self.assertEqual(posted["E"], T0)
        self.assertEqual([j["id"] for j in self.jobs()][0], "E", "newest first, unknown dates last")

    def test_number_ids_stay_the_same_posting(self):
        self.lists[self.simplify] = [{**GOOD, "id": 101}]
        self.run_at(T0)
        s = self.run_at(T0 + 86400)
        self.assertEqual((s["new_ids"], s["closed_ids"]), ([], []), "a number id isn't new or closed the next day")
        self.assertEqual(self.jobs()[0]["id"], "101")
        self.assertEqual(self.jobs()[0]["first_seen"], T0)

    def test_duplicate_ids_and_duplicate_postings(self):
        self.lists[self.simplify] = [GOOD, {**GOOD, "title": "Hardware Intern"}, {**GOOD, "id": "Z"}]
        self.lists[self.vansh] = [{**GOOD, "id": "V1", "company_name": "CO", "title": "Firmware  Intern!"}]
        self.run_at()
        jobs = self.jobs()
        self.assertEqual([j["id"] for j in jobs], ["A"], "one card per posting and per id")
        self.assertEqual(jobs[0]["sources"], ["Simplify", "vanshb03"])

    def test_unicode_and_quotes(self):
        self.lists[self.simplify] = [{**GOOD, "company_name": 'Société "Ünïcode" <b>&</b>', "title": "Firmware Intern — 固件"}]
        self.run_at()
        self.assertEqual(self.jobs()[0]["company"], 'Société "Ünïcode" <b>&</b>')

    def test_many_postings(self):
        self.lists[self.simplify] = [{**GOOD, "id": f"id{i}", "title": f"Firmware Intern {i}"} for i in range(5000)]
        t = time.time()
        self.run_at()
        self.assertEqual(len(self.jobs()), 5000)
        self.assertLess(time.time() - t, 30)


class BrokenDownloads(Base):
    def test_list_is_html_or_404_or_not_a_list(self):
        for bad in (ValueError("Expecting value: line 1 (got <html>)"),
                    urllib.error.HTTPError("u", 404, "Not Found", {}, None), {"message": "moved"}):
            with self.subTest(bad=type(bad).__name__):
                self.lists[self.vansh] = bad
                s = self.run_at()
                self.assertEqual([l["ok"] for l in s["lists"]], [True, False])
                self.assertEqual(len(self.jobs()), 1)

    def test_both_lists_down_on_a_later_day_closes_nothing(self):
        self.run_at(T0)
        self.lists = {self.simplify: OSError("down"), self.vansh: OSError("down")}
        s = self.run_at(T0 + 86400)
        self.assertEqual(s["closed_ids"], [])
        self.assertEqual(self.jobs(), [])


class BrokenDataFiles(Base):
    def test_every_data_file_broken(self):
        for name, text in {"jobs.json": "<html>", "seen.json": "[1,2]", "closed.json": "[]", "details_cache.json": '{"A": "junk", "B": 5}',
                           "boards.json": '["gh|x"]', "status.json": "{"}.items():
            self.put(name, text)
        s = self.run_at()
        self.assertEqual(len(self.jobs()), 1)
        self.assertTrue(s["first_run"])

    def test_data_files_with_wrong_shapes_inside(self):
        self.put("jobs.json", json.dumps({"updated": "yesterday", "jobs": {"A": 1}}))
        self.put("seen.json", json.dumps({"A": 5, "B": {"first_seen": "x", "last_seen": "y", "sources": "Simplify"}}))
        self.put("closed.json", json.dumps({"C": "x", "D": {"closed": "z"}}))
        self.put("boards.json", json.dumps({"gh|co": "Co", "lever|x": {"company": "X"}}))
        s = self.run_at()
        self.assertEqual(len(self.jobs()), 1)
        self.assertEqual(self.jobs()[0]["first_seen"], T0)
        self.assertIsInstance(s["new_ids"], list)

    def test_empty_repo_first_run(self):
        self.assertFalse(os.path.exists(self.dir))
        s = self.run_at()
        self.assertTrue(s["first_run"])
        self.assertEqual(s["new_ids"], [])
        for name in ("jobs", "details_cache", "boards", "seen", "closed", "status"):
            self.assertTrue(os.path.exists(os.path.join(self.dir, name + ".json")), name)

    def test_bad_my_grad_falls_back(self):
        with mock.patch.dict(uj.CONFIG, {"my_grad": "May 2029"}):
            self.run_at()
        with open(os.path.join(self.dir, "jobs.json")) as f:
            self.assertEqual(json.load(f)["my_grad"], "2029-05")

    def test_soft_time_limit_hit_mid_reading(self):
        self.lists[self.simplify] = [{**GOOD, "id": f"id{i}", "title": f"Firmware Intern {i}"} for i in range(5)]
        uj._list_cache.clear()
        clock = itertools.count(0, 1000)              # every call to time() moves 1000 s
        with mock.patch.dict(os.environ, {"FETCH_BUDGET": "50", "SOFT_LIMIT_MIN": "45"}), \
                mock.patch.object(uj.time, "time", lambda: next(clock)), \
                mock.patch.object(uj, "fetch_text", lambda url, wd=None: ("Firmware intern. Python.", None)):
            s = uj.main(self.dir, now=T0)
        self.assertTrue(s["time_limit_hit"])
        self.assertLess(s["postings_read"], 5)
        self.assertEqual(len(self.jobs()), 5, "everything still saved")


class HugeOrOddText(unittest.TestCase):
    def test_huge_pages_stay_fast(self):
        for text in ("a" * 3_000_000, "word " * 600_000, "$" + "1," * 300_000, ("Contact: " + "Ab " * 50 + "\n") * 20000,
                     "graduating " * 200_000, "x@" * 500_000, "jane@" + "a" * 1_000_000 + ".com"):
            t = time.time()
            uj.extract(text, None)
            self.assertLess(time.time() - t, 5, text[:20])

    def test_emails_still_found(self):
        got = uj.extract("Reach out to (maria.lopez@acme.com), or careers@acme.com.", None)
        self.assertEqual(got["contacts"], ["maria.lopez@acme.com"])

    def test_dates_around_month_and_year_ends(self):
        self.assertEqual(uj.parse_deadline("February 29, 2028"), "2028-02-29")
        self.assertIsNone(uj.parse_deadline("February 29, 2027"))
        self.assertEqual(uj.parse_deadline("December 31, 2026"), "2026-12-31")
        self.assertEqual(uj.parse_deadline("12/31/26"), "2026-12-31")
        self.assertEqual(uj.parse_deadline("Jan 1st, 2027"), "2027-01-01")
        w = uj.grad_window("Graduating before January 2029.")
        self.assertEqual(w["max"], "2028-12", "month before January wraps to December")
        w = uj.grad_window("Graduating after December 2028.")
        self.assertEqual(w["min"], "2029-01")
        self.assertTrue(uj.grad_fits(uj.grad_window("Expected graduation May 2029"), "2029-05"), "exact month fits")

    def test_text_none_and_empty(self):
        for t in (None, "", "   "):
            self.assertEqual(uj.extract(t, None)["restrictions"], [])
            self.assertIsNone(uj.grad_window(t))


class IssueWithOddData(unittest.TestCase):
    def test_junk_jobs_dont_break_the_alert(self):
        doc = {"jobs": [None, "x", {"id": "a", "skills": ["1", "2", "3", "4"], "fit": "high", "locations": [None, "Austin, TX"],
                                    "url": 5, "title": None, "company": None, "grad_window": "2028"},
                        {"id": "b", "skills": ["1", "2", "3", "4"], "fit": 9, "title": "T", "company": "C", "url": "https://x.com/b"}]}
        got = di.pick(doc, {"new_ids": ["a", "b"]}, {"alerts": {"min_skills": 4}})
        self.assertEqual([j["id"] for j in got], ["b", "a"])
        title, body = di.build_issue(got, {"alerts": {}}, "o/r", "o")
        self.assertIn("2 new postings", body)
        self.assertEqual(di.pick({"jobs": {"a": 1}}, {"new_ids": ["a"]}, {}), [])
        self.assertEqual(di.pick(None, None, {}), [])


if __name__ == "__main__":
    unittest.main()
