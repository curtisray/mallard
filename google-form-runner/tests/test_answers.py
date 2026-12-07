from datetime import date
import unittest

from formrunner.answers import generate_answers, infer, validate_rule
from formrunner.forms import parse_form
from helpers import URL, html, question


class AnswersTests(unittest.TestCase):
    def make(self, *questions):
        return parse_form(URL, html(list(questions)))

    def test_known_labels(self):
        cases = {"FULL NAME:": "full_name", "PHONE NUMBER:": "phone", "EMAIL ADDRESS:": "email",
                 "DATE FOR A VIEW:": "view_date", "TIME FOR A VIEW:": "view_time",
                 "PREFERRED DATE TO MOVE IN:": "move_date", "HOW LONG HAVE YOU LIVED IN YOUR CURRENT ADDRESS:": "tenure",
                 "REASON FOR MOVING:": "reason", "HOW MANY PEOPLE WILL BE LIVING IN THE UNIT": "household_size"}
        for label, expected in cases.items():
            with self.subTest(label=label):
                self.assertEqual(infer(label), expected)

    def test_consistent_profile_and_no_test_labels(self):
        form = self.make(question(101, "Full name"), question(102, "Email"), question(103, "Viewing date"),
                         question(104, "Move-in date"), question(105, "Number of occupants"),
                         question(106, "Marital status", 3, ["SINGLE", "MARRIED", "ENGAGED", "COMPLICATED"]))
        for seed in range(100):
            row = generate_answers(form, {}, seed, date(2026, 12, 7))
            self.assertTrue(row["entry.102"].endswith(".invalid"))
            self.assertGreater(row["entry.104"], row["entry.103"])
            if row["entry.106"] in ("MARRIED", "ENGAGED"):
                self.assertGreaterEqual(int(row["entry.105"]), 2)
            self.assertNotIn("TEST", row["entry.101"])

    def test_reproducible(self):
        form = self.make(question())
        self.assertEqual(generate_answers(form, {}, 123), generate_answers(form, {}, 123))

    def test_unknown_required_needs_override_optional_omitted(self):
        with self.assertRaisesRegex(ValueError, "Unrecognized required"):
            generate_answers(self.make(question(label="Favorite constellation")), {}, 1)
        form = self.make(question(required=False, label="Favorite constellation"))
        self.assertEqual(generate_answers(form, {}, 1), {})

    def test_exact_choice_value_and_weighted_override(self):
        form = self.make(question(kind=3, choices=["PAYPAL", "APPLE PAY "]))
        rules = {"entry.101": {"choices": ["PAYPAL", "APPLE PAY "], "weights": [0, 1]}}
        self.assertEqual(generate_answers(form, rules, 1)["entry.101"], "APPLE PAY ")
        with self.assertRaisesRegex(ValueError, "exact form choices"):
            generate_answers(form, {"entry.101": {"value": "APPLE PAY"}}, 1)

    def test_checkbox_lists_and_repeated_values(self):
        form = self.make(question(kind=4, choices=["A", "B", "C"]))
        self.assertEqual(generate_answers(form, {"entry.101": {"value": ["A", "B"]}}, 1)["entry.101"], ["A", "B"])
        with self.assertRaises(ValueError):
            generate_answers(form, {"entry.101": {"value": ["A", "A"]}}, 1)

    def test_consent_never_auto_affirms(self):
        form = self.make(question(label="I hereby certify and authorize checks", kind=3, choices=["YES", "NO"]))
        self.assertEqual(generate_answers(form, {}, 1)["entry.101"], "NO")
        form = self.make(question(label="I agree to the terms", kind=4, choices=["I agree"]))
        with self.assertRaisesRegex(ValueError, "Explicit answer rule"):
            generate_answers(form, {}, 1)

    def test_invalid_rules(self):
        q = self.make(question()).questions[0]
        for rule in [{}, {"value": "a", "generator": "email"}, {"generator": "unknown"},
                     {"skip": True}, {"choices": []}, {"choices": ["a"], "weights": [-1]},
                     {"choices": ["a"], "weights": [float("inf")]}, {"choices": ["a"], "weights": [float("nan")]}]:
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                validate_rule(q, rule)

    def test_nonexistent_override_field_is_error(self):
        with self.assertRaisesRegex(ValueError, "nonexistent"):
            generate_answers(self.make(question()), {"entry.999": {"value": "x"}}, 1)
