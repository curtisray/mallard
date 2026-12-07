from datetime import datetime, time as day_time, timedelta, timezone
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .answers import generate_answers
from .config import minutes
from .forms import Page, TIMEOUT, digest, ensure_supported, fetch_form
from .storage import Store, worker_lock


def state_paths(config, form_key):
    return config.state_dir / f"{form_key}.sqlite3", config.state_dir / f"{form_key}.approval.json"


def validate_generation(form, config):
    ensure_supported(form)
    today = datetime.now(config.timezone).date()
    for seed in range(25):
        generate_answers(form, config.data["answers"], seed, today)


def approve(config, form):
    validate_generation(form, config)
    _, path = state_paths(config, form.key)
    path.parent.mkdir(parents=True, exist_ok=True)
    approval = {"form": form.snapshot(), "config_signature": config.signature,
                "approved_at": datetime.now(timezone.utc).isoformat()}
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(approval, indent=2) + "\n")
    temporary.replace(path)
    return path


def check_approval(config, form):
    _, path = state_paths(config, form.key)
    if not path.exists():
        raise ValueError("Preview this form, then run the approve command before starting the worker")
    approval = json.loads(path.read_text())
    if approval.get("config_signature") != config.signature:
        raise ValueError("Configuration changed; preview and approve it again")
    if approval.get("form", {}).get("fingerprint") != form.fingerprint:
        raise ValueError("Form questions changed; preview and approve the new schema")
    ensure_supported(form)


def day_slots(config, day):
    def boundary(total):
        offset, remainder = divmod(total, 1440)
        return datetime.combine(day + timedelta(days=offset), day_time(remainder // 60, remainder % 60), config.timezone)
    start = boundary(minutes(config.data["start_time"])).timestamp()
    end = boundary(minutes(config.data["end_time"], allow_end=True)).timestamp()
    if end <= start:
        raise ValueError("Active window has no elapsed time on this date (timezone/DST transition)")
    interval = (end - start) / config.data["daily_target"]
    return [start + interval * (slot + 0.5) for slot in range(config.data["daily_target"])]


def plan_day(store, config, form, now):
    day = datetime.fromtimestamp(now, config.timezone).date()
    signature = digest({"config": config.signature, "form": form.fingerprint})
    existing = store.day_signature(day.isoformat())
    if existing is not None:
        store.plan(day.isoformat(), signature, [])
        return
    jobs = []
    for slot, at in enumerate(day_slots(config, day), 1):
        seed = f"{form.key}:{config.signature}:{day.isoformat()}:{slot}"
        payload = generate_answers(form, config.data["answers"], seed, day)
        jobs.append((slot, at, payload))
    store.plan(day.isoformat(), signature, jobs)


def post_response(form, answers):
    payload = dict(answers)
    payload.update({key: form.hidden[key] for key in ("fbzx", "fvv", "pageHistory", "partialResponse") if key in form.hidden})
    request = Request(form.submit_url, data=urlencode(payload, doseq=True).encode(),
                      headers={"User-Agent": "GoogleFormRunner/0.1 (synthetic form testing)"}, method="POST")
    try:
        with urlopen(request, timeout=TIMEOUT) as response:
            html = response.read().decode("utf-8")
            final = response.geturl()
    except HTTPError as exc:
        status = "rejected" if exc.code in (400, 401, 403, 404, 410, 422, 429) else "uncertain"
        return status, f"HTTP {exc.code}; no automatic retry"
    except (URLError, TimeoutError, OSError) as exc:
        return "uncertain", f"POST interrupted: {exc}; check form responses before resolving"
    page = Page(html)
    if (form.confirmation and form.confirmation in page.text
            and not any("/formResponse" in action for action in page.actions)
            and final.split("?", 1)[0] == form.submit_url):
        return "confirmed", None
    return "uncertain", "Expected confirmation was absent; inspect the form before resolving"


def run_tick(store, config, form, now, fetch=None, post=None, clock=None):
    fetch = fetch or fetch_form
    post = post or post_response
    clock = clock or time.time
    problems = store.problems()
    if problems:
        item = problems[0]
        raise ValueError(f"Unresolved {item['status']} submission: {item['day']} slot {item['slot']}. Inspect status/export and use resolve")
    plan_day(store, config, form, now)
    store.expire(now, config.data["max_lateness_seconds"])
    job = store.due(now)
    if job is None:
        return False
    fresh = fetch(config.url)
    check_approval(config, fresh)
    if fresh.fingerprint != form.fingerprint:
        raise ValueError("Form changed since this worker started; restart after review")
    # A slow preflight must not cause a stale slot to be sent late.
    if clock() - job["scheduled_at"] > config.data["max_lateness_seconds"]:
        store.mark(job, "skipped", clock(), "Missed slot during preflight")
        return False
    store.mark(job, "sending", clock())
    try:
        status, error = post(fresh, json.loads(job["payload"]))
    except Exception as exc:
        store.mark(job, "uncertain", clock(), f"Unexpected POST error: {exc}")
        raise
    store.mark(job, status, clock(), error)
    print(json.dumps({"day": job["day"], "slot": job["slot"], "status": status, "error": error}), flush=True)
    if status != "confirmed":
        raise ValueError(f"Worker stopped after {status} submission; use status/export to inspect")
    return True


def run(config, once=False):
    with worker_lock(config.state_dir / "worker.lock"):
        form = fetch_form(config.url)
        check_approval(config, form)
        validate_generation(form, config)
        db, _ = state_paths(config, form.key)
        store = Store(db)
        try:
            store.recover(time.time())
            print(f"Worker started: target {config.data['daily_target']}/day in {config.data['timezone']}. Ctrl+C to stop.", flush=True)
            while True:
                # Re-read approval/config signatures before every tick; changed disk config stops the worker.
                from .config import load_config
                if load_config(config.path).signature != config.signature:
                    raise ValueError("Config file changed; restart after reviewing and approving it")
                now = time.time()
                run_tick(store, config, form, now)
                if once:
                    break
                next_at = store.next_time()
                delay = min(30, max(0.5, next_at - time.time())) if next_at is not None else 30
                time.sleep(delay)
        finally:
            store.close()
