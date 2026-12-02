"""Cutting story sections into chunks for embedding. All text here is invented."""

from mcu_guide.wiki.chunks import ChunkDraft, chunk_article, content_hash, embedding_input
from mcu_guide.wiki.sections import Section

ARTICLE_TITLE = "Copper Falcon (2008 film)"


def paragraph(label: str, length: int) -> str:
    """An invented paragraph of about `length` characters made of short, numbered
    sentences. Numbered, so no two chunks come out identical (identical ones are dropped)."""
    sentences = " ".join(f"{label} flies over copper hill {n:03d}." for n in range(length))
    return sentences[:length].strip()


def test_chunks_respect_max_chars_and_never_cross_sections() -> None:
    plot = Section("Plot", "\n".join(paragraph(f"Pilot {i}", 300) for i in range(5)))
    premise = Section("Premise", "A short premise.")
    chunks = chunk_article(ARTICLE_TITLE, [plot, premise], max_chars=700)

    assert all(len(chunk.text) <= 700 for chunk in chunks)
    assert [chunk.position for chunk in chunks] == list(range(len(chunks)))
    plot_chunks = [chunk for chunk in chunks if chunk.section == "Plot"]
    # Five 300-character paragraphs fit two per chunk: 2 + 2 + 1.
    assert len(plot_chunks) == 3
    assert chunks[-1].section == "Premise" and chunks[-1].text == "A short premise."


def test_paragraphs_are_packed_whole_and_joined_by_newlines() -> None:
    section = Section("Plot", "First paragraph.\n\n\nSecond paragraph.\n  \nThird.")
    [chunk] = chunk_article(ARTICLE_TITLE, [section])
    assert chunk.text == "First paragraph.\nSecond paragraph.\nThird."


def test_long_paragraph_splits_at_sentence_ends() -> None:
    long_paragraph = paragraph("Pilot", 1000)
    chunks = chunk_article(ARTICLE_TITLE, [Section("Plot", long_paragraph)], max_chars=300)
    assert len(chunks) >= 4
    assert all(len(chunk.text) <= 300 for chunk in chunks)
    # Every chunk ends at a sentence end, except perhaps the last.
    assert all(chunk.text.endswith(".") for chunk in chunks[:-1])
    assert " ".join(chunk.text for chunk in chunks) == long_paragraph


def test_overlong_sentence_splits_at_spaces() -> None:
    sentence = " ".join(f"w{n:03d}" for n in range(600))  # 2999 characters, no sentence end
    chunks = chunk_article(ARTICLE_TITLE, [Section("Plot", sentence)], max_chars=1200)
    assert [len(chunk.text) for chunk in chunks] == [1199, 1199, 599]
    assert all(not chunk.text.startswith(" ") for chunk in chunks)


def test_content_hash_covers_article_title_section_and_text() -> None:
    base = content_hash(ARTICLE_TITLE, "Plot", "A plot.")
    assert base == content_hash(ARTICLE_TITLE, "Plot", "A plot.")
    assert base != content_hash(ARTICLE_TITLE, "Premise", "A plot.")
    assert base != content_hash("Copper Falcon (2010 film)", "Plot", "A plot.")
    assert base != content_hash(ARTICLE_TITLE, "Plot", "Another plot.")


def test_chunk_drafts_carry_their_hash() -> None:
    [chunk] = chunk_article(ARTICLE_TITLE, [Section("Plot", "A plot.")])
    assert chunk == ChunkDraft(
        position=0,
        section="Plot",
        text="A plot.",
        content_hash=content_hash(ARTICLE_TITLE, "Plot", "A plot."),
    )


def test_embedding_input_names_article_and_section() -> None:
    assert (
        embedding_input(ARTICLE_TITLE, "Plot", "A plot.")
        == "Copper Falcon (2008 film) — Plot\n\nA plot."
    )


def test_duplicate_chunks_in_one_article_are_dropped() -> None:
    sections = [Section("Plot", "Same words."), Section("Plot", "Same words.")]
    chunks = chunk_article(ARTICLE_TITLE, sections)
    assert [(chunk.position, chunk.text) for chunk in chunks] == [(0, "Same words.")]


def test_empty_sections_make_no_chunks() -> None:
    sections = [Section("Episodes", ""), Section("Plot", "  \n "), Section("Premise", "P.")]
    assert [chunk.section for chunk in chunk_article(ARTICLE_TITLE, sections)] == ["Premise"]
