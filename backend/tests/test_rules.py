from datetime import date
from decimal import Decimal

import pytest

from app.core import security
from app.rules import underwriting
from app.rules.claims import eligibility, free_look_refund
from app.rules.premium import RatingError, calculate, family_key

D = Decimal
KULKARNI = [{"relationship": "self", "age": 35}, {"relationship": "spouse", "age": 33}, {"relationship": "child", "age": 6}]
FAMILY, AGE_35 = D("1.65"), D("1.10")


def premium(base, addons=None):
    return calculate(D(base), FAMILY, AGE_35, D("5"), addons or {}, D("0"))


@pytest.mark.parametrize("base,expected", [(8200, 14883), (10600, 19239), (11800, 21417), (15400, 27951)])
def test_kulkarni_plan_premiums(base, expected):
    assert premium(base)["planPremium"] == expected


def test_family_shield_20_lakh_rounds_half_up():
    assert premium(16500)["planPremium"] == 29948  # 29,947.50 -> 29,948


def test_breakdown_with_two_addons():
    q = premium(11800, {"CRITICAL_ILLNESS": D("2300"), "PERSONAL_ACCIDENT": D("650")})
    assert (q["discount"], q["addonsTotal"], q["taxes"], q["total"], q["monthly"]) == (1071, 2950, 0, 23296, 1941)


def test_family_key():
    assert family_key(KULKARNI) == "2A1C"
    with pytest.raises(RatingError):
        family_key([{"relationship": "child", "age": 5}])


TODAY = date(2026, 11, 25)


def member(name, dob, rel="self", cond=None, since=None):
    return {"name": name, "dob": dob, "relationship": rel, "has_condition": bool(cond),
            "condition_details": cond, "condition_since": since}


def test_underwriting_accepts_hypertension():
    r = underwriting.evaluate([member("Neha", date(1991, 3, 14)),
                               member("Aditya", date(1993, 8, 2), "spouse", "Hypertension", date(2023, 1, 1)),
                               member("Aarav", date(2020, 1, 9), "child")], 1_000_000, TODAY)
    assert r["status"] == "ACCEPTED"


def test_underwriting_refers_heart_disease():
    r = underwriting.evaluate([member("Neha", date(1991, 3, 14), cond="Heart disease", since=date(2024, 5, 1))], 1_000_000, TODAY)
    assert r["status"] == "REFERRED"


def test_underwriting_declines_age_70():
    r = underwriting.evaluate([member("Neha", date(1991, 3, 14)), member("Old", date(1956, 1, 1), "spouse")], 1_000_000, TODAY)
    assert r["status"] == "DECLINED"


def test_underwriting_refers_cover_above_20_lakh():
    assert underwriting.evaluate([member("Neha", date(1991, 3, 14))], 2_500_000, TODAY)["status"] == "REFERRED"


def test_eligibility_deducts_consumables():
    policy = {"status": "ISSUED", "start_date": date(2025, 1, 14), "end_date": date(2027, 1, 13), "sum_insured": 1_000_000}
    claim = {"admission_date": date(2026, 11, 24), "cause": "ILLNESS", "estimate": D("125000"), "consumables": D("12500")}
    r = eligibility(policy, claim, {"version": "2025.1", "ped_waiting_months": 36, "initial_waiting_days": 30})
    assert r["eligible"] and r["payableEstimate"] == "112500"


def test_eligibility_waiting_period_uses_wording_version():
    policy = {"status": "ISSUED", "start_date": date(2025, 10, 22), "end_date": date(2027, 10, 21), "sum_insured": 1_000_000}
    claim = {"admission_date": date(2026, 11, 25), "cause": "ILLNESS", "estimate": D("50000"), "related_to_declared_condition": True}
    assert not eligibility(policy, claim, {"version": "2025.2", "ped_waiting_months": 36, "initial_waiting_days": 30})["eligible"]


def test_free_look_refund():
    assert free_look_refund(D("23296"), date(2026, 11, 26), date(2027, 11, 25), date(2026, 11, 25), False) == 23296
    assert free_look_refund(D("23296"), date(2026, 11, 26), date(2027, 11, 25), date(2026, 12, 5), True) == 0


def test_pan_encryption_and_masking():
    enc = security.encrypt_pan("ABCDE1234F")
    assert "ABCDE1234F" not in enc and security.decrypt_pan(enc) == "ABCDE1234F"
    assert security.mask_pan("ABCDE1234F") == "ABCDE****F"
    assert security.mask_text("PAN ABCDE1234F, mail a@b.com, call 9876543210") == "PAN [PAN], mail [EMAIL], call [MOBILE]"
