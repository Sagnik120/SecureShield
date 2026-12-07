"""Underwriting rules (SS-D2). Pure Python. Result: ACCEPTED, REFERRED or DECLINED with reasons."""
from datetime import date

from app.rules.dates import add_years, age_on

SERIOUS = ("cancer", "heart", "cardiac", "kidney", "renal", "hiv")
MEDICAL_TEST_LIMIT = 2_000_000


def evaluate(members: list[dict], sum_insured: int, today: date) -> dict:
    """members: [{name, relationship, dob: date, has_condition, condition_details, condition_since: date|None}]"""
    declined, referred, checks = [], [], []

    for m in members:
        age = age_on(m["dob"], today)
        if m["relationship"] == "child":
            days = (today - m["dob"]).days
            if days < 91 or age > 25:
                declined.append(f"{m['name']} is outside the child entry age of 91 days to 25 years")
            else:
                checks.append(f"Child {m['name']} is {age}. Allowed range is 91 days to 25 years")
        else:
            if age < 18 or age > 65:
                declined.append(f"{m['name']} is {age}, outside the adult entry age of 18 to 65")
            else:
                checks.append(f"{m['name']} is {age}. Entry age is 18 to 65")

        if m.get("has_condition"):
            details = (m.get("condition_details") or "").strip()
            since = m.get("condition_since")
            serious = any(word in details.lower() for word in SERIOUS)
            recent = since is None or since >= add_years(today, -5)
            if serious and recent:
                referred.append(f"{m['name']} declared {details} in the last 5 years, so an underwriter must review it")
            else:
                checks.append(f"{details or 'Declared condition'} for {m['name']} is accepted with the standard waiting period and no extra premium")

    if sum_insured > MEDICAL_TEST_LIMIT:
        referred.append("Cover above INR 20 lakh needs medical tests and an underwriter's review")
    else:
        checks.append("Cover is within the INR 20 lakh limit for no-test cover")

    if declined:
        return {"status": "DECLINED", "reasons": declined + referred, "checks": checks}
    if referred:
        return {"status": "REFERRED", "reasons": referred, "checks": checks}
    return {"status": "ACCEPTED", "reasons": ["All underwriting checks passed"], "checks": checks}
