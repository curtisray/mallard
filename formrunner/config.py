from dataclasses import dataclass
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from .forms import canonical_url, digest
from . import __version__

DEFAULTS = {"daily_target": 500, "timezone": "UTC", "start_time": "00:00", "end_time": "24:00",
            "max_lateness_seconds": 120, "state_dir": ".formrunner", "answers": {}}


def minutes(text, allow_end=False):
    if allow_end and text == "24:00":
        return 1440
    if not isinstance(text, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
        raise ValueError("Times must use HH:MM; end_time may also be 24:00")
    hour, minute = map(int, text.split(":"))
    return hour * 60 + minute


@dataclass
class Config:
    path: Path
    data: dict

    @property
    def url(self):
        return self.data["form_url"]

    @property
    def timezone(self):
        return ZoneInfo(self.data["timezone"])

    @property
    def state_dir(self):
        return (self.path.parent / self.data["state_dir"]).resolve()

    @property
    def signature(self):
        return digest({"version": __version__, "settings": {k: v for k, v in self.data.items() if k != "state_dir"}})


def load_config(path):
    path = Path(path).resolve()
    raw = json.loads(path.read_text())
    if not isinstance(raw, dict):
        raise ValueError("Config must be a JSON object")
    unknown = set(raw) - (set(DEFAULTS) | {"form_url"})
    if unknown:
        raise ValueError(f"Unknown config keys: {', '.join(sorted(unknown))}")
    data = {**DEFAULTS, **raw}
    data["form_url"] = canonical_url(data.get("form_url", ""))
    target = data["daily_target"]
    if type(target) is not int or not 1 <= target <= 10000:
        raise ValueError("daily_target must be an integer from 1 to 10000")
    ZoneInfo(data["timezone"])
    start, end = minutes(data["start_time"]), minutes(data["end_time"], allow_end=True)
    if start >= end:
        raise ValueError("start_time must precede end_time; overnight windows are unsupported")
    late = data["max_lateness_seconds"]
    if type(late) is not int or not 1 <= late <= 3600:
        raise ValueError("max_lateness_seconds must be an integer from 1 to 3600")
    if not isinstance(data["state_dir"], str) or not data["state_dir"]:
        raise ValueError("state_dir must be a nonempty path")
    if not isinstance(data["answers"], dict):
        raise ValueError("answers must be an object keyed by entry IDs")
    return Config(path, data)


def write_config(path, url):
    path = Path(path)
    data = {"form_url": canonical_url(url), **DEFAULTS}
    with path.open("x") as output:
        json.dump(data, output, indent=2)
        output.write("\n")
