"""Premium engine (SS-C1). Pure Python: the ONLY place a premium is calculated.

plan premium = base x family factor x age-band factor of the eldest member, rounded half up to the rupee.
Money is always Decimal, never float.
"""
from decimal import ROUND_HALF_UP, Decimal

ADULT = {"self", "spouse"}
CHILD = {"child"}


class RatingError(ValueError):
    pass


def rupees(value) -> Decimal:
    return Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def family_key(members: list[dict]) -> str:
    """members: [{"relationship": "self"|"spouse"|"child", "age": int}] -> '2A1C'."""
    adults = sum(1 for m in members if m["relationship"] in ADULT)
    children = sum(1 for m in members if m["relationship"] in CHILD)
    if adults + children != len(members):
        raise RatingError("Relationship must be self, spouse or child")
    if adults == 0:
        raise RatingError("At least one adult (self or spouse) must be covered")
    if sum(1 for m in members if m["relationship"] == "self") > 1 or sum(1 for m in members if m["relationship"] == "spouse") > 1:
        raise RatingError("Only one self and one spouse can be covered")
    if children > 2:
        raise RatingError("Up to two children can be covered")
    return f"{adults}A{children}C"


def calculate(base: Decimal, family_factor: Decimal, age_factor: Decimal, discount_pct: Decimal,
              addon_prices: dict[str, Decimal], tax_pct: Decimal) -> dict:
    plan_premium = rupees(base * family_factor * age_factor)
    discount = rupees(plan_premium * discount_pct / 100)
    addons_total = sum(addon_prices.values(), Decimal("0"))
    taxable = plan_premium - discount + addons_total
    taxes = rupees(taxable * tax_pct / 100)
    total = taxable + taxes
    return {
        "base": rupees(base),
        "familyFactor": family_factor,
        "ageFactor": age_factor,
        "planPremium": plan_premium,
        "discountPct": discount_pct,
        "discount": discount,
        "addons": {k: rupees(v) for k, v in addon_prices.items()},
        "addonsTotal": rupees(addons_total),
        "taxPct": tax_pct,
        "taxes": taxes,
        "total": rupees(total),
        "monthly": rupees(total / 12),
    }
