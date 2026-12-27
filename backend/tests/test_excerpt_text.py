"""excerpt_text: a stored passage as a reader should see it.

The index keeps markdown, because headings and emphasis help the model and the
search. In the reader's pane the same marks are noise: 73% of passages open on
a raw heading and 40% carry stray underscores (measured 2026-12-27). The word
cap is the route's rule (§6c) and is tested there too.
"""

import pytest

from askrag.api.excerpt_text import excerpt, shown_section


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("## **1 Introduction** \n\nWe study decoding.", "We study decoding."),
        ("# 3 Proofs \n\nProof of Theorem 1.1.", "Proof of Theorem 1.1."),
        ("## A\n\na _d_ = _{d_ **bold** b", "a d = {d bold b"),
        ("## A\n\nthe snake_case_name stays", "the snake_case_name stays"),
        ("## A\n\n2.0 × 10<sup>−4</sup> and 3<br>4", "2.0 × 10−4 and 3 4"),
        ("## A\n\nmodels emit <think> first", "models emit <think> first"),
        ("## A\n\nIt said ![](Screenshot_1) then left", "It said then left"),
        ("## A\n\n### B\n\ntext", "B text"),
        ("## A\n\n|Model|Score|\n|---|---|\n|X|0.9|", "Model · Score X · 0.9"),
        ("## A\n\n```\nrules:\n```\nmore", "rules: more"),
    ],
)
def test_markup_goes_and_words_stay(stored, shown):
    assert excerpt(stored, section="A", max_words=50) == shown


def test_a_heading_with_nothing_under_it_is_not_a_passage():
    # The pane already names the section under each passage.
    assert excerpt("## **2 Related Work** \n\n", section="A", max_words=50) == ""


def test_a_cut_is_marked_where_it_was_made():
    # Cut short, and cut out of the middle of a section: the index splits long
    # ones, and only a section's first piece starts with its heading.
    assert excerpt("## A\n\none two three four", section="A", max_words=3) == "one two three…"
    assert excerpt("and so on it goes", section="A", max_words=3) == "…and so on…"


def test_the_marks_do_not_add_words():
    shown = excerpt(" ".join(f"w{i}" for i in range(80)), section="A", max_words=50)
    assert len(shown.split()) == 50


def test_nothing_but_markup_is_nothing():
    assert excerpt("![](figure.png)", section="A", max_words=50) == ""


def test_the_abstract_is_shown_without_the_title_and_as_a_beginning():
    stored = "Attention is enough\n\nWe show it."
    assert excerpt(stored, section="__paper__", max_words=50) == "We show it."
    assert excerpt("A title alone", section="__paper__", max_words=50) == "A title alone"


def test_our_own_section_names_are_put_in_words():
    assert shown_section("__paper__") == "Abstract"
    assert shown_section("__preamble__") == "Opening"
    assert shown_section("4.1 Problem Formulation") == "4.1 Problem Formulation"
