"""The daily "New EE internships" issue: who gets listed, what the body says, and the GitHub calls.

GitHub is faked: FakeGitHub records every request instead of sending it.
"""
import io
import json
import os
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from unittest import mock

from helpers import load

di = load("daily_issue")

CFG = {"alerts": {"enabled": True, "min_skills": 4, "skip_restricted": True, "mention_owner": True, "max_listed": 2}}


def job(id, n_skills, fit=None, restrictions=(), **kw):
    j = {"id": id, "company": f"Co {id}", "title": f"Hardware Intern {id}", "url": f"https://example.com/jobs/{id}",
         "locations": ["Austin, TX"], "skills": [f"s{i}" for i in range(n_skills)], "restrictions": list(restrictions),
         "fit": fit if fit is not None else n_skills}
    j.update(kw)
    return j


class Pick(unittest.TestCase):
    def test_only_new_with_enough_skills(self):
        doc = {"jobs": [job("a", 5), job("b", 3), job("c", 6, restrictions=["Security clearance"]), job("d", 4, fit=9), job("e", 8)]}
        got = di.pick(doc, {"new_ids": ["a", "b", "c", "d"]}, CFG)
        self.assertEqual([j["id"] for j in got], ["d", "a"], "best fit first; old, low-match and restricted ones left out")

    def test_restricted_kept_when_asked(self):
        cfg = {"alerts": {**CFG["alerts"], "skip_restricted": False}}
        got = di.pick({"jobs": [job("c", 6, restrictions=["x"])]}, {"new_ids": ["c"]}, cfg)
        self.assertEqual(len(got), 1)


class Body(unittest.TestCase):
    def test_body(self):
        jobs = [job("a", 5, pay="$40/hr", deadline="March 1, 2027", grad_window={"text": "Dec 2027 – Jun 2029"}, grad_fit=True),
                job("b", 4, no_sponsorship=True), job("c", 4)]
        title, body = di.build_issue(jobs, CFG, "aayush/internships", "aayush", datetime(2027, 1, 5, tzinfo=timezone.utc))
        self.assertEqual(title, "New EE internships for Jan 5: 3 with 4+ skill matches")
        self.assertTrue(title.startswith(di.TITLE_PREFIX))
        self.assertIn("- **Co a**: [Hardware Intern a](https://example.com/jobs/a) · fit 5 · 5 skills · Austin, TX · $40/hr · deadline March 1, 2027 · grad Dec 2027 – Jun 2029 (fits)", body)
        self.assertIn("says no sponsorship", body)
        self.assertIn("…and 1 more on the board.", body)
        self.assertNotIn("Co c", body)
        self.assertIn("https://aayush.github.io/internships/", body)
        self.assertTrue(body.rstrip().endswith("cc @aayush"))

    def test_nothing_to_send(self):
        self.assertIsNone(di.build_issue([], CFG))

    def test_text_from_postings_cant_break_markdown_or_ping(self):
        bad = job("x", 4, title="Intern [click](http://evil) @someone", company="**Co**", url="javascript:alert(1)")
        _, body = di.build_issue([bad], CFG, "o/r", None)
        self.assertNotIn("[click](", body)
        self.assertIn("\\[click\\]", body)
        self.assertNotIn("@someone", body)
        self.assertNotIn("javascript:", body)
        self.assertIn("\\*\\*Co\\*\\*", body)

    def test_user_pages_repo(self):
        self.assertEqual(di.site_url("Aayush/aayush.github.io"), "https://aayush.github.io/")


