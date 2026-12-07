"""Text normalisation, embedding providers, reranker and the LLM client (server key or the user's own key).

Defaults: BAAI/bge-m3 embeddings (multilingual) + BAAI/bge-reranker-v2-m3 reranking. Both run locally through
sentence-transformers. `EMBEDDING_PROVIDER=hash` / `RERANKER_PROVIDER=none` give a fully offline fallback
(used by the test-suite). The LLM is optional; the agents work without one.
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import logging
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Optional

import requests

from .config import settings

log = logging.getLogger("secureshield.llm")

# ---------------------------------------------------------------- tokenisation (Unicode aware, English stemming only for ASCII words)
STOPWORDS = frozenset(
    """a an and are as at be been but by can could did do does for from had has have how i if in into is it its
    me my of on or our please should so than that the their them then there these they this to us was we were what
    when where which who whom why will with would you your about above also any all not no yes tell give show
    pre inr rs rupee rupees much many some such per via etc long often soon need needs get gets take takes work works happen happens""".split()
)
HINDI_STOPWORDS = frozenset("का की के है हैं में से को पर और यह वह एक तो भी कि क्या मैं मेरा मेरी मेरे कर करें करना हो था थी थे ने लिए कोई ही या जो कब कैसे क्यों कितने कितना कितनी कौन कहाँ कहां जाता जाती जाते".split())

_SUFFIXES = ("ations", "ation", "ings", "ing", "ies", "ied", "ed", "es", "al", "e", "s", "y")
_SYNONYMS = {"ped": "exist", "preexisting": "exist", "approve": "approv"}
# word characters of any script, plus the Indic blocks (Devanagari ... Malayalam) whose vowel signs `\w` would otherwise split on
_WORD_RE = re.compile(r"(?:[^\W_]|[ऀ-෿])+")

_SCRIPT_RANGES = {  # first script that makes up >= 30% of the letters decides the language
    "hi": (0x0900, 0x097F), "bn": (0x0980, 0x09FF), "pa": (0x0A00, 0x0A7F), "gu": (0x0A80, 0x0AFF),
    "ta": (0x0B80, 0x0BFF), "te": (0x0C00, 0x0C7F), "kn": (0x0C80, 0x0CFF), "ml": (0x0D00, 0x0D7F),
}


def detect_language(text: str) -> str:
    """Script-based language hint ('en' for Latin script). Hinglish typed in Latin letters is 'en'; a stored language preference refines that."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    for lang, (lo, hi) in _SCRIPT_RANGES.items():
        if sum(lo <= ord(c) <= hi for c in letters) / len(letters) >= 0.3:
            return lang
    return "en"


def stem(tok: str) -> str:
    if tok.isdigit():
        return tok
    for suf in _SUFFIXES:
        if tok.endswith(suf) and len(tok) - len(suf) >= 3:
            tok = tok[: -len(suf)]
            break
    if len(tok) > 3 and tok[-1] == tok[-2] and tok[-1] not in "sz":  # cancell -> cancel, plann -> plan
        tok = tok[:-1]
    return tok


def tokenize(text: str) -> list[str]:
    """Lower-case, glue Indian digit grouping (1,00,000 -> 100000), stem ASCII words, drop stopwords. Non-Latin words are kept whole."""
    text = re.sub(r"(?<=\d),(?=\d)", "", text.lower()).replace("\u0964", " ").replace("\u0965", " ")  # danda / double danda are punctuation
    out = []
    for raw in _WORD_RE.findall(text):
        if raw.isascii():
            tok = _SYNONYMS.get(raw, raw)
            if tok in STOPWORDS:
                continue
            tok = stem(tok)
            if len(tok) >= 2 or tok.isdigit():
                out.append(tok)
        elif raw not in HINDI_STOPWORDS:
            out.append(raw)
    return out


# ---------------------------------------------------------------- embeddings
class EmbedderUnavailable(RuntimeError):
    """The configured embedding/reranker model cannot be loaded (missing package, no network for the first download...)."""


class EmbeddingProvider:
    name = "base"
    dim = settings.embedding_dim
    lexical = False  # True: no semantic knowledge, retrieval also applies a term-coverage check

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed(self, text: str) -> list[float]:
        return self.embed_many([text])[0]


