"""The evaluation corpus stays fictional, complete and labelled."""

import re

from evaluation import corpus


def test_corpus_is_fictional_complete_and_labelled(tmp_path):
    golds = corpus.build(tmp_path / "corpus")
    assert len(golds) == 60
    assert all(g.email.endswith("@example.test") for g in golds)
    first_people = {g.name for g in golds if not g.dup_group or g.edge is None}
    assert len(first_people) == len([g for g in golds if not g.dup_group or g.edge is None])
    assert sum(g.injection for g in golds) == 6
    assert {g.language for g in golds} == {"ar", "en", "fr", "mixed"}
    assert {g.format for g in golds} == {
        "pdf_text",
        "pdf_scan",
        "docx",
        "image",
        "txt",
        "rtf",
        "odt",
    }
    assert sum(1 for g in golds if g.dup_group) == 7  # 3 originals + 4 duplicates
    copy = next(g for g in golds if g.exact_copy_of)
    original = next(g for g in golds if g.id == copy.exact_copy_of)
    assert (tmp_path / "corpus" / copy.file).read_bytes() == (
        tmp_path / "corpus" / original.file
    ).read_bytes()
    for g in golds:
        assert (tmp_path / "corpus" / g.file).stat().st_size > 0
        for e in g.experiences:
            assert e.line in g.text and re.fullmatch(r"\d{4}-\d{2}", e.start_ym)
