"""Local synthetic data generation with explicit overrides for unfamiliar fields."""

from datetime import date, timedelta
import math
import random
import re

FIRST = ["Olivia", "Ethan", "Sophia", "Noah", "Isabella", "Liam", "Maya", "Lucas", "Amelia", "Daniel",
         "Chloe", "James", "Natalie", "Benjamin", "Elena", "Gabriel", "Avery", "Nathan", "Hannah", "Adrian"]
LAST = ["Bennett", "Carter", "Brooks", "Reynolds", "Patel", "Nguyen", "Rivera", "Mitchell", "Morgan", "Collins",
        "Sullivan", "Parker", "Hayes", "Ramirez", "Chen", "Foster", "Reed", "Walker", "Torres", "Kim"]
GENERATORS = {"full_name", "first_name", "last_name", "email", "phone", "address", "city", "state", "postal_code",
              "occupation", "company", "website", "age", "view_date", "move_date", "view_time", "deposit_date",
              "reason", "tenure", "household_size", "comments"}


def infer(label):
    text = re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()
    if re.search(r"\b(certify|certification|consent|authorize|authorizes|authorization|agree|agreement)\b", text):
        return "consent"
    patterns = [
        (r"\b(first|given) name\b", "first_name"), (r"\blast name\b|\bsurname\b|\bfamily name\b", "last_name"),
        (r"\b(full name|your name|applicant name)\b|^name$", "full_name"),
        (r"\b(e mail|email)\b", "email"), (r"\b(phone|telephone|mobile|cell)\b", "phone"),
        (r"\bhow long\b.*\b(address|lived|residence)\b|\blength of residency\b", "tenure"),
        (r"\b(reason|why)\b.*\b(mov|relocat)", "reason"),
        (r"\b(how many people|number of (occupants|people)|household size)\b", "household_size"),
        (r"\b(postal|zip)\b", "postal_code"), (r"\bcity\b", "city"), (r"^state( province)?$", "state"),
        (r"\b(address|residence)\b", "address"), (r"\b(occupation|profession|job title)\b", "occupation"),
        (r"\b(company|employer)\b", "company"), (r"\bwebsite\b", "website"), (r"^age( in years)?$", "age"),
        (r"\bdeposit\b", "deposit_date"), (r"\bdate\b.*\b(move|moving)\b|\bmove in date\b", "move_date"),
        (r"\bdate\b.*\b(view|viewing|visit)\b|\b(viewing|visit) date\b", "view_date"),
        (r"\btime\b.*\b(view|viewing|visit)\b|\b(viewing|visit) time\b", "view_time"),
        (r"\b(comments|feedback|additional information)\b", "comments"),
    ]
    return next((generator for pattern, generator in patterns if re.search(pattern, text)), None)


def person(rng, reference):
    first, last = rng.choice(FIRST), rng.choice(LAST)
    viewing = reference + timedelta(days=rng.randint(1, 14))
    moving = viewing + timedelta(days=rng.randint(7, 60))
    size = rng.randint(1, 4)
    marital = rng.choice(["SINGLE", "MARRIED", "ENGAGED", "COMPLICATED"])
    if marital in ("MARRIED", "ENGAGED"):
        size = max(2, size)
    city, postal = rng.choice([("Portland", "97214"), ("Salem", "97301"), ("Beaverton", "97005"), ("Hillsboro", "97123")])
    return {
        "full_name": f"{first} {last}", "first_name": first, "last_name": last,
        "email": f"{first.lower()}.{last.lower()}.{rng.getrandbits(40):010x}@cedarpost.invalid",
        "phone": f"{rng.choice(['503', '971'])}-555-{rng.randint(100, 199):04d}",
        "address": f"{rng.randint(100, 9800)} {rng.choice(['Cedar Lane', 'Maple Avenue', 'Willow Drive', 'Oak Terrace', 'Birch Court', 'Meadow Way'])}, Apt {rng.randint(1, 40)}, {city}, OR {postal}",
        "city": city, "state": "OR", "postal_code": postal,
        "occupation": rng.choice(["Teacher", "Designer", "Engineer", "Accountant", "Nurse", "Project manager", "Electrician", "Office administrator"]),
        "company": rng.choice(["Cedarbridge Services", "Alderbrook Studio", "Willowcrest Works"]),
        "website": "https://cedarpost.invalid", "age": str(rng.randint(21, 65)),
        "view_date": viewing.isoformat(), "move_date": moving.isoformat(),
        "view_time": f"{rng.randint(9, 16):02d}:{rng.choice(['00', '15', '30', '45'])}",
        "deposit_date": (viewing + timedelta(days=2)).isoformat(),
        "reason": rng.choice(["My lease ends next month and I am looking for a longer-term rental.",
                               "I recently accepted a new job and would like a shorter commute.",
                               "I am relocating to be closer to family.",
                               "I would like to move closer to public transportation."]),
        "tenure": f"{rng.randint(1, 8)} years, {rng.randint(0, 11)} months",
        "household_size": str(size), "marital": marital,
        "comments": rng.choice(["The instructions were clear and easy to follow.", "I would appreciate more information about the next steps.", "Thank you for the information."]),
    }


