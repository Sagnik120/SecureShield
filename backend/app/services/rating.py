"""Loads rating tables from the database and runs the premium engine. Every screen and the AI use this."""
from decimal import Decimal

from app.core.db import all_rows, one_row
from app.core.utils import ApiError
from app.rules.premium import RatingError, calculate, family_key

COVERS = (500_000, 1_000_000, 2_000_000)


def config_value(conn, key: str) -> str:
    row = one_row(conn, "SELECT value FROM app_config WHERE key = %s", (key,))
    return row["value"] if row else ""


def check_members(members: list[dict]) -> None:
    for m in members:
        if not isinstance(m.get("age"), int) or not 0 <= m["age"] <= 120:
            raise ApiError(400, "Validation failed", {"members": "Each member needs an age between 0 and 120"})
    try:
        family_key(members)
    except RatingError as e:
        raise ApiError(400, "Validation failed", {"members": str(e)})


def premium_for(conn, plan_id: str, sum_insured: int, members: list[dict], addon_codes: list[str] | None = None) -> dict:
    """Raises RatingError when the plan or family cannot be rated (shown to the user as a reason)."""
    version = config_value(conn, "rating_version")
    base = one_row(conn, "SELECT base_premium FROM rating_base WHERE plan_id = %s AND sum_insured = %s", (plan_id, sum_insured))
    if not base:
        raise RatingError("Not offered at this cover amount")
    fam = one_row(conn, "SELECT value FROM rating_factors WHERE factor_type = 'family' AND key = %s AND version = %s",
                  (family_key(members), version))
    if not fam:
        raise RatingError("This family type is not rated")
    eldest = max(m["age"] for m in members)
    band = one_row(conn, "SELECT value FROM rating_factors WHERE factor_type = 'age_band' AND version = %s "
                         "AND %s BETWEEN min_age AND max_age", (version, eldest))
    if not band:
        raise RatingError(f"No rating for an eldest member aged {eldest} in the demo tables")

    prices = {}
    if addon_codes:
        rows = all_rows(conn, "SELECT code, price FROM addons WHERE code = ANY(%s)", (list(set(addon_codes)),))
        if len(rows) != len(set(addon_codes)):
            raise ApiError(400, "Validation failed", {"addons": "Unknown add-on"})
        prices = {r["code"]: r["price"] for r in rows}

    result = calculate(base["base_premium"], fam["value"], band["value"],
                       Decimal(config_value(conn, "online_discount_pct")), prices,
                       Decimal(config_value(conn, "tax_pct")))
    result["eldestAge"] = eldest
    result["familyType"] = family_key(members)
    result["ratingVersion"] = version
    return result