class FakeGitHub:
    def __init__(self, open_issues=(), fail_with=None):
        self.open_issues = list(open_issues)
        self.calls = []
        self.fail_with = fail_with

    def __call__(self, req, timeout=30):
        body = json.loads(req.data) if req.data else None
        self.calls.append((req.get_method(), req.full_url, body, dict(req.header_items())))
        if self.fail_with:
            raise urllib.error.HTTPError(req.full_url, self.fail_with, "x", {}, io.BytesIO(b"{}"))
        if req.get_method() == "GET":
            out = self.open_issues
        elif req.get_method() == "POST":
            out = {"number": 42}
        else:
            out = {}
        return io.BytesIO(json.dumps(out).encode())


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        os.makedirs(os.path.join(root, "data"))
        self.root = root
        self.write("config.json", {"alerts": {"enabled": True, "min_skills": 4}})
        self.write("data/jobs.json", {"jobs": [job("a", 5), job("b", 2)]})
        self.write("data/status.json", {"new_ids": ["a", "b"], "first_run": False})
        self.quiet = mock.patch.object(di, "log", lambda *a: None)
        self.quiet.start()
        self.env = {"GITHUB_TOKEN": "t0ken", "GITHUB_REPOSITORY": "aayush/internships", "GITHUB_REPOSITORY_OWNER": "aayush"}

    def tearDown(self):
        self.quiet.stop()
        self.tmp.cleanup()

    def write(self, name, obj):
        with open(os.path.join(self.root, name), "w") as f:
            json.dump(obj, f)

    def test_closes_yesterday_then_opens_today(self):
        gh = FakeGitHub(open_issues=[
            {"number": 7, "title": "New EE internships for Jan 4: 2 with 4+ skill matches"},
            {"number": 8, "title": "Something else the bot made"},
            {"number": 9, "title": "New EE internships for a PR", "pull_request": {}},
        ])
        self.assertEqual(di.run(self.root, self.env, gh), "opened")
        methods = [(m, u.split("/repos/")[1]) for m, u, _, _ in gh.calls]
        self.assertEqual(methods[0][0], "GET")
        self.assertIn("creator=github-actions%5Bbot%5D", methods[0][1])
        self.assertEqual(methods[1], ("PATCH", "aayush/internships/issues/7"))
        self.assertEqual(methods[2], ("POST", "aayush/internships/issues"))
        self.assertEqual(len(gh.calls), 3, "only yesterday's alert is closed")
        self.assertEqual(gh.calls[1][2], {"state": "closed", "state_reason": "completed"})
        post = gh.calls[2][2]
        self.assertIn("Co a", post["body"])
        self.assertNotIn("Co b", post["body"])
        self.assertEqual(gh.calls[2][3]["Authorization"], "Bearer t0ken")

    def test_no_matches_closes_but_opens_nothing(self):
        self.write("data/status.json", {"new_ids": ["b"]})
        gh = FakeGitHub(open_issues=[{"number": 3, "title": "New EE internships for Jan 4: 1 with 4+ skill matches"}])
        self.assertEqual(di.run(self.root, self.env, gh), "none")
        self.assertEqual([c[0] for c in gh.calls], ["GET", "PATCH"])

    def test_first_run_sends_nothing(self):
        self.write("data/status.json", {"new_ids": ["a"], "first_run": True})
        gh = FakeGitHub()
        self.assertEqual(di.run(self.root, self.env, gh), "first-run")
        self.assertEqual([c[0] for c in gh.calls], ["GET"])

    def test_turned_off(self):
        self.write("config.json", {"alerts": {"enabled": False}})
        gh = FakeGitHub()
        self.assertEqual(di.run(self.root, self.env, gh), "off")
        self.assertEqual(gh.calls, [])

    def test_no_token_outside_actions(self):
        self.assertEqual(di.run(self.root, {}, FakeGitHub()), "no-token")

    def test_issues_turned_off_in_repo(self):
        self.assertEqual(di.run(self.root, self.env, FakeGitHub(fail_with=410)), "issues-off")

    def test_other_errors_fail_the_step(self):
        with self.assertRaises(urllib.error.HTTPError):
            di.run(self.root, self.env, FakeGitHub(fail_with=403))


if __name__ == "__main__":
    unittest.main()