def validate_rule(question, rule):
    if not isinstance(rule, dict):
        raise ValueError(f"{question.entry}: answer rule must be an object")
    modes = set(rule) & {"value", "generator", "choices", "skip"}
    if len(modes) != 1 or set(rule) - {"value", "generator", "choices", "weights", "skip"}:
        raise ValueError(f"{question.entry}: choose exactly one of value, generator, choices, skip")
    if "skip" in rule and rule["skip"] is not True:
        raise ValueError("skip must be true")
    if rule.get("skip") and question.required:
        raise ValueError(f"Cannot skip required question: {question.label}")
    if "generator" in rule and rule["generator"] not in GENERATORS:
        raise ValueError(f"Unknown generator: {rule['generator']}")
    if "choices" in rule:
        values = rule["choices"]
        if not isinstance(values, list) or not values or any(not isinstance(v, str) or not v for v in values):
            raise ValueError("choices must be a nonempty array of strings")
        for value in values:
            validate_answer(question, value)
    if "value" in rule:
        validate_answer(question, rule["value"])
    if "weights" in rule:
        weights = rule["weights"]
        if "choices" not in rule or not isinstance(weights, list) or len(weights) != len(rule["choices"]):
            raise ValueError("weights must match choices")
        if any(not isinstance(w, (int, float)) or not math.isfinite(w) or w < 0 for w in weights) or not math.isfinite(sum(weights)) or sum(weights) <= 0:
            raise ValueError("weights must be finite, nonnegative, and sum to more than zero")


def validate_answer(question, value):
    if value is None:
        if question.required:
            raise ValueError(f"Missing required answer: {question.label}")
        return
    values = value if isinstance(value, list) else [value]
    if not values or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError(f"{question.entry}: answer must contain nonempty strings")
    if len(values) > 1 and question.kind != "checkboxes":
        raise ValueError(f"Multiple answers require a checkbox question: {question.label}")
    if len(values) != len(set(values)):
        raise ValueError(f"Duplicate checkbox values: {question.label}")
    if question.choices and any(v not in question.choices for v in values):
        raise ValueError(f"Answer does not match the exact form choices: {question.label}")


def generate_answers(form, rules, seed, reference=None):
    rng = random.Random(seed)
    profile = person(rng, reference or date.today())
    unknown = set(rules) - {q.entry for q in form.questions}
    if unknown:
        raise ValueError(f"Answer rules refer to nonexistent fields: {', '.join(sorted(unknown))}")
    result = {}
    for question in form.questions:
        rule = rules.get(question.entry)
        inferred = infer(question.label)
        value = None
        if rule is not None:
            validate_rule(question, rule)
            if "value" in rule:
                value = rule["value"]
            elif "generator" in rule:
                value = profile[rule["generator"]]
            elif "choices" in rule:
                value = rng.choices(rule["choices"], weights=rule.get("weights"), k=1)[0]
        elif inferred == "consent":
            value = next((c for c in question.choices if c.strip().lower() in ("no", "i do not agree", "disagree")), None)
            if value is None and question.required:
                raise ValueError(f"Explicit answer rule needed for required consent/certification: {question.label}")
        elif question.choices:
            if "marital" in question.label.lower():
                value = next((c for c in question.choices if c.strip().upper() == profile["marital"]), None)
            value = value or rng.choice(question.choices)
        elif inferred:
            value = profile[inferred]
        elif question.required:
            raise ValueError(f"Unrecognized required question; add an answer rule for {question.entry}: {question.label}")
        validate_answer(question, value)
        if value is not None:
            result[question.entry] = value
    return result


def answer_plan(form, rules):
    result = []
    for q in form.questions:
        inferred = infer(q.label)
        strategy = rules.get(q.entry)
        if strategy is None:
            strategy = ("NO if offered; otherwise skip/require override" if inferred == "consent" else
                        "choose from form options" if q.choices else inferred or
                        ("NEEDS OVERRIDE" if q.required else "omit optional field"))
        result.append({"entry": q.entry, "question": q.label, "required": q.required,
                       "kind": q.kind, "choices": q.choices, "answer_rule": strategy, "issue": q.issue})
    return result
