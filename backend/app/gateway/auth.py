"""API gateway layer inside the app: reads the Bearer token and enforces the role.
Rate limiting and load balancing are done by GCP in front of this service."""
from fastapi import Header

from app.core import security
from app.core.utils import ApiError

CUSTOMER = "CUSTOMER"
ADMIN = "ADMIN"


class User:
    def __init__(self, user_id, role):
        self.id = user_id
        self.role = role


def signed_in_user(authorization=Header(default=None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(401, "Please sign in")
    claims = security.read_token(authorization[7:].strip())
    if not claims:
        raise ApiError(401, "Your session has expired. Please sign in again")
    return User(int(claims["sub"]), claims["role"])


def allow(*roles):
    def check(authorization: str | None = Header(default=None)):
        user = signed_in_user(authorization)
        if user.role not in roles:
            raise ApiError(403, "You do not have access to this action")
        return user
    return check


customer_only = allow(CUSTOMER)
admin_only = allow(ADMIN)
any_user = allow(CUSTOMER, ADMIN)
