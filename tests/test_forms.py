import unittest

from formrunner.forms import Page, canonical_url, ensure_supported, parse_form
from helpers import URL, html, question


class FormsTests(unittest.TestCase):
    def test_canonicalizes_response_url_and_query(self):
        self.assertEqual(canonical_url(URL.replace("viewform", "formResponse") + "?pli=1"), URL)

    def test_rejects_other_hosts(self):
        for value in ["https://docs.google.com.evil.invalid/forms/d/e/abc/viewform", "http://docs.google.com/forms/d/e/abc/viewform", "https://forms.gle/abc", "file:///tmp/form"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                canonical_url(value)

    def test_discovers_required_and_exact_choices(self):
        form = parse_form(URL, html([question(), question(102, "Payment", 3, ["PAYPAL", "APPLE PAY "])]))
        self.assertEqual(form.questions[0].entry, "entry.101")
        self.assertTrue(form.questions[0].required)
        self.assertEqual(form.questions[1].choices[-1], "APPLE PAY ")
        self.assertEqual(form.hidden["fbzx"], "TOKEN")
        ensure_supported(form)

    def test_changed_questions_change_fingerprint(self):
        before = parse_form(URL, html())
        after = parse_form(URL, html([question(label="Your first name")]))
        self.assertNotEqual(before.fingerprint, after.fingerprint)
        self.assertEqual(before.key, after.key)

    def test_dynamic_tokens_do_not_change_fingerprint(self):
        self.assertEqual(parse_form(URL, html()).fingerprint, parse_form(URL, html().replace('value="TOKEN"', 'value="NEW"')).fingerprint)

    def test_scripts_do_not_count_as_confirmation(self):
        page = Page('<script>Submission received.</script><style>Submission received.</style><p>Please fill the form</p>')
        self.assertEqual(page.text, "Please fill the form")

    def test_blocks_native_dates_and_grids(self):
        for kind in (7, 9, 10, 13):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                ensure_supported(parse_form(URL, html([question(kind=kind)])))

    def test_blocks_custom_validation(self):
        with self.assertRaisesRegex(ValueError, "validation"):
            ensure_supported(parse_form(URL, html([question(validation=[[1, 2, ["x"]]])])))

    def test_blocks_sections_and_branching(self):
        with self.assertRaisesRegex(ValueError, "Multi-page"):
            ensure_supported(parse_form(URL, html([question(), [999, "Next section", None, 8]])))
        branched = question(kind=2, choices=["YES", "NO"])
        branched[4][0][1][0][2] = 123
        with self.assertRaisesRegex(ValueError, "Branching"):
            ensure_supported(parse_form(URL, html([branched])))

    def test_blocks_missing_action_and_email_collection(self):
        with self.assertRaises(ValueError):
            ensure_supported(parse_form(URL, html().replace("/formResponse", "/closed")))
        with self.assertRaisesRegex(ValueError, "email collection"):
            ensure_supported(parse_form(URL, html() + '<input name="emailAddress">'))

    def test_missing_schema_fails_clearly(self):
        with self.assertRaisesRegex(ValueError, "schema"):
            parse_form(URL, "<html>Sign in</html>")
