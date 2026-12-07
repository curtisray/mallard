from datetime import date
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from formrunner.cli import main
from formrunner.config import load_config
from formrunner.runner import day_slots
from helpers import URL, html, question


def response(body, url):
    result = io.BytesIO(body.encode())
    result.geturl = lambda: url
    return result


class CliTests(unittest.TestCase):
    def test_full_flow_and_restart_without_duplicate(self):
        source = html([question(), question(102, "Favorite color", 3, ["Red", "Blue"])])
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            export_path = Path(directory) / "export.json"
            args = ["--config", str(config_path)]
            with patch("formrunner.forms.urlopen", side_effect=lambda *_a, **_kw: response(source, URL)) as gets, \
                 patch("formrunner.runner.urlopen", side_effect=lambda *_a, **_kw: response("<p>Submission received.</p>", URL.replace("viewform", "formResponse"))) as posts, \
                 patch("sys.stdout", new=io.StringIO()), patch("sys.stderr", new=io.StringIO()):
                self.assertEqual(main(["inspect", URL]), 0)
                self.assertEqual(main(["init", URL, *args]), 0)
                raw = json.loads(config_path.read_text())
                raw["daily_target"] = 5
                config_path.write_text(json.dumps(raw))
                self.assertEqual(main(["preview", *args]), 0)
                self.assertEqual(main(["approve", *args]), 0)
                self.assertEqual(posts.call_count, 0)
                at = day_slots(load_config(config_path), date(2026, 12, 7))[0]
                with patch("formrunner.runner.time.time", return_value=at):
                    self.assertEqual(main(["run", "--once", *args]), 0)
                    self.assertEqual(main(["run", "--once", *args]), 0)
                self.assertEqual(posts.call_count, 1)
                before = gets.call_count
                self.assertEqual(main(["status", *args]), 0)
                self.assertEqual(main(["export", *args, "--output", str(export_path)]), 0)
                self.assertEqual(gets.call_count, before)
                exported = json.loads(export_path.read_text())
                self.assertEqual(len(exported), 5)
                self.assertEqual(exported[0]["status"], "confirmed")

    def test_run_without_approval_does_not_post(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.local.json"
            args = ["--config", str(config)]
            with patch("formrunner.forms.urlopen", side_effect=lambda *_a, **_kw: response(html(), URL)), \
                 patch("formrunner.runner.urlopen") as posts, \
                 patch("sys.stdout", new=io.StringIO()), patch("sys.stderr", new=io.StringIO()):
                self.assertEqual(main(["init", URL, *args]), 0)
                self.assertEqual(main(["run", "--once", *args]), 1)
                posts.assert_not_called()
