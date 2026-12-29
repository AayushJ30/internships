"""Checks on your real config.json and the two workflow files, so a typo fails here instead of in the daily run."""
import json
import os
import re
import unittest

from helpers import ROOT, read


class RealConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = json.loads(read(os.path.join(ROOT, "config.json")))

    def test_regexes_compile(self):
        c = self.cfg
        re.compile(c["title_regex"])
        re.compile(c.get("exclude_title_regex", "$^"))
        for s in c["skills"]:
            self.assertTrue(s["label"])
            for p in s["patterns"]:
                re.compile(p)

    def test_season_and_grad(self):
        self.assertRegex(self.cfg["season"], r"^(Summer|Fall|Spring|Winter) 20\d\d$")
        self.assertRegex(self.cfg.get("my_grad", "2029-05"), r"^20\d\d-(0[1-9]|1[0-2])$")

    def test_fit_weights_are_numbers(self):
        f = self.cfg.get("fit", {})
        for k in ("per_skill", "state_bonus", "remote_bonus", "grad_fit_bonus", "grad_miss_penalty"):
            if k in f:
                self.assertIsInstance(f[k], (int, float), k)
        for s in f.get("preferred_states", []):
            self.assertRegex(s, r"^[A-Z]{2}$", "preferred_states are 2-letter codes like IL")

    def test_alerts_and_resumes(self):
        a = self.cfg.get("alerts", {})
        self.assertIsInstance(a.get("min_skills", 4), int)
        self.assertTrue(all(isinstance(r, str) and r.strip() for r in self.cfg.get("resumes", [])))

    def test_lists_and_boards(self):
        for s in self.cfg["list_sources"]:
            self.assertTrue(s["url"].startswith("https://"))
        for b in self.cfg.get("extra_boards", []):
            self.assertRegex(b["board"], r"^(gh|lever|ashby)\|[^|]+$|^wd\|[^|]+\|[^|]+$")
            self.assertTrue(b["company"])


class Workflows(unittest.TestCase):
    def wf(self, name):
        text = read(os.path.join(ROOT, ".github", "workflows", name))
        self.assertNotIn("\t", text, "YAML can't use tabs")
        try:
            import yaml
        except ImportError:
            return text, None
        return text, yaml.safe_load(text)

    def test_update_jobs_workflow(self):
        text, y = self.wf("update-jobs.yml")
        for needed in ("contents: write", "issues: write", "timeout-minutes: 60", "group: update-jobs",
                       "python scripts/update_jobs.py", "python scripts/daily_issue.py", "GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}", "workflow_dispatch"):
            self.assertIn(needed, text)
        push = text.index("\n          git push")
        self.assertLess(text.index("python scripts/update_jobs.py"), push)
        self.assertLess(push, text.index("python scripts/daily_issue.py"), "save the data before the alert")
        if y:
            on = y.get("on", y.get(True))
            self.assertEqual(on["schedule"][0]["cron"], "17 11 * * *")
            self.assertEqual(y["permissions"], {"contents": "write", "issues": "write"})
            steps = y["jobs"]["update"]["steps"]
            self.assertEqual(steps[-1]["env"]["GITHUB_TOKEN"], "${{ secrets.GITHUB_TOKEN }}")

    def test_tests_workflow(self):
        text, y = self.wf("tests.yml")
        self.assertIn("python -m unittest discover -s tests", text)
        self.assertIn("node tests/page_test.cjs", text)
        if y:
            on = y.get("on", y.get(True))
            self.assertIn("push", on)
            self.assertEqual(set(y["jobs"]), {"python", "page"})


if __name__ == "__main__":
    unittest.main()
