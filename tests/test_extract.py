"""Rules that read posting text: sample postings in tests/samples with expected results."""
import json
import os
import unittest

from helpers import HERE, load, read

uj = load("update_jobs")
SAMPLES = os.path.join(HERE, "samples")


class SamplePostings(unittest.TestCase):
    def test_every_sample(self):
        expected = json.loads(read(os.path.join(SAMPLES, "expected.json")))
        self.assertGreaterEqual(len(expected), 6)
        for name, want in expected.items():
            with self.subTest(sample=name):
                got = uj.extract(read(os.path.join(SAMPLES, name)), None)
                for key, value in want.items():
                    if key == "skills_include":
                        for s in value:
                            self.assertIn(s, got["skills"], f"{name}: skill {s!r} missing, got {got['skills']}")
                    else:
                        self.assertEqual(got[key], value, f"{name}: {key}")

    def test_every_sample_has_expectations(self):
        expected = json.loads(read(os.path.join(SAMPLES, "expected.json")))
        txt = {f for f in os.listdir(SAMPLES) if f.endswith(".txt")}
        self.assertEqual(txt, set(expected), "every .txt sample needs an entry in expected.json")


class WorkAuth(unittest.TestCase):
    def r(self, text):
        return uj.extract(text, None)

    def test_citizen_required(self):
        self.assertIn("U.S. citizen / green card required", self.r("Applicants must be US citizens.")["restrictions"])
        self.assertIn("U.S. citizen / green card required", self.r("U.S. citizenship is required for this role.")["restrictions"])
        self.assertIn("U.S. citizen / green card required", self.r("Only green card holders are eligible.")["restrictions"])

    def test_eeo_lines_are_not_requirements(self):
        for t in ["We consider all applicants without regard to citizenship status.",
                  "Equal opportunity employer: race, religion, citizenship status, and other protected characteristics.",
                  "We do not discriminate on the basis of citizenship status."]:
            self.assertEqual(self.r(t)["restrictions"], [], t)

    def test_work_authorization_lines_dont_count(self):
        t = "Candidates must be authorized to work in the US; US citizens, permanent residents, or F-1 students on CPT are eligible."
        self.assertEqual(self.r(t)["restrictions"], [])

    def test_export_control_is_a_note_not_a_restriction(self):
        got = self.r("This role is subject to export control regulations and may need an export license.")
        self.assertTrue(got["export_note"])
        self.assertEqual(got["restrictions"], [])

    def test_itar_and_clearance(self):
        got = self.r("ITAR: applicants must be U.S. persons. A top secret clearance is required.")
        self.assertIn("Export-control (ITAR / U.S. person)", got["restrictions"])
        self.assertIn("Security clearance", got["restrictions"])

    def test_no_sponsorship(self):
        for t in ["We are unable to sponsor visas.", "Candidates must work without sponsorship.",
                  "Sponsorship is not available for this position.", "We will not provide visa sponsorship."]:
            self.assertTrue(self.r(t)["no_sponsorship"], t)
        self.assertFalse(self.r("We sponsor visas for great candidates.")["no_sponsorship"])

    def test_cpt_opt(self):
        self.assertTrue(self.r("Open to students on OPT or CPT.")["opt_cpt_mentioned"])
        self.assertFalse(self.r("Optimize power for our chips.")["opt_cpt_mentioned"])


class PayDeadlineContacts(unittest.TestCase):
    def test_pay(self):
        self.assertEqual(uj.extract("The pay range is $28.50 to $45.00 per hour.", None)["pay"], "$28.50 to $45.00 per hour")
        self.assertIsNone(uj.extract("We raised $50 million last year.", None)["pay"])
        self.assertEqual(uj.extract("anything", "$40/hr")["pay"], "$40/hr")

    def test_deadline_parsing(self):
        cases = {"March 15, 2027": "2027-03-15", "Mar. 15th 2027": "2027-03-15", "Sept 2, 2027": "2027-09-02",
                 "3/15/2027": "2027-03-15", "1/31/27": "2027-01-31", "February 30, 2027": None,
                 "13/01/2027": None, "Spring 1, 2027": None, "": None, None: None, "March 15, 1999": None}
        for s, want in cases.items():
            with self.subTest(s=s):
                self.assertEqual(uj.parse_deadline(s), want)

    def test_deadline_in_text(self):
        got = uj.extract("Applications close: November 1, 2026. Apply soon.", None)
        self.assertEqual((got["deadline"], got["deadline_iso"]), ("November 1, 2026", "2026-11-01"))

    def test_contacts_skip_generic_mailboxes(self):
        got = uj.extract("Email careers@acme.com or privacy@acme.com. University recruiter: Maria Lopez (mlopez@acme.com)", None)
        self.assertEqual(got["contacts"], ["Maria Lopez", "mlopez@acme.com"])


