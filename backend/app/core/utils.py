import json
from decimal import Decimal

from app.rules.premium import rupees

PIN_CITIES = {"411": "Pune", "400": "Mumbai", "560": "Bengaluru", "110": "Delhi", "600": "Chennai",
              "500": "Hyderabad", "700": "Kolkata", "380": "Ahmedabad"}


class ApiError(Exception):
    def __init__(self, status, message, fields=None):
        self.status = status
        self.message = message
        self.fields = fields


def invalid(**fields):
    return ApiError(400, "Validation failed", fields)


def city_for_pin(pin):
    return PIN_CITIES.get((pin or "")[:3])


def amt(value):
    return int(rupees(value if isinstance(value, Decimal) else Decimal(str(value))))


def audit(conn, actor_id, action, entity, entity_id, detail=None):
    conn.execute("INSERT INTO audit_log (actor_id, action, entity, entity_id, detail) VALUES (%s, %s, %s, %s, %s)",
                 (actor_id, action, entity, str(entity_id), json.dumps(detail, default=str) if detail else None))
