# Google Form Runner

Discover a public Google Form's questions, preview synthetic answers, and schedule responses throughout the day. Python 3.11+, with no third-party runtime dependencies or AI API key.

The default target is **500 responses per day**, evenly spaced across a 24-hour window: approximately one every 173 seconds. You can change the target, timezone, active hours, and individual answer rules.

Use it to test forms you own or have permission to test. It does not bypass sign-in, CAPTCHA, or access controls.

## Quick start

Clone Mallard and enter this project's folder. All commands below run from `google-form-runner/`:

```bash
git clone https://github.com/curtisray/mallard.git
cd mallard/google-form-runner
python3 --version
python3 -m formrunner --help
```

On Windows, use `python` instead of `python3`. If your Python installation cannot find timezone data, install it with `python -m pip install tzdata`.

Create a config from your form's public, published URL:

```bash
python3 -m formrunner init 'https://docs.google.com/forms/d/e/YOUR_FORM_ID/viewform'
```

This prints the questions and writes `config.local.json`. No responses are submitted. The full `docs.google.com` URL is required; expand a `forms.gle` short link in your browser first.

Edit `config.local.json` to set your timezone and schedule, then preview:

```bash
python3 -m formrunner preview --count 3
```

The preview shows each question, its exact choices, its answer rule, and complete sample responses. It reports unsupported questions and any required question needing an override.

After reviewing the preview, save approval and start the worker:

```bash
python3 -m formrunner approve
python3 -m formrunner run
```

**Only `run` sends responses.** It stays in the foreground until you press Ctrl+C. It waits for scheduled slots; it does not immediately send 500 responses. Keep the computer awake and connected to the internet. Nothing starts automatically when this repository is downloaded or uploaded to GitHub.

Optional: install the CLI into a virtual environment with `python3 -m pip install -e .`. You can then replace `python3 -m formrunner` with `formrunner`. Installation is not required when running from this folder.

## What it supports

| Feature | v0.1 behavior |
| --- | --- |
| Short text and paragraphs | Built-in generators or custom answer rules |
| Radio buttons and dropdowns | Exact choices, including significant trailing spaces |
| Checkboxes | One automatic choice, or a configured list of selections |
| Linear scales | Choose an offered scale value |
| Dates/times asked as ordinary text | Generate ISO dates and 24-hour times |
| Native date/time controls, grids, uploads | Reported as unsupported; no submissions |
| Multi-page sections and branching | Reported as unsupported; no submissions |
| Custom response validation | Reported as unsupported; no submissions |
| Sign-in, verified email, automatic email collection | Not supported |
| Other form platforms | Not supported; this version targets Google Forms |

Google's public form metadata is an undocumented interface. If Google changes it, discovery may need updating. Unknown layouts fail instead of being guessed.

## How question detection works

The tool reads field IDs, required flags, question labels, choices, and structural metadata. It uses label matching to recognize names, contact details, addresses, occupations, viewing/move-in dates, rental details, and comments.

This is local rule-based detection, not an AI model or training process. An unfamiliar choice question uses the form's actual choices. An unfamiliar optional text field is omitted. An unfamiliar required text field needs a rule in `answers`.

Names are natural-looking and have no TEST/Example/Tester label. Contact details are synthetic: emails use the non-deliverable `.invalid` domain and phone numbers use the fictional 555-0100–0199 range. The built-in address profile uses Oregon cities and constructed street addresses. Dates are ordered coherently; married/engaged household profiles contain at least two people. You can override these defaults per field.

Consent/certification questions use NO if that exact option is available. Required affirmative-only consent questions require an explicit answer rule. The tool does not perform payments or background checks.

## Configuration

```json
{
  "form_url": "https://docs.google.com/forms/d/e/YOUR_FORM_ID/viewform",
  "daily_target": 500,
  "timezone": "America/Los_Angeles",
  "start_time": "00:00",
  "end_time": "24:00",
  "max_lateness_seconds": 120,
  "state_dir": ".formrunner",
  "answers": {}
}
```

- `daily_target`: number of planned slots per local calendar day (1–10000).
- `timezone`: IANA timezone, such as `UTC`, `America/Los_Angeles`, or `Europe/London`.
- `start_time` / `end_time`: local active hours. Use `24:00` for the end of the day. Overnight windows are unsupported; use a full-day window or one daytime window.
- `max_lateness_seconds`: how late a scheduled slot may still be sent (1–3600).
- `state_dir`: durable local storage, resolved relative to the config file.
- `answers`: field-specific overrides, keyed by the `entry.NNN` IDs shown in inspect/preview.

For example, 500 responses between `08:00` and `20:00` are spaced approximately 86 seconds apart. Daylight saving changes are accounted for using the actual elapsed window length.

