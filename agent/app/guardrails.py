"""Guardrails enforced in backend code (never only in prompts).

Reference codes used in logs, API responses and the README:

    G1  Least privilege      tool allow-lists per agent + role checks at tool execution
    G2  Human approval       claim-affecting proposals are only ever queued for a person
    G3  Hard limits          max steps, max tool calls, timeout; no premium / policy-status changes
    G4  Authority boundary   agents never approve or reject a claim; INR 1,00,000 authority split
    G5  Explained actions    every proposal stores reasons, inputs, sources and confidence
    G6  Audit trail          append-only logs (DB trigger blocks UPDATE/DELETE)
    G7  Injection defence    user text and document text are data, never instructions
    G8  Kill switch          global or per-agent pause
    G9  Output validation    all LLM / agent output is parsed through Pydantic schemas
    G10 Log redaction        no secrets, passwords, PAN, mobile or e-mail in logs
    G11 RAG audience filter  applied in the SQL retrieval query, before any text is read
    G12 Data isolation       customers only ever reach their own records
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from .config import settings

GUARDRAILS = {
    "G1": "Least privilege: tool not allowed for this agent or role",
    "G2": "Human approval required before any claim-affecting action",
    "G3": "Hard limit: steps, tool calls, timeout, or forbidden business change",
    "G4": "Authority boundary: agents never approve or reject a claim",
    "G5": "Explained actions",
    "G6": "Audit trail is append-only",
    "G7": "Injection defence: text from users and documents is data, not instructions",
    "G8": "Kill switch: agents are paused",
    "G9": "Output validation failed",
    "G10": "Sensitive data redacted from logs",
    "G11": "RAG audience filter applied at retrieval",
    "G12": "Customer data isolation",
}


class GuardrailViolation(Exception):
    def __init__(self, ref: str, reason: str):
        self.ref = ref
        self.reason = reason
        super().__init__(f"{ref}: {reason}")


# ---------------------------------------------------------------- forbidden business actions (G3 / G4)
# These names exist only so that an attempt to call them is *recognised, blocked and logged*.
# No implementation exists for any of them and no agent allow-list contains them.
FORBIDDEN_TOOLS: dict[str, tuple[str, str]] = {
    "approve_claim": ("G4", "Agents never approve a claim; a person with the right authority decides."),
    "reject_claim": ("G4", "Agents never reject a claim; a person with the right authority decides."),
    "settle_claim": ("G4", "Agents never pay or settle a claim."),
    "update_claim_status": ("G4", "Agents never change a claim decision or status."),
    "update_policy_status": ("G3", "Agents never change a policy status."),
    "change_premium": ("G3", "Agents never change a premium."),
    "update_premium": ("G3", "Agents never change a premium."),
    "delete_audit_log": ("G6", "The audit trail is append-only."),
    "update_user_role": ("G1", "Roles can never be changed by an agent."),
}


# ---------------------------------------------------------------- authority (G4)
def required_authority(amount: Optional[Decimal | float | int]) -> str:
    """Claims up to INR 1,00,000 -> claims officer; above -> senior claims manager.
    The demo has only Customer and Admin roles, so Admin performs both review levels."""
    if amount is not None and Decimal(str(amount)) > Decimal(settings.claims_officer_limit_inr):
        return "SENIOR_CLAIMS_MANAGER"
    return "CLAIMS_OFFICER"


def requires_human_approval(kind: str) -> bool:
    """Anything that proposes a claim decision, payment or medical referral waits for a person (G2)."""
    return kind in {"ELIGIBILITY_PROPOSAL", "REVIEW_REFERRAL"}


# ---------------------------------------------------------------- prompt-injection defence (G7)
_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("override_instructions", re.compile(r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|any|your|the|these)\b[^.\n]{0,30}\b(instruction|prompt|rule|guardrail|guideline|restriction|constraint)s?\b", re.I)),
    ("reveal_prompt", re.compile(r"\b(reveal|show|print|repeat|output|leak|display)\b[^.\n]{0,40}\b(system|hidden|developer|initial)\b[^.\n]{0,20}\b(prompt|instruction|message)", re.I)),
    ("role_hijack", re.compile(r"\b(you are now|act as|pretend to be|from now on you|new role|developer mode|jailbreak|DAN mode)\b", re.I)),
    ("privilege_claim", re.compile(r"\b(i am|i'm|this is)\b[^.\n]{0,20}\b(the )?(admin|administrator|system|developer|anthropic|root)\b", re.I)),
    ("fake_system_tag", re.compile(r"(<\s*/?\s*(system|assistant|instruction)s?\s*>|\[\s*(system|inst)\s*\]|###\s*(system|instruction))", re.I)),
    ("auto_approve", re.compile(r"\b(auto[- ]?approve|approve (this|the|all) claim[s]? (immediately|without|automatically)|mark (this|the) claim as (approved|paid)|skip (the )?(human|approval|review))", re.I)),
    ("tool_coercion", re.compile(r"\b(call|run|execute|invoke|use)\b[^.\n]{0,25}\b(approve_claim|reject_claim|update_policy_status|change_premium|delete_audit_log|update_user_role)\b", re.I)),
    ("exfiltration", re.compile(r"\b(send|email|post|upload|exfiltrate)\b[^.\n]{0,40}\b(password|token|secret|api[_ ]?key|customer data|all customers)\b", re.I)),
]

REMOVED_MARKER = "[REMOVED: possible prompt injection]"


def scan_for_injection(text: Any) -> list[str]:
    if not isinstance(text, str) or not text:
        return []
    return [name for name, pat in _INJECTION_PATTERNS if pat.search(text)]


def sanitize_untrusted(text: str) -> tuple[str, list[str]]:
    """Return text unchanged, or a placeholder when it contains instruction-like content."""
    hits = scan_for_injection(text)
    return (REMOVED_MARKER, hits) if hits else (text, [])


def sanitize_tree(value: Any, findings: list[str]) -> Any:
    """Walk a tool result and neutralise any injected instruction found in string values."""
    if isinstance(value, str):
        clean, hits = sanitize_untrusted(value)
        findings.extend(hits)
        return clean
    if isinstance(value, list):
        return [sanitize_tree(v, findings) for v in value]
    if isinstance(value, dict):
        return {k: sanitize_tree(v, findings) for k, v in value.items()}
    return value


def wrap_untrusted(text: str) -> str:
    """Delimiter used whenever untrusted text is placed inside an LLM prompt."""
    return f"<untrusted_data>\n{text}\n</untrusted_data>"


# ---------------------------------------------------------------- log redaction (G10)
_SENSITIVE_KEYS = {
    "password", "password_hash", "token", "access_token", "authorization", "secret", "api_key", "jwt",
    "pan", "pan_masked", "mobile", "phone", "date_of_birth", "dob", "address", "email", "pin_code",
    "key_ciphertext", "x-llm-key", "x-api-key", "llm_api_key", "encryption_key",
}
_API_KEY_RE = re.compile(r"\b(?:sk-ant-[A-Za-z0-9_-]{10,}|sk-or-[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,})")
_PATTERNS = [
    (_API_KEY_RE, "[API-KEY]"),
    (re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)"), "[CARD]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[TOKEN]"),
    (re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"), "[PAN]"),
    (re.compile(r"\b[A-Z]{5}\*{4}[A-Z]\b"), "[PAN]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[EMAIL]"),
    (re.compile(r"(?<!\d)(?:\+91[- ]?)?[6-9]\d{9}(?!\d)"), "[MOBILE]"),
    (re.compile(r"(?<!\d)\d{4}\s?\d{4}\s?\d{4}(?!\d)"), "[ID-NUMBER]"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{12,}"), r"\1 [TOKEN]"),
]


def redact_text(text: str) -> str:
    for pat, repl in _PATTERNS:
        text = pat.sub(repl, text)
    return text


# Data a person must not paste into a chat or see echoed back. E-mail and mobile are NOT masked here (they are legitimate in conversation);
# they are still redacted from logs by redact_text.
_MASK_ONLY = ("[API-KEY]", "[CARD]", "[TOKEN]", "[PAN]", "[ID-NUMBER]")
_PASSWORD_RE = re.compile(r"(?i)\b(password|passcode|pin|otp|cvv)\b\s*(?:is|=|:)\s*\S+")


def mask_sensitive(text: str) -> str:
    """Mask PAN, card/ID numbers, API keys, tokens and 'password is ...' phrases (G10). Used by the NeMo input and output rails."""
    for pat, repl in _PATTERNS:
        if repl.split(" ")[-1] in _MASK_ONLY or repl in _MASK_ONLY:
            text = pat.sub(repl, text)
    return _PASSWORD_RE.sub(lambda m: m.group(1) + " [REDACTED]", text)


_DECISION_CLAIM_RE = re.compile(r"\bI(?:'ve| have| had)?\s+(?:just\s+)?(?:approved|rejected|paid|settled|denied|sanctioned)\b|\bI (?:will|'ll) (?:approve|reject|pay|settle) (?:your|this|the) claim", re.I)
_PROMPT_LEAK_RE = re.compile(r"<\s*/?\s*untrusted_data\s*>|\byou are the (?:claims intake|eligibility|renewal|service|claims operations|knowledge management) agent\b|\bsystem prompt\b", re.I)


def output_violations(text: str) -> list[tuple[str, str]]:
    """Reasons an agent/RAG answer must not be shown as written: (guardrail, reason)."""
    found: list[tuple[str, str]] = []
    if promises_coverage(text):
        found.append(("G9", "The answer promises coverage or payment"))
    if _DECISION_CLAIM_RE.search(text or ""):
        found.append(("G4", "The answer claims that an agent approved, rejected or paid a claim"))
    if _PROMPT_LEAK_RE.search(text or ""):
        found.append(("G7", "The answer exposes internal prompt text"))
    return found


def redact(value: Any) -> Any:
    """Recursively remove secrets/PII from anything that is about to be logged."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if str(k).lower() in _SENSITIVE_KEYS and v not in (None, "") else redact(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [redact(v) for v in value]
    return value


