from aitutor.chunking import chunk_page, chunk_pages
from aitutor.ingest import sanitize_text


def test_short_page_is_one_chunk_with_page_number():
    chunks = chunk_page("Hello world.", 7)
    assert len(chunks) == 1 and chunks[0].page_number == 7 and chunks[0].text == "Hello world."


def test_long_text_splits_under_limit_with_overlap():
    text = " ".join(f"Sentence number {i} talks about testing." for i in range(200))
    chunks = chunk_page(text, 1, max_chars=500, overlap=100)
    assert len(chunks) > 5
    assert all(len(c.text) <= 500 for c in chunks)
    # consecutive chunks share some text (overlap)
    assert any(chunks[i].text[-40:].split()[-1] in chunks[i + 1].text for i in range(len(chunks) - 1))


def test_code_fence_not_split():
    code = "```python\n" + "\n".join(f"x{i} = {i}" for i in range(20)) + "\n```"
    text = "Intro paragraph. " * 20 + "\n\n" + code + "\n\n" + "Outro. " * 20
    chunks = chunk_page(text, 3, max_chars=400, overlap=50)
    holding = [c for c in chunks if "x0 = 0" in c.text]
    assert len(holding) == 1 and "x19 = 19" in holding[0].text
    for c in chunks:
        assert c.text.count("```") % 2 == 0


def test_oversized_code_block_split_into_valid_fences():
    code = "```java\n" + "\n".join(f"int v{i} = {i};" for i in range(200)) + "\n```"
    chunks = chunk_page(code, 1, max_chars=300, overlap=0)
    assert len(chunks) > 3
    for c in chunks:
        assert c.text.startswith("```java") and c.text.rstrip().endswith("```")
        assert len(c.text) <= 300


def test_chunk_pages_keeps_pages_and_unique_seq():
    chunks = chunk_pages([(1, "Page one."), (2, "Page two."), (5, "Page five.")])
    assert [c.page_number for c in chunks] == [1, 2, 5]
    assert len({c.seq for c in chunks}) == 3


def test_empty_page_yields_nothing():
    assert chunk_page("   \n\n ", 1) == []


def test_sanitize_strips_control_and_bidi():
    dirty = "Hello\x00 wor‮ld\x07\r\nnext\n\n\n\nline"
    assert sanitize_text(dirty) == "Hello world\nnext\n\nline"
