"""Claim eligibility (SS-G4) and free-look refund (SS-F2). Pure Python.

Eligibility only PREPARES a check with reasons. A person always decides the claim.
"""
from datetime import date
from decimal import Decimal

from app.rules.dates import months_between
from app.rules.premium import rupees


def eligibility(policy: dict, claim: dict, wording: dict) -> dict:
    """policy: start_date, end_date, sum_insured, status. claim: admission_date, cause, estimate, consumables,
    related_to_declared_condition. wording: version, ped_waiting_months, initial_waiting_days."""
    reasons, ok = [], True
    adm = claim["admission_date"]

    if policy["status"] == "CANCELLED" or not (policy["start_date"] <= adm <= policy["end_date"]):
        ok = False
        reasons.append("The policy was not in force on the admission date")
    else:
        reasons.append(f"Policy in force on the admission date ({(adm - policy['start_date']).days} days since start)")

    days_in = (adm - policy["start_date"]).days
    if claim["cause"] == "ILLNESS" and days_in < wording["initial_waiting_days"]:
        ok = False
        reasons.append(f"Inside the {wording['initial_waiting_days']}-day initial waiting period for illness")

    if claim.get("related_to_declared_condition"):
        months = months_between(policy["start_date"], adm)
        if months < wording["ped_waiting_months"]:
            ok = False
            reasons.append(f"Declared condition: month {months} of the {wording['ped_waiting_months']}-month waiting period under wording {wording['version']}")
        else:
            reasons.append(f"Declared-condition waiting period of {wording['ped_waiting_months']} months is served (wording {wording['version']})")

    estimate = Decimal(claim["estimate"])
    consumables = Decimal(claim.get("consumables") or 0)
    payable = estimate - consumables
    if consumables > 0:
        reasons.append(f"INR {consumables:,.0f} of consumables is not payable")
    if payable > policy["sum_insured"]:
        payable = Decimal(policy["sum_insured"])
        reasons.append("The amount is capped at the sum insured")

    return {
        "eligible": ok,
        "payableEstimate": str(rupees(payable)) if ok else "0",
        "wordingVersion": wording["version"],
        "reasons": reasons,
        "note": "This is a prepared check. A claims officer makes the decision.",
    }


def free_look_refund(premium_paid: Decimal, start: date, end: date, today: date, has_claim: bool) -> Decimal:
    """Premium minus a proportionate risk premium for the days in force. No refund after a claim."""
    if has_claim:
        return Decimal("0")
    term_days = (end - start).days + 1
    days_in_force = max(0, (today - start).days + 1) if today >= start else 0
    return rupees(premium_paid - premium_paid * days_in_force / term_days)
