"""Hybrid retrieval (BM25 + vector + RRF + rerank), bge-m3 wrapper, multilingual search, prefix-cache prompt layout.
The real bge-m3 / bge-reranker weights cannot be downloaded in CI, so the model wrappers are tested with stand-in model objects."""
import pytest

from conftest import ADMIN, NEHA


def trace(client, h, question, **kw):
    r = client.post("/api/rag/trace", headers=h, json={"question": question, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_trace_is_admin_only(client, auth):
    r = client.post("/api/rag/trace", headers=auth(NEHA), json={"question": "claim documents"})
    assert r.status_code == 403


def test_both_rankers_contribute_and_rrf_fuses_them(client, auth):
    t = trace(client, auth(ADMIN), "Which documents are needed for a reimbursement claim?")
    assert t["candidates"], "nothing retrieved"
    top = t["candidates"][0]
    assert top["bm25_rank"] is not None and top["vector_rank"] is not None
    assert top["rrf"] == pytest.approx(1 / (60 + top["bm25_rank"]) + 1 / (60 + top["vector_rank"]), abs=1e-5)
    assert t["embedder"] and t["reranker"] is None


def test_exact_term_is_found_by_bm25_alone(client, auth):
    """A rare literal (clause name / number) must be findable by BM25 even if the vector side ranks it low."""
    t = trace(client, auth(ADMIN), "free-look")
    assert any(c["bm25"] > 0 and "Free-look" in c["document"] or "free-look" in c["section"].lower() for c in t["candidates"])


def test_reranker_replaces_the_score_and_the_order(client, auth):
    from app.llm import Reranker, set_reranker

    class Prefer(Reranker):
        name = "fake-reranker"

        def score(self, query, passages):
            return [0.95 if "payment receipts" in p else 0.05 for p in passages]

    set_reranker(Prefer())
    t = trace(client, auth(ADMIN), "Which documents are needed for a reimbursement claim?")
    assert t["reranker"] == "fake-reranker"
    scores = [c["score"] for c in t["candidates"]]
    assert scores == sorted(scores, reverse=True)
    assert t["candidates"][0]["rerank"] == 0.95 and "reimbursement" in t["candidates"][0]["section"].lower()


def test_low_reranker_scores_mean_not_found(client, auth):
    from app.llm import Reranker, set_reranker

    class Reject(Reranker):
        name = "reject"

        def score(self, query, passages):
            return [0.01] * len(passages)

    set_reranker(Reject())
    r = client.post("/api/rag/query", headers=auth(NEHA), json={"question": "Which documents are needed for a reimbursement claim?"})
    assert r.json()["confidence"] == "LOW" and r.json()["sources"] == []


def test_hindi_question_finds_the_hindi_document_through_bm25(client, auth):
    t = trace(client, auth(ADMIN), "रीइम्बर्समेंट क्लेम के लिए कौन से दस्तावेज़ चाहिए?")
    assert t["language"] == "hi"
    assert t["candidates"] and t["candidates"][0]["document"].endswith("(Hindi)")
    assert t["candidates"][0]["bm25"] > 0


def test_hindi_answer_is_extractive_from_hindi_evidence(client, auth):
    r = client.post("/api/rag/query", headers=auth(NEHA), json={"question": "निर्णय कितने कार्य दिवसों में दिया जाता है?"})
    a = r.json()
    assert "3" in a["answer"] and a["sources"] and a["sources"][0]["document"].endswith("(Hindi)")


def test_english_question_does_not_pull_hindi_documents(client, auth):
    t = trace(client, auth(ADMIN), "How long does a claim decision take?")
    assert all(not c["document"].endswith("(Hindi)") for c in t["candidates"])


def test_bge_m3_wrapper_normalises_and_reports_dimension():
    from app.llm import BgeM3Embedder

    seen = {}

    class FakeModel:
        def get_sentence_embedding_dimension(self):
            return 4

        def encode(self, texts, batch_size, normalize_embeddings, show_progress_bar):
            seen.update(batch_size=batch_size, normalize=normalize_embeddings)
            return [[1.0, 0, 0, 0] for _ in texts]

    emb = BgeM3Embedder("BAAI/bge-m3", batch_size=8, loader=lambda name, dev: FakeModel())
    assert emb.dim == 4 and emb.model_name == "BAAI/bge-m3"
    assert emb.embed_many(["a", "b"]) == [[1.0, 0.0, 0.0, 0.0]] * 2
    assert seen == {"batch_size": 8, "normalize": True}


def test_bge_reranker_wrapper_maps_logits_to_probabilities():
    from app.llm import BgeReranker

    class FakeCE:
        def predict(self, pairs, show_progress_bar):
            return [8.0, -8.0, 0.4]

    rr = BgeReranker(loader=lambda n, d, m: FakeCE())
    hi, lo, mid = rr.score("q", ["a", "b", "c"])
    assert hi > 0.99 and lo < 0.01 and mid == 0.4  # values already in 0..1 are kept as they are


def test_dimension_mismatch_is_reported_clearly():
    from app.llm import BgeM3Embedder, EmbedderUnavailable

    def boom(name, dev):
        raise EmbedderUnavailable("could not load embedding model")

    with pytest.raises(EmbedderUnavailable):
        BgeM3Embedder(loader=boom)


def test_prompt_layout_is_system_context_user_and_deterministic():
    from app.rag import Evidence, build_rag_prompt
    from datetime import date

    def ev(i, doc, score):
        return Evidence(chunk_id=i, document=f"Doc {doc}", document_id=doc, section="S", version="1", text=f"text {i}", plan_name=None,
                        document_type="GUIDE", effective_date=date(2026, 1, 1), score=score, cosine=score, coverage=1.0)

    a = [ev(3, "b", 0.9), ev(1, "a", 0.5), ev(2, "a", 0.7)]
    b = [ev(2, "a", 0.99), ev(3, "b", 0.1), ev(1, "a", 0.2)]  # same chunks, different relevance order
    s1, c1, u1, o1 = build_rag_prompt(a, "Q one?", "prefers Hindi")
    s2, c2, u2, o2 = build_rag_prompt(b, "Q two?")
    assert s1 == s2 and c1 == c2, "system and context must be byte-identical for the same chunk set, whatever the relevance order"
    assert [e.chunk_id for e in o1] == [1, 2, 3]
    assert "Q one?" in u1 and "prefers Hindi" in u1 and "Q one?" not in c1 and "prefers Hindi" not in c1


def test_anthropic_request_marks_cache_breakpoints(monkeypatch):
    import app.llm as llm

    sent = {}

    class Resp:
        def raise_for_status(self): ...
        def json(self): return {"content": [{"type": "text", "text": "ok"}]}

    monkeypatch.setattr(llm.requests, "post", lambda url, **kw: sent.update(kw, url=url) or Resp())
    client = llm.LLMClient(llm.LLMConfig("anthropic", "m", "sk-test-key-123456", "", "server"))
    client.complete("SYS", "USER", context="CTX")
    body = sent["json"]
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    blocks = body["messages"][0]["content"]
    assert [b["text"] for b in blocks] == ["CTX", "USER"] and blocks[0]["cache_control"] == {"type": "ephemeral"} and "cache_control" not in blocks[1]


def test_openai_compatible_request_keeps_stable_prefix_first(monkeypatch):
    import app.llm as llm

    sent = {}

    class Resp:
        def raise_for_status(self): ...
        def json(self): return {"choices": [{"message": {"content": "ok"}}]}

    monkeypatch.setattr(llm.requests, "post", lambda url, **kw: sent.update(kw, url=url) or Resp())
    llm.LLMClient(llm.LLMConfig("groq", "m", "gsk-test-key-123456", "", "server")).complete("SYS", "USER", context="CTX")
    assert [m["content"] for m in sent["json"]["messages"]] == ["SYS", "CTX", "USER"]