class GradWindow(unittest.TestCase):
    CASES = {
        "Expected graduation between December 2027 and June 2029.": ("2027-12", "2029-06"),
        "Graduating in 2028.": ("2028-01", "2028-12"),
        "Must be graduating in 2028 or 2029.": ("2028-01", "2029-12"),
        "Class of 2029 students only.": ("2029-01", "2029-12"),
        "Graduation date of May 2028 or later": ("2028-05", None),
        "Students graduating after December 2027": ("2028-01", None),
        "Graduating no earlier than December 2027.": ("2027-12", None),
        "Graduating before June 2029.": (None, "2029-05"),
        "Expected graduation by May 2029.": (None, "2029-05"),
        "Expected graduation date: 12/2027 - 05/2029": ("2027-12", "2029-05"),
        "Expected graduation Fall 2028": ("2028-12", "2028-12"),
        "Graduating in Spring 2029 or later.": ("2029-05", None),
        "Graduation 2027-2029": ("2027-01", "2029-12"),
        "Students graduating in 2028 for our Summer 2027 internship": ("2028-01", "2028-12"),
        "Expected graduation in May 2028.": ("2028-05", "2028-05"),
        "Undergraduate students in Electrical Engineering.": None,
        "Recent graduates within the past 12 months.": None,
        "We were founded in 2015. Graduates welcome.": None,
    }

    def test_cases(self):
        for text, want in self.CASES.items():
            with self.subTest(text=text):
                w = uj.grad_window(text)
                if want is None:
                    self.assertIsNone(w)
                else:
                    self.assertIsNotNone(w)
                    self.assertEqual((w["min"], w["max"]), want)
                    self.assertTrue(w["text"])

    def test_fits_may_2029(self):
        my = "2029-05"
        cases = [((("2027-12", "2029-06")), True), (("2028-01", "2028-12"), False), (("2029-01", "2029-12"), True),
                 (("2028-05", None), True), ((None, "2029-04"), False), (("2029-06", None), False), ((None, "2029-05"), True)]
        for (lo, hi), want in cases:
            with self.subTest(lo=lo, hi=hi):
                self.assertEqual(uj.grad_fits({"min": lo, "max": hi}, my), want)
        self.assertIsNone(uj.grad_fits(None, my))

    def test_window_text(self):
        self.assertEqual(uj.window_text({"min": "2027-12", "max": "2029-06"}), "Dec 2027 – Jun 2029")
        self.assertEqual(uj.window_text({"min": "2028-01", "max": "2028-12"}), "2028")
        self.assertEqual(uj.window_text({"min": "2027-01", "max": "2029-12"}), "2027 – 2029")
        self.assertEqual(uj.window_text({"min": "2028-05", "max": None}), "May 2028 or later")
        self.assertEqual(uj.window_text({"min": None, "max": "2029-05"}), "May 2029 or earlier")


class LocationsAndFit(unittest.TestCase):
    def test_is_us(self):
        self.assertTrue(uj.is_us(["Austin, TX"]))
        self.assertTrue(uj.is_us(["Remote"]))
        self.assertTrue(uj.is_us(["Champaign, Illinois"]))
        self.assertFalse(uj.is_us(["Remote - Europe"]))
        self.assertFalse(uj.is_us(["Toronto, Canada"]))
        self.assertTrue(uj.is_us(["London, UK", "Boston, MA"]))

    def test_states_of(self):
        self.assertEqual(uj.states_of(["Chicago, IL", "Austin, Texas", "Remote in USA"]), ({"IL", "TX"}, True))
        self.assertEqual(uj.states_of(["SF"]), ({"CA"}, False))

    def test_fit_score_uses_config_weights(self):
        f = uj.CONFIG["fit"]
        score, parts = uj.fit_of(["a", "b", "c"], ["Chicago, IL"], True)
        self.assertEqual(score, 3 * f["per_skill"] + f["state_bonus"] + f["grad_fit_bonus"])
        self.assertEqual(parts[0], "3 skills")
        score, _ = uj.fit_of(["a"], ["Remote"], False)
        self.assertEqual(score, f["per_skill"] + f["remote_bonus"] + f["grad_miss_penalty"])
        score, parts = uj.fit_of([], ["Austin, TX"], None)
        self.assertEqual((score, parts), (0, ["0 skills"]))

    def test_fit_weights_can_change(self):
        old = dict(uj.CONFIG["fit"])
        try:
            uj.CONFIG["fit"].update(per_skill=2.5, state_bonus=0)
            self.assertEqual(uj.fit_of(["a", "b"], ["Chicago, IL"], None)[0], 5)
        finally:
            uj.CONFIG["fit"].clear()
            uj.CONFIG["fit"].update(old)

    def test_old_cache_entries_are_upgraded(self):
        old = {"have_text": True, "restrictions": [], "no_sponsorship": False, "opt_cpt_mentioned": False, "pay": None,
               "deadline": "April 1, 2027", "grad_year": "2028", "contacts": [], "skills": ["Python"]}
        c = uj.upgrade_cached(old)
        self.assertEqual(c["deadline_iso"], "2027-04-01")
        self.assertEqual((c["grad_window"]["min"], c["grad_window"]["max"]), ("2028-01", "2028-12"))
        self.assertFalse(c["export_note"])


if __name__ == "__main__":
    unittest.main()
