"""Module A: registration with KYC, simulated OTP, sign-in, profile."""
import random
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core import config, security
from app.core.db import connect, one_row
from app.core.utils import ApiError, audit, city_for_pin
from app.gateway.auth import User, any_user, customer_only
from app.rules.dates import age_on

router = APIRouter(prefix="/api", tags=["auth"])

PAN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
PIN = re.compile(r"^[1-9][0-9]{5}$")
MOBILE = re.compile(r"^[6-9][0-9]{9}$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalise_mobile(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return digits[-10:] if len(digits) >= 10 else digits


class OtpSend(BaseModel):
    mobile: str


class OtpVerify(BaseModel):
    mobile: str
    code: str


class Register(BaseModel):
    full_name: str
    dob: date
    mobile: str
    email: str
    pan: str
    pin_code: str
    password: str
    confirm_password: str
    consent_terms: bool
    consent_kyc: bool
    renewal_reminders: bool = False


class Login(BaseModel):
    login: str  # email or mobile
    password: str


@router.post("/auth/otp/send")
def send_otp(body: OtpSend):
    """Simulated OTP (SS-A5): no SMS is sent; the code is returned so the demo can continue."""
    mobile = normalise_mobile(body.mobile)
    if not MOBILE.match(mobile):
        raise ApiError(400, "Validation failed", {"mobile": "Enter a valid 10-digit Indian mobile number"})
    code = f"{random.randint(0, 999999):06d}"
    with connect() as conn:
        conn.execute("INSERT INTO otp_codes (mobile, code, expires_at, verified) VALUES (%s, %s, %s, FALSE) "
                     "ON CONFLICT (mobile) DO UPDATE SET code = EXCLUDED.code, expires_at = EXCLUDED.expires_at, verified = FALSE",
                     (mobile, code, datetime.now(timezone.utc) + timedelta(minutes=10)))
    return {"sent": True, "sandbox": True, "demoCode": code}


@router.post("/auth/otp/verify")
def verify_otp(body: OtpVerify):
    mobile = normalise_mobile(body.mobile)
    with connect() as conn:
        row = one_row(conn, "SELECT code, expires_at FROM otp_codes WHERE mobile = %s", (mobile,))
        if not row or row["code"] != body.code.strip() or row["expires_at"] < datetime.now(timezone.utc):
            raise ApiError(400, "Validation failed", {"code": "The code is wrong or has expired"})
        conn.execute("UPDATE otp_codes SET verified = TRUE WHERE mobile = %s", (mobile,))
        conn.execute("UPDATE users SET mobile_verified = TRUE WHERE mobile = %s", (mobile,))
    return {"verified": True}


def validate_registration(b: Register) -> dict:
    errors = {}
    if len(b.full_name.strip()) < 2:
        errors["full_name"] = "Enter your full name as on PAN"
    if age_on(b.dob, config.today()) < 18:
        errors["dob"] = "You must be at least 18 years old"
    if not MOBILE.match(normalise_mobile(b.mobile)):
        errors["mobile"] = "Enter a valid 10-digit Indian mobile number"
    if not EMAIL.match(b.email.strip()):
        errors["email"] = "Enter a valid email address"
    pan = b.pan.strip().upper()
    if not PAN.match(pan):
        errors["pan"] = f"PAN must be 10 characters: 5 letters, 4 digits, 1 letter. You entered {len(pan)}"
    if not PIN.match(b.pin_code.strip()):
        errors["pin_code"] = "PIN code must be 6 digits"
    p = b.password
    if len(p) < 8 or not re.search(r"[A-Za-z]", p) or not re.search(r"\d", p) or not re.search(r"[^A-Za-z0-9]", p):
        errors["password"] = "At least 8 characters with a letter, a number and a symbol"
    if p != b.confirm_password:
        errors["confirm_password"] = "Passwords do not match"
    if not b.consent_terms:
        errors["consent_terms"] = "Please accept the Terms of Use and Privacy Policy"
    if not b.consent_kyc:
        errors["consent_kyc"] = "Please consent to KYC using your PAN and address"
    return errors


@router.post("/auth/register", status_code=201)
def register(body: Register):
    errors = validate_registration(body)
    if errors:
        raise ApiError(400, "Validation failed", errors)
    email, mobile, pan = body.email.strip().lower(), normalise_mobile(body.mobile), body.pan.strip().upper()
    with connect() as conn:
        if one_row(conn, "SELECT 1 FROM users WHERE email = %s", (email,)):
            raise ApiError(409, "An account with this email already exists. Please sign in")
        if one_row(conn, "SELECT 1 FROM users WHERE mobile = %s", (mobile,)):
            raise ApiError(409, "An account with this mobile number already exists. Please sign in")
        if one_row(conn, "SELECT 1 FROM customer_profiles WHERE pan_hash = %s", (security.pan_hash(pan),)):
            raise ApiError(409, "This PAN is already registered")
        otp = one_row(conn, "SELECT verified FROM otp_codes WHERE mobile = %s", (mobile,))
        verified = bool(otp and otp["verified"])
        user = one_row(conn, "INSERT INTO users (role, email, mobile, password_hash, mobile_verified) "
                             "VALUES ('CUSTOMER', %s, %s, %s, %s) RETURNING id",
                       (email, mobile, security.hash_password(body.password), verified))
        conn.execute("INSERT INTO customer_profiles (user_id, full_name, dob, pan_encrypted, pan_masked, pan_hash, "
                     "pin_code, city, kyc_status, consent_at, renewal_reminders) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,now(),%s)",
                     (user["id"], body.full_name.strip(), body.dob, security.encrypt_pan(pan), security.mask_pan(pan),
                      security.pan_hash(pan), body.pin_code.strip(), city_for_pin(body.pin_code.strip()),
                      "PENDING", body.renewal_reminders))
        audit(conn, user["id"], "REGISTER", "user", user["id"])
    return {"token": security.make_token(user["id"], "CUSTOMER"), "user": profile(user["id"])}


@router.post("/auth/login")
def login(body: Login):
    key = body.login.strip().lower()
    with connect() as conn:
        user = one_row(conn, "SELECT id, role, password_hash, status FROM users WHERE email = %s OR mobile = %s",
                       (key, normalise_mobile(key) or key))
    if not user or user["status"] != "ACTIVE" or not security.check_password(body.password, user["password_hash"]):
        raise ApiError(401, "The sign-in details are not correct")
    return {"token": security.make_token(user["id"], user["role"]), "expiresInMinutes": config.TOKEN_MINUTES,
            "user": profile(user["id"])}


def profile(user_id: int) -> dict:
    with connect() as conn:
        row = one_row(conn, "SELECT u.id, u.role, u.email, u.mobile, u.mobile_verified, p.full_name, p.dob, p.pan_masked, "
                            "p.pin_code, p.city, p.kyc_status, p.kyc_note, p.renewal_reminders FROM users u "
                            "LEFT JOIN customer_profiles p ON p.user_id = u.id WHERE u.id = %s", (user_id,))
    if not row:
        raise ApiError(404, "Not found")
    out = {"id": row["id"], "role": row["role"], "email": row["email"], "mobile": row["mobile"],
           "mobileVerified": row["mobile_verified"], "fullName": row["full_name"]}
    if row["role"] == "CUSTOMER":
        out.update({"dob": row["dob"], "age": age_on(row["dob"], config.today()), "panMasked": row["pan_masked"],
                    "pinCode": row["pin_code"], "city": row["city"], "kycStatus": row["kyc_status"], "kycNote": row["kyc_note"],
                    "renewalReminders": row["renewal_reminders"]})
    return out


@router.get("/me")
def me(user: User = Depends(any_user)):
    return profile(user.id)


class KycResubmit(BaseModel):
    full_name: str
    dob: date
    pan: str
    pin_code: str


@router.put("/me/kyc")
def resubmit_kyc(body: KycResubmit, user: User = Depends(customer_only)):
    errors = {}
    if len(body.full_name.strip()) < 2:
        errors["full_name"] = "Enter your full name as on PAN"
    if age_on(body.dob, config.today()) < 18:
        errors["dob"] = "You must be at least 18 years old"
    pan = body.pan.strip().upper()
    if not PAN.match(pan):
        errors["pan"] = f"PAN must be 10 characters: 5 letters, 4 digits, 1 letter. You entered {len(pan)}"
    if not PIN.match(body.pin_code.strip()):
        errors["pin_code"] = "PIN code must be 6 digits"
    if errors:
        raise ApiError(400, "Validation failed", errors)
    with connect() as conn:
        current = one_row(conn, "SELECT kyc_status FROM customer_profiles WHERE user_id = %s FOR UPDATE", (user.id,))
        if current["kyc_status"] != "REJECTED":
            raise ApiError(409, "You can resubmit KYC only after it was rejected")
        if one_row(conn, "SELECT 1 FROM customer_profiles WHERE pan_hash = %s AND user_id <> %s", (security.pan_hash(pan), user.id)):
            raise ApiError(409, "This PAN is already registered")
        conn.execute("UPDATE customer_profiles SET full_name = %s, dob = %s, pan_encrypted = %s, pan_masked = %s, pan_hash = %s, "
                     "pin_code = %s, city = %s, kyc_status = 'PENDING', kyc_note = NULL, kyc_reviewed_by = NULL, "
                     "kyc_reviewed_at = NULL WHERE user_id = %s",
                     (body.full_name.strip(), body.dob, security.encrypt_pan(pan), security.mask_pan(pan), security.pan_hash(pan),
                      body.pin_code.strip(), city_for_pin(body.pin_code.strip()), user.id))
        audit(conn, user.id, "KYC_RESUBMITTED", "user", user.id)
    return profile(user.id)