class HashEmbedder(EmbeddingProvider):
    """Feature-hashed bag of stemmed unigrams + bigrams (sub-linear tf, L2 normalised). Offline fallback, not semantic."""

    name = "hash"
    lexical = True

    def __init__(self, dim: int):
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        toks = tokenize(text)
        feats: Counter[str] = Counter(toks)
        bigrams = Counter(f"{a}_{b}" for a, b in zip(toks, toks[1:]))
        vec = [0.0] * self.dim
        for feat, tf, weight in [(f, c, 1.0) for f, c in feats.items()] + [(f, c, 0.6) for f, c in bigrams.items()]:
            h = hashlib.md5(feat.encode()).digest()
            idx = int.from_bytes(h[:4], "little") % self.dim
            sign = 1.0 if h[4] % 2 == 0 else -1.0
            vec[idx] += sign * weight * (1.0 + math.log(tf))
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]


def _load_sentence_transformer(model: str, device: Optional[str]):
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise EmbedderUnavailable("sentence-transformers is not installed: pip install sentence-transformers") from exc
    try:
        return SentenceTransformer(model, device=device or None)
    except Exception as exc:  # noqa: BLE001 - network / disk / auth problems all mean "cannot load"
        raise EmbedderUnavailable(f"could not load embedding model '{model}': {type(exc).__name__}: {exc}") from exc


class BgeM3Embedder(EmbeddingProvider):
    """BAAI/bge-m3 dense embeddings (1024-dim, multilingual, up to 8192 tokens). Cosine similarity on normalised vectors."""

    name = "bge-m3"

    def __init__(self, model: str = "", device: str = "", batch_size: int = 16, loader: Optional[Callable[[str, Optional[str]], Any]] = None):
        self.model_name = model or "BAAI/bge-m3"
        self.batch_size = batch_size
        self.model = (loader or _load_sentence_transformer)(self.model_name, device or None)
        self.dim = int(self.model.get_sentence_embedding_dimension())

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        vecs = self.model.encode(texts, batch_size=self.batch_size, normalize_embeddings=True, show_progress_bar=False)
        return [[float(x) for x in v] for v in vecs]


class SentenceTransformerEmbedder(BgeM3Embedder):
    name = "sentence-transformers"

    def __init__(self, model: str, device: str = "", batch_size: int = 16, loader: Optional[Callable] = None):
        super().__init__(model or "sentence-transformers/all-MiniLM-L6-v2", device, batch_size, loader)


class OpenAIEmbedder(EmbeddingProvider):
    name = "openai"

    def __init__(self, model: str, api_key: str, base_url: str, dim: int):
        self.model, self.api_key, self.base_url, self.dim = model or "text-embedding-3-small", api_key, base_url.rstrip("/"), dim

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        resp = requests.post(
            f"{self.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "input": texts, "dimensions": self.dim},
            timeout=settings.llm_timeout_seconds,
        )
        resp.raise_for_status()
        vectors = [d["embedding"] for d in sorted(resp.json()["data"], key=lambda d: d.get("index", 0))]
        return [self._fit(v) for v in vectors]

    def _fit(self, v: list[float]) -> list[float]:
        """If the endpoint ignores `dimensions` (it can on some Gemini endpoints), truncate and re-normalise.
        gemini-embedding-001 is a Matryoshka model, so its leading dimensions are a valid smaller embedding."""
        if len(v) <= self.dim:
            return v
        v = v[: self.dim]
        norm = sum(x * x for x in v) ** 0.5 or 1.0
        return [x / norm for x in v]


_embedder: Optional[EmbeddingProvider] = None
_embedder_override: Optional[EmbeddingProvider] = None
_load_lock = threading.Lock()


def set_embedder(emb: Optional[EmbeddingProvider]) -> None:
    """Tests inject a stand-in model here."""
    global _embedder_override
    _embedder_override = emb


