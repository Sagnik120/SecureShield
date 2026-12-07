"""Recursive chunking: paragraph -> line -> sentence -> clause -> word -> character, inside heading-aware sections."""
from app.rag import chunk_sections, recursive_split, split_sections

PARA = "This clause explains the benefit. It applies once a year. "


def test_short_text_is_one_chunk():
    assert recursive_split("A short clause.", 900, 100) == ["A short clause."]
    assert recursive_split("   ", 900, 100) == []


def test_every_chunk_respects_the_size_limit():
    text = "\n\n".join(PARA * 6 for _ in range(10)) + "\n" + "word " * 500 + "x" * 2000
    chunks = recursive_split(text, 300, 50)
    assert len(chunks) > 5 and all(0 < len(c) <= 300 for c in chunks)


def test_paragraph_boundaries_are_preferred_over_sentence_boundaries():
    a, b = "Alpha sentence one. Alpha sentence two.", "Beta sentence one. Beta sentence two."
    chunks = recursive_split(a + "\n\n" + b, len(a) + 5, 0)
    assert chunks == [a, b]


def test_falls_back_to_sentences_then_words_then_characters():
    sentences = recursive_split("One two three four. Five six seven eight. Nine ten eleven twelve.", 25, 0)
    assert all(len(c) <= 25 for c in sentences) and sentences[0].endswith("four.")
    words = recursive_split("alpha beta gamma delta epsilon zeta", 12, 0)
    assert all(len(c) <= 12 for c in words) and " ".join(words).split() == "alpha beta gamma delta epsilon zeta".split()
    blob = recursive_split("x" * 100, 30, 0)
    assert [len(c) for c in blob] == [30, 30, 30, 10]


def test_overlap_repeats_trailing_context_in_the_next_chunk():
    text = " ".join(f"Sentence number {i} is here." for i in range(40))
    chunks = recursive_split(text, 200, 60)
    for prev, nxt in zip(chunks, chunks[1:]):
        shared = prev.split(". ")[-1]
        assert shared and shared in nxt, "the next chunk must start with context from the previous one"
    assert all(len(c) <= 200 for c in chunks)
    no_overlap = recursive_split(text, 200, 0)
    assert sum(map(len, no_overlap)) < sum(map(len, chunks))


def test_no_content_is_lost():
    words = [f"w{i}" for i in range(600)]
    joined = " ".join(" ".join(recursive_split("\n\n".join(" ".join(words[i:i + 60]) for i in range(0, 600, 60)), 250, 40)).split())
    assert all(w in joined.split() for w in words)


def test_hindi_text_splits_on_the_danda():
    text = " ".join("यह एक वाक्य है।" for _ in range(60))
    chunks = recursive_split(text, 120, 0)
    assert len(chunks) > 3 and all(len(c) <= 120 and c.endswith("।") for c in chunks)


def test_chunks_never_cross_a_heading():
    md = "# Doc\n\n## Alpha\n" + PARA * 20 + "\n## Beta\n" + PARA * 20
    out = chunk_sections(split_sections(md), 300, 40)
    assert {sec.title for sec, _ in out} == {"Alpha", "Beta"}
    for sec, text in out:
        assert len(text) <= 300 and (sec.title == "Alpha") == ("Alpha" in sec.title)
    assert [s.title for s, _ in out] == sorted([s.title for s, _ in out])  # Alpha chunks first, then Beta: order preserved


def test_overlap_is_capped_so_chunks_always_progress():
    chunks = recursive_split("word " * 200, 50, 500)  # absurd overlap must not loop or explode
    assert 1 < len(chunks) < 200


def test_upload_creates_bounded_chunks_with_section_metadata(client, auth, db):
    from sqlalchemy import select

    from app.config import settings
    from app.models import KnowledgeChunk

    body = "# Long Rider\n\n## Benefits\n" + ("The rider pays a fixed amount for each day of admission. " * 80)
    r = client.post("/api/rag/documents/upload", headers=auth("admin@secureshield.example"), files={"file": ("long.md", body.encode())},
                    data={"title": "Long Rider", "document_type": "GUIDE", "version": "1.0", "effective_date": "2026-01-01", "audience": "CUSTOMER", "product_line": "HEALTH"})
    assert r.status_code in (200, 201), r.text
    pk = r.json()["id"]
    rows = list(db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_pk == pk).order_by(KnowledgeChunk.chunk_index)))
    assert len(rows) >= 4 and all(len(c.content) <= settings.rag_chunk_chars for c in rows)
    assert {c.section for c in rows} == {"Benefits"} and rows[0].meta["heading_path"][-1] == "Benefits"
