import base64
import hashlib
import hmac
import os
import re
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core import config


def hash_password(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def check_password(password, hashed):
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def make_token(user_id, role):
    exp = datetime.now(timezone.utc) + timedelta(minutes=config.TOKEN_MINUTES)
    return jwt.encode({"sub": str(user_id), "role": role, "exp": exp}, config.JWT_SECRET, algorithm="HS256")


def read_token(token):
    try:
        return jwt.decode(token, config.JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


def pan_key():
    return hashlib.sha256((config.JWT_SECRET + ":pan-key").encode()).digest()


def encrypt_pan(pan):
    nonce = os.urandom(12)
    return base64.b64encode(nonce + AESGCM(pan_key()).encrypt(nonce, pan.encode(), None)).decode()


def decrypt_pan(value):
    raw = base64.b64decode(value)
    return AESGCM(pan_key()).decrypt(raw[:12], raw[12:], None).decode()


def pan_hash(pan):
    return hmac.new(pan_key(), pan.upper().encode(), hashlib.sha256).hexdigest()


def mask_pan(pan):
    return pan[:5] + "****" + pan[-1]


def mask_text(text):
    text = re.sub(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b", "[PAN]", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[EMAIL]", text)
    return re.sub(r"(?:\+91[\s-]?)?\b[6-9]\d{4}[\s-]?\d{5}\b", "[MOBILE]", text)