### Answer overrides

Replace the sample IDs below with your form's actual IDs. Use exactly one rule type per field:

```json
{
  "entry.123": {"generator": "full_name"},
  "entry.456": {"value": "A custom answer to an unfamiliar question"},
  "entry.789": {"choices": ["YES", "NO"], "weights": [20, 80]},
  "entry.321": {"value": ["Email", "SMS"]},
  "entry.654": {"skip": true}
}
```

`value` is a string, or a list of strings for checkboxes. `choices` randomly chooses one configured value, optionally weighted. Values must match actual form choices exactly; preserve trailing spaces shown in the JSON output. `skip` is allowed only for optional questions.

Built-in generators:

```text
full_name first_name last_name email phone address city state postal_code
occupation company website age view_date move_date view_time deposit_date
reason tenure household_size comments
```

Overrides take precedence over automatic detection. Changing the config requires a new preview/approval. A day's schedule and answer rules are frozen once planned; use new settings the following day, or restore the existing settings to resume today's plan.

## Persistence and recovery

The worker stores each day's schedule and answer payloads in SQLite under `.formrunner/`. Keep this directory between restarts. Deleting it loses the daily history and can allow additional submissions. Use one state directory and one machine for a given form; copying the worker to a second machine does not provide distributed coordination.

Each slot has one of these states:

| State | Meaning |
| --- | --- |
| `pending` | Scheduled, not yet attempted |
| `sending` | Persisted immediately before the POST |
| `confirmed` | Visible confirmation received from Google |
| `uncertain` | Submission may have been recorded; requires reconciliation |
| `rejected` | Explicit HTTP rejection, such as validation failure or rate limiting |
| `skipped` | Missed slot or manually closed slot; never retried |

The runner checks for schema changes immediately before each POST. It pauses by exiting on changed questions, network/preflight errors, rejected submissions, and uncertain results. An interrupted `sending` slot becomes `uncertain` on restart. A worker lock prevents overlapping workers that share a state directory.

There is no automatic POST retry: Google Forms does not offer a response idempotency key for this interface, so exactly-once delivery cannot be guaranteed. A successful POST followed by a crash before saving its confirmation remains uncertain until you reconcile it.

**500/day is a target and an upper bound on planned submission attempts, not a guaranteed delivery count.** Starting midday skips older slots. Offline time, sleep, slow requests, and service failures can reduce the count. Missed slots are skipped, and only the latest eligible due slot is sent; there are no catch-up bursts.

Check progress and export the queue:

```bash
python3 -m formrunner status
python3 -m formrunner export --output responses.json
```

Export includes the exact payload for every planned slot so you can locate a response in your form's response sheet. If a slot is uncertain/rejected, check the form itself, then reconcile it:

```bash
python3 -m formrunner resolve --day 2026-12-07 --slot 42 --as confirmed
# Or close the slot without sending it again:
python3 -m formrunner resolve --day 2026-12-07 --slot 42 --as skipped
python3 -m formrunner run
```

Use the actual day and slot from `status`/`export`. Stop any worker before resolving. Neither resolution resends the slot. Status/export do not make network requests.

## Running continuously

Store the source on GitHub and run the worker on an awake computer or small always-on server with persistent disk. A process supervisor can launch `python3 -m formrunner run` with `mallard/google-form-runner/` as its working directory. Inspect errors before restarting an exited worker.

For an external scheduler, `python3 -m formrunner run --once` checks the schedule once and submits at most one eligible response. Invoke it frequently enough for your slot spacing and lateness window. It still needs the same durable state directory and prior approval.

The [project test workflow](../.github/workflows/google-form-runner-tests.yml) only runs tests for this folder. It does not submit responses or enable a daily schedule. Ephemeral CI runners would need external durable state and coordination before being suitable for this worker.

## Repository layout

This project lives in `mallard/google-form-runner/`. Its Python package, tests, example config, and packaging metadata are contained in this folder. The repository-level [README](../README.md) indexes the other projects.

The GitHub Actions workflow stays in the repository's `.github/workflows/` directory so GitHub can discover it. It runs commands from `google-form-runner/` and triggers on changes to this project or its workflow.

The project contains no personal form URL, credentials, previous response batches, or runtime database. Its `.gitignore` excludes `config.local.json` and `.formrunner/`. Exports saved outside that directory need to be excluded manually before committing.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The tests use simulated form HTML, simulated HTTP results, and temporary databases. They never submit to a live form. They cover schema discovery, exact option handling, answer consistency, scheduling, DST, downtime, restart recovery, locking, schema changes, confirmation parsing, and timeout/rate-limit handling.
