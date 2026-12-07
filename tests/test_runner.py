from datetime import date, datetime, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from formrunner.config import DEFAULTS, load_config
from formrunner.forms import parse_form
from formrunner.runner import approve, check_approval, day_slots, plan_day, post_response, run_tick
from formrunner.storage import Store, worker_lock
from helpers import URL, html, question


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.config_path = self.path / "config.local.json"
        self.config_path.write_text(json.dumps({**DEFAULTS, "form_url": URL}))
        self.config = load_config(self.config_path)
        self.form = parse_form(URL, html())
        self.store = Store(self.path / "queue.sqlite3")

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_500_spaced_slots(self):
        slots = day_slots(self.config, date(2026, 12, 7))
        self.assertEqual(len(slots), 500)
        self.assertAlmostEqual(slots[1] - slots[0], 172.8, places=4)
        start = datetime(2026, 12, 7, tzinfo=timezone.utc).timestamp()
        self.assertGreater(slots[0], start)
        self.assertLess(slots[-1], start + 86400)

    def test_daylight_saving_uses_elapsed_day_length(self):
        self.config.data["timezone"] = "America/Los_Angeles"
        spring = day_slots(self.config, date(2026, 3, 8))
        autumn = day_slots(self.config, date(2026, 11, 1))
        self.assertAlmostEqual(spring[1] - spring[0], 23 * 3600 / 500, places=4)
        self.assertAlmostEqual(autumn[1] - autumn[0], 25 * 3600 / 500, places=4)

    def test_plan_is_persistent_and_daily_target_is_not_reset(self):
        at = day_slots(self.config, date(2026, 12, 7))[0]
        plan_day(self.store, self.config, self.form, at)
        first = self.store.export()
        plan_day(self.store, self.config, self.form, at)
        self.assertEqual(first, self.store.export())
        self.assertEqual(len(first), 500)
        self.config.data["daily_target"] = 600
        with self.assertRaisesRegex(ValueError, "cannot be reset"):
            plan_day(self.store, self.config, self.form, at)
        self.assertEqual(len(self.store.export()), 500)

    def test_downtime_skips_old_slots_and_does_not_burst(self):
        slots = day_slots(self.config, date(2026, 12, 7))
        plan_day(self.store, self.config, self.form, slots[0])
        self.store.expire(slots[100] + 1, 3600)
        rows = self.store.export()
        self.assertEqual(sum(row["status"] == "skipped" for row in rows), 100)
        self.assertEqual(self.store.due(slots[100] + 1)["slot"], 101)

    def test_restart_marks_in_flight_as_uncertain(self):
        self.store.plan("2026-12-07", "sig", [(1, 100, {})])
        self.store.mark(self.store.due(100), "sending", 100)
        self.store.recover(101)
        self.assertEqual(self.store.problems()[0]["status"], "uncertain")
        self.assertIsNone(self.store.due(102))

    def test_unknown_job_cannot_be_resolved(self):
        with self.assertRaisesRegex(ValueError, "No uncertain"):
            self.store.resolve("2026-12-07", 1, "confirmed", 1)

    def test_resolve_never_requeues(self):
        self.store.plan("2026-12-07", "sig", [(1, 100, {})])
        self.store.mark(self.store.due(100), "uncertain", 101)
        self.store.resolve("2026-12-07", 1, "skipped", 102)
        self.assertFalse(self.store.problems())
        self.assertIsNone(self.store.due(103))

    def test_lock_blocks_second_worker_and_releases(self):
        lock = self.path / "worker.lock"
        with worker_lock(lock):
            with self.assertRaises(ValueError):
                with worker_lock(lock):
                    self.fail("Second worker acquired lock")
        with worker_lock(lock):
            pass

    def test_approval_tracks_schema_and_config(self):
        with self.assertRaisesRegex(ValueError, "approve"):
            check_approval(self.config, self.form)
        approve(self.config, self.form)
        check_approval(self.config, self.form)
        changed = parse_form(URL, html([question(label="First name")]))
        with self.assertRaisesRegex(ValueError, "questions changed"):
            check_approval(self.config, changed)
        self.config.data["daily_target"] = 400
        with self.assertRaisesRegex(ValueError, "Configuration changed"):
            check_approval(self.config, self.form)

    def test_tick_confirms_only_once_and_persists(self):
        approve(self.config, self.form)
        at = day_slots(self.config, date(2026, 12, 7))[0]
        posts = []
        def post(form, payload):
            posts.append(payload)
            return "confirmed", None
        with patch("sys.stdout", new=io.StringIO()):
            self.assertTrue(run_tick(self.store, self.config, self.form, at, fetch=lambda _: self.form, post=post, clock=lambda: at))
            self.assertFalse(run_tick(self.store, self.config, self.form, at, fetch=lambda _: self.form, post=post, clock=lambda: at))
        self.assertEqual(len(posts), 1)
        self.assertEqual(self.store.export()[0]["status"], "confirmed")

    def test_tick_uncertain_blocks_future_posts(self):
        approve(self.config, self.form)
        slots = day_slots(self.config, date(2026, 12, 7))
        with patch("sys.stdout", new=io.StringIO()):
            with self.assertRaisesRegex(ValueError, "Worker stopped"):
                run_tick(self.store, self.config, self.form, slots[0], fetch=lambda _: self.form,
                         post=lambda *_: ("uncertain", "timeout"), clock=lambda: slots[0])
        with self.assertRaisesRegex(ValueError, "Unresolved"):
            run_tick(self.store, self.config, self.form, slots[1])

    def test_schema_change_prevents_post(self):
        approve(self.config, self.form)
        at = day_slots(self.config, date(2026, 12, 7))[0]
        changed = parse_form(URL, html([question(label="Last name")]))
        with self.assertRaisesRegex(ValueError, "questions changed"):
            run_tick(self.store, self.config, self.form, at, fetch=lambda _: changed,
                     post=lambda *_: self.fail("Must not post"), clock=lambda: at)
        self.assertEqual(self.store.export()[0]["status"], "pending")

    def test_slow_preflight_skips_late_job(self):
        approve(self.config, self.form)
        at = day_slots(self.config, date(2026, 12, 7))[0]
        result = run_tick(self.store, self.config, self.form, at, fetch=lambda _: self.form,
                          post=lambda *_: self.fail("Must not post"), clock=lambda: at + 121)
        self.assertFalse(result)
        self.assertEqual(self.store.export()[0]["status"], "skipped")

    def test_post_error_does_not_requeue(self):
        approve(self.config, self.form)
        at = day_slots(self.config, date(2026, 12, 7))[0]
        def error(*_):
            raise RuntimeError("unexpected")
        with self.assertRaises(RuntimeError):
            run_tick(self.store, self.config, self.form, at, fetch=lambda _: self.form, post=error, clock=lambda: at)
        self.assertEqual(self.store.export()[0]["status"], "uncertain")


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.form = parse_form(URL, html())

    def response(self, body):
        response = io.BytesIO(body.encode())
        response.geturl = lambda: self.form.submit_url
        return response

    def test_success_requires_visible_confirmation_without_form(self):
        with patch("formrunner.runner.urlopen", return_value=self.response("<p>Submission received.</p>")) as open_url:
            self.assertEqual(post_response(self.form, {"entry.101": "Olivia Bennett"}), ("confirmed", None))
            self.assertIn(b"entry.101=Olivia+Bennett", open_url.call_args.args[0].data)
        with patch("formrunner.runner.urlopen", return_value=self.response(html())):
            self.assertEqual(post_response(self.form, {})[0], "uncertain")
        with patch("formrunner.runner.urlopen", return_value=self.response("<p>Submission received.</p><form action='/formResponse'></form>")):
            self.assertEqual(post_response(self.form, {})[0], "uncertain")

    def test_checkbox_payload_repeats_the_key(self):
        with patch("formrunner.runner.urlopen", return_value=self.response("<p>Submission received.</p>")) as open_url:
            post_response(self.form, {"entry.101": ["A", "B"]})
            self.assertIn(b"entry.101=A&entry.101=B", open_url.call_args.args[0].data)

    def test_network_error_is_uncertain_and_never_retried(self):
        with patch("formrunner.runner.urlopen", side_effect=URLError("timeout")) as open_url:
            self.assertEqual(post_response(self.form, {})[0], "uncertain")
            self.assertEqual(open_url.call_count, 1)

    def test_rate_limit_rejected_server_failure_uncertain(self):
        for code, status in [(429, "rejected"), (400, "rejected"), (500, "uncertain")]:
            with self.subTest(code=code), patch("formrunner.runner.urlopen", side_effect=HTTPError(URL, code, "error", {}, None)):
                self.assertEqual(post_response(self.form, {})[0], status)