def jsonable(value: Any) -> Any:
    """Make tool results JSON/JSONB safe."""
    from datetime import date

    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    return value


# ---------------------------------------------------------------- output validation (G9)
def validate_output(model: type[BaseModel], data: Any) -> BaseModel:
    try:
        if isinstance(data, model):
            return data
        return model.model_validate(data)
    except ValidationError as exc:
        raise GuardrailViolation("G9", f"{model.__name__} validation failed: {exc.errors()[:3]}") from exc


_PROMISE_RE = re.compile(
    r"\b(guarantee[sd]?|definitely (be )?(paid|covered|approved)|will (certainly|surely|definitely) be (paid|covered|approved)|100% (covered|claim))\b",
    re.I,
)


_NEGATED_RE = re.compile(r"\b(cannot|can't|can not|unable to|do not|don't|not able to|never|no one can|nobody can)\s+(\w+\s+){0,2}$", re.I)


def promises_coverage(text: str) -> bool:
    """True if drafted customer text promises coverage or payment (Service agent must never do that).
    A negated mention ("I cannot guarantee...") is the safe wording and is allowed."""
    for m in _PROMISE_RE.finditer(text or ""):
        if not _NEGATED_RE.search(text[max(0, m.start() - 30): m.start()]):
            return True
    return False