def get_embedder() -> EmbeddingProvider:
    global _embedder
    if _embedder_override is not None:
        return _embedder_override
    if _embedder is None:
        with _load_lock:
            if _embedder is None:
                provider = settings.embedding_provider.lower()
                if provider in ("bge-m3", "bge_m3", "bgem3"):
                    emb: EmbeddingProvider = BgeM3Embedder(settings.embedding_model, settings.embedding_device, settings.embedding_batch_size)
                elif provider == "sentence-transformers":
                    emb = SentenceTransformerEmbedder(settings.embedding_model, settings.embedding_device, settings.embedding_batch_size)
                elif provider == "openai":
                    emb = OpenAIEmbedder(settings.embedding_model, settings.embedding_api_key, settings.embedding_base_url, settings.embedding_dim)
                else:
                    emb = HashEmbedder(settings.embedding_dim)
                if emb.dim != settings.embedding_dim:
                    raise RuntimeError(f"Embedding dimension {emb.dim} != EMBEDDING_DIM {settings.embedding_dim}. Fix .env and run `python seed.py --reset`.")
                _embedder = emb
    return _embedder


def embedder_is_lexical() -> bool:
    return get_embedder().lexical


# ---------------------------------------------------------------- reranker
class Reranker:
    name = "base"

    def score(self, query: str, passages: list[str]) -> list[float]:
        """Relevance of each passage to the query, 0..1."""
        raise NotImplementedError


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x)) if x > -500 else 0.0


class BgeReranker(Reranker):
    """BAAI/bge-reranker-v2-m3 cross-encoder (multilingual). Reads query and passage together, so it is far more precise than
    embedding similarity; it is applied only to the small fused candidate set."""

    name = "bge-reranker-v2-m3"

    def __init__(self, model: str = "", device: str = "", max_length: int = 512, loader: Optional[Callable[[str, Optional[str], int], Any]] = None):
        self.model_name = model or "BAAI/bge-reranker-v2-m3"

        def _default(name: str, dev: Optional[str], max_len: int):
            try:
                from sentence_transformers import CrossEncoder
            except ImportError as exc:
                raise EmbedderUnavailable("sentence-transformers is not installed: pip install sentence-transformers") from exc
            try:
                return CrossEncoder(name, device=dev or None, max_length=max_len)
            except Exception as exc:  # noqa: BLE001
                raise EmbedderUnavailable(f"could not load reranker '{name}': {type(exc).__name__}: {exc}") from exc

        self.model = (loader or _default)(self.model_name, device or None, max_length)

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        raw = self.model.predict([(query, p) for p in passages], show_progress_bar=False)
        return [float(r) if 0.0 <= float(r) <= 1.0 else _sigmoid(float(r)) for r in raw]


_reranker: Optional[Reranker] = None
_reranker_loaded = False
_reranker_override: Any = "unset"


def set_reranker(rr: Optional[Reranker]) -> None:
    """Tests inject a stand-in here (None = disable)."""
    global _reranker_override
    _reranker_override = rr


def reset_reranker_override() -> None:
    global _reranker_override
    _reranker_override = "unset"


def get_reranker() -> Optional[Reranker]:
    global _reranker, _reranker_loaded
    if _reranker_override != "unset":
        return _reranker_override
    if not _reranker_loaded:
        with _load_lock:
            if not _reranker_loaded:
                if settings.reranker_provider.lower() in ("bge", "bge-reranker", "bge-reranker-v2-m3"):
                    _reranker = BgeReranker(settings.reranker_model, settings.embedding_device, settings.reranker_max_length)
                _reranker_loaded = True
    return _reranker


# ---------------------------------------------------------------- LLM client (optional; server key or the user's own key)
class LLMError(Exception):
    pass


