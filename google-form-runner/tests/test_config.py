import json
from pathlib import Path
import tempfile
import unittest

from formrunner.config import DEFAULTS, load_config, write_config
from helpers import URL


class ConfigTests(unittest.TestCase):
    def test_default_config_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.local.json"
            write_config(path, URL)
            config = load_config(path)
            self.assertEqual(config.data["daily_target"], 500)
            self.assertEqual(config.state_dir, Path(directory).resolve() / ".formrunner")
            with self.assertRaises(FileExistsError):
                write_config(path, URL)

    def test_invalid_config_is_rejected(self):
        for changes in [{"daily_target": 0}, {"daily_target": True}, {"start_time": "22:00", "end_time": "06:00"},
                        {"start_time": "25:00"}, {"max_lateness_seconds": 0}, {"answers": []}, {"typo": 123}]:
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "config.local.json"
                path.write_text(json.dumps({**DEFAULTS, "form_url": URL, **changes}))
                with self.assertRaises(ValueError):
                    load_config(path)