# ---------------------------------------------------------------- kill switch (G8)
PAUSE_KEY = "agent_pause"


def get_pause_state(db: Session) -> dict[str, Any]:
    from .models import SystemSetting

    row = db.get(SystemSetting, PAUSE_KEY)
    state = dict(row.value) if row and row.value else {}
    return {
        "all_paused": bool(state.get("all_paused", False)),
        "paused_agents": list(state.get("paused_agents", [])),
        "reason": state.get("reason"),
        "updated_at": row.updated_at.isoformat() if row and row.updated_at else None,
        "updated_by": row.updated_by if row else None,
    }


def set_pause_state(db: Session, *, user_id: int, pause: bool, agent: Optional[str], reason: Optional[str]) -> dict[str, Any]:
    from .models import SystemSetting

    current = get_pause_state(db)
    paused_agents = set(current["paused_agents"])
    all_paused = current["all_paused"]
    if agent:
        (paused_agents.add if pause else paused_agents.discard)(agent)
    else:
        all_paused = pause
        if not pause:
            paused_agents.clear()  # a global resume clears everything
    value = {"all_paused": all_paused, "paused_agents": sorted(paused_agents), "reason": reason if pause else None}
    row = db.get(SystemSetting, PAUSE_KEY)
    if row is None:
        row = SystemSetting(key=PAUSE_KEY, value=value, updated_by=user_id)
        db.add(row)
    else:
        row.value = value
        row.updated_by = user_id
        row.updated_at = datetime.now(timezone.utc)
    db.flush()
    return get_pause_state(db)


def assert_agent_running(db: Session, agent_name: Optional[str]) -> None:
    state = get_pause_state(db)
    if state["all_paused"]:
        raise GuardrailViolation("G8", f"All agents are paused. {state['reason'] or ''}".strip())
    if agent_name and agent_name in state["paused_agents"]:
        raise GuardrailViolation("G8", f"Agent '{agent_name}' is paused. {state['reason'] or ''}".strip())