PROVIDER_BASE_URLS = {
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
SUPPORTED_PROVIDERS = tuple(PROVIDER_BASE_URLS) + ("custom",)  # custom = any OpenAI-compatible endpoint (base_url required)


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    model: str
    api_key: str = field(repr=False, default="")  # never printed, logged or serialised
    base_url: str = ""
    source: str = "server"  # server | byok


class LLMClient:
    """Minimal JSON-in/JSON-out chat client for Anthropic or any OpenAI-compatible endpoint (OpenAI, Groq, OpenRouter...)."""

    def __init__(self, cfg: Optional[LLMConfig] = None) -> None:
        if cfg is None:
            cfg = LLMConfig(settings.llm_provider.lower(), settings.llm_model, settings.llm_api_key, settings.llm_base_url, "server")
            if settings.byok_required:  # the server's own key is never used when BYOK is mandatory
                cfg = LLMConfig("none", "", "", "", "server")
        self.cfg = cfg
        self.provider = cfg.provider

    @property
    def enabled(self) -> bool:
        return self.provider in SUPPORTED_PROVIDERS and bool(self.cfg.api_key and self.cfg.model)

    def describe(self) -> dict[str, Any]:
        if not self.enabled:
            return {"mode": "none"}
        return {"mode": self.cfg.source, "provider": self.provider, "model": self.cfg.model}

    def _endpoint(self) -> str:
        return (self.cfg.base_url or PROVIDER_BASE_URLS.get(self.provider, "")).rstrip("/")

    def complete(self, system: str, user: str, *, context: Optional[str] = None, max_tokens: int = 700, timeout: Optional[float] = None) -> str:
        """Prompt layout is  SYSTEM (static) + CONTEXT (retrieved chunks, deterministic order) + USER (question and per-request memory).
        Stable content comes first so provider prefix caches hit: Anthropic through `cache_control` breakpoints, OpenAI-compatible
        endpoints through their automatic prefix caching (identical leading messages)."""
        if not self.enabled:
            raise LLMError("LLM is not configured")
        timeout = min(timeout or settings.llm_timeout_seconds, settings.llm_timeout_seconds)
        try:
            if self.provider == "anthropic":
                blocks: list[dict[str, Any]] = []
                if context:
                    blocks.append({"type": "text", "text": context, "cache_control": {"type": "ephemeral"}})
                blocks.append({"type": "text", "text": user})
                r = requests.post(
                    self._endpoint() + "/v1/messages",
                    headers={"x-api-key": self.cfg.api_key, "anthropic-version": "2023-06-01"},
                    json={"model": self.cfg.model, "max_tokens": max_tokens,
                          "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                          "messages": [{"role": "user", "content": blocks}]},
                    timeout=timeout,
                )
                r.raise_for_status()
                return "".join(b.get("text", "") for b in r.json()["content"])
            messages = [{"role": "system", "content": system}]
            if context:
                messages.append({"role": "user", "content": context})
            messages.append({"role": "user", "content": user})
            r = requests.post(
                self._endpoint() + "/chat/completions",
                headers={"Authorization": f"Bearer {self.cfg.api_key}"},
                json={"model": self.cfg.model, "max_tokens": max_tokens, "temperature": 0, "messages": messages},
                timeout=timeout,
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except (requests.RequestException, KeyError, ValueError) as exc:
            raise LLMError(f"LLM request failed: {type(exc).__name__}") from exc  # never include the response body or headers

    def complete_json(self, system: str, user: str, **kw: Any) -> Any:
        text = self.complete(system, user, **kw)
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            raise LLMError("LLM did not return JSON")
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise LLMError("LLM returned invalid JSON") from exc


_llm: Optional[LLMClient] = None  # global override (tests install a scripted fake here)
_default_llm: Optional[LLMClient] = None
_request_llm: contextvars.ContextVar[Optional[LLMClient]] = contextvars.ContextVar("request_llm", default=None)


def get_llm() -> LLMClient:
    """The LLM for the current request: the caller's own (BYOK) client, else a test override, else the server default."""
    global _default_llm
    per_request = _request_llm.get()
    if per_request is not None:
        return per_request
    if _llm is not None:
        return _llm
    if _default_llm is None:
        _default_llm = LLMClient()
    return _default_llm


def set_llm(client: Optional[LLMClient]) -> None:
    global _llm
    _llm = client


@contextlib.contextmanager
def use_llm(client: Optional[LLMClient]) -> Iterator[None]:
    """Bind a per-request LLM (the user's BYOK client) for the duration of one agent run / RAG query."""
    token = _request_llm.set(client)
    try:
        yield
    finally:
        _request_llm.reset(token)
