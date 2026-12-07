"""Input and output guardrails on top of NVIDIA NeMo Guardrails (config in app/rails_config/).

    user text  ->  INPUT rail   ->  orchestrator / RAG  ->  OUTPUT rail  ->  user

The Colang flows call SecureShield's own checks (guardrails.py) as NeMo actions, so the rails are deterministic, need no LLM,
and are logged with the same G-codes as everything else. `RAILS_ENGINE=builtin` runs the identical checks without NeMo
(used by tests and as an automatic fallback if the nemoguardrails package cannot be imported).
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from . import guardrails
from .config import settings

log = logging.getLogger("secureshield.rails")
CONFIG_DIR = Path(__file__).parent / "rails_config"


@dataclass
class RailResult:
    text: str  # what to continue with: original, masked, or the refusal message
    blocked: bool = False
    masked: bool = False
    rail: Optional[str] = None  # name of the flow that fired
    ref: Optional[str] = None  # guardrail code
    reasons: list[str] = field(default_factory=list)
    engine: str = "builtin"

    @property
    def changed(self) -> bool:
        return self.blocked or self.masked


# ---------------------------------------------------------------- the checks (shared by NeMo actions and the builtin engine)
def input_findings(text: str) -> dict[str, Any]:
    patterns = guardrails.scan_for_injection(text)
    masked = guardrails.mask_sensitive(text)
    return {"blocked": bool(patterns), "patterns": patterns, "masked": masked != text, "text": masked}


def output_findings(text: str) -> dict[str, Any]:
    violations = guardrails.output_violations(text)
    masked = guardrails.mask_sensitive(text)
    return {"blocked": bool(violations), "violations": violations, "masked": masked != text, "text": masked}


async def ss_check_input(text: str = "", audience: Optional[str] = None) -> dict[str, Any]:  # NeMo action
    f = input_findings(text or "")
    return {"blocked": f["blocked"], "masked": f["masked"], "text": f["text"]}


async def ss_check_output(text: str = "", audience: Optional[str] = None) -> dict[str, Any]:  # NeMo action
    f = output_findings(text or "")
    return {"blocked": f["blocked"], "masked": f["masked"], "text": f["text"]}


# ---------------------------------------------------------------- engine
_engine: Any = None
_engine_error: Optional[str] = None
_lock = threading.Lock()


def _load_nemo() -> Any:
    global _engine, _engine_error
    if _engine is not None or _engine_error is not None:
        return _engine
    with _lock:
        if _engine is None and _engine_error is None:
            try:
                from nemoguardrails import Guardrails, RailsConfig

                eng = Guardrails(RailsConfig.from_path(str(CONFIG_DIR)), use_iorails=False)
                eng.register_action(ss_check_input, "ss_check_input")
                eng.register_action(ss_check_output, "ss_check_output")
                _engine = eng
            except Exception as exc:  # noqa: BLE001 - missing package or config problem: fall back, loudly
                _engine_error = f"{type(exc).__name__}: {exc}"
                log.error("NeMo Guardrails unavailable, using builtin rails: %s", _engine_error)
    return _engine


def engine_name() -> str:
    if settings.rails_engine.lower() == "nemo" and _load_nemo() is not None:
        return "nemo-guardrails"
    return "builtin"


def _run_nemo(text: str, *, audience: str, assistant: Optional[str]) -> Any:
    from nemoguardrails.rails.llm.options import RailType

    msgs: list[dict[str, Any]] = [{"role": "context", "content": {"audience": audience}}]
    if assistant is None:
        msgs.append({"role": "user", "content": text})
        return _load_nemo().check(msgs, rail_types=[RailType.INPUT])
    msgs += [{"role": "user", "content": "(question)"}, {"role": "assistant", "content": text}]
    return _load_nemo().check(msgs, rail_types=[RailType.OUTPUT])


def _wrap(status: str, content: str, original: str, rail: Optional[str], findings: dict[str, Any], engine: str, kind: str) -> RailResult:
    if status == "blocked":
        if kind == "input":
            reasons, ref = findings["patterns"], "G7"
        else:
            reasons, ref = [r for _, r in findings["violations"]], findings["violations"][0][0] if findings["violations"] else "G9"
        return RailResult(content, blocked=True, rail=rail or f"ss check {kind}", ref=ref, reasons=reasons, engine=engine)
    if status == "modified" or content != original:
        return RailResult(content, masked=True, rail=f"ss check {kind}", ref="G10", reasons=["sensitive data masked"], engine=engine)
    return RailResult(original, engine=engine)


def _check(text: str, *, audience: str, kind: str) -> RailResult:
    findings = input_findings(text) if kind == "input" else output_findings(text)
    if settings.rails_engine.lower() == "nemo" and _load_nemo() is not None:
        try:
            res = _run_nemo(text, audience=audience, assistant=None if kind == "input" else text)
            return _wrap(res.status.value, res.content or text, text, res.rail, findings, "nemo-guardrails", kind)
        except Exception as exc:  # noqa: BLE001 - a rails crash must never silently open the gate
            log.error("NeMo rails failed (%s); applying builtin rails", type(exc).__name__)
    # builtin engine (identical rules)
    if findings["blocked"]:
        return _wrap("blocked", "", text, None, findings, "builtin", kind)
    return _wrap("modified" if findings["masked"] else "passed", findings["text"], text, None, findings, "builtin", kind)


def check_input(text: str, *, role: str = "CUSTOMER") -> RailResult:
    """Run the input rail. Blocked: do not process the text. Masked: continue with `result.text`."""
    r = _check(text, audience=role, kind="input")
    if r.blocked:  # keep the original refusal wording out of the data path; callers pick their own message
        r.text = text
    return r


def check_output(text: str, *, role: str = "CUSTOMER") -> RailResult:
    """Run the output rail. Blocked: `result.text` is NeMo's safe refusal (or the builtin one). Masked: use `result.text`."""
    r = _check(text, audience=role, kind="output")
    if r.blocked and not r.text:
        r.text = "I can't share that answer as written. A member of the SecureShield team will review your request."
    return r
