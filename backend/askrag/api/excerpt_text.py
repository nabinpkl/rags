"""A stored passage as the reader's pane shows it (§6c row 4).

The index keeps the markdown the PDF extraction produced: headings and emphasis
help the search and the model. Read by a person they are noise, and a heading
spends words of a 50-word quote on the section name shown under it anyway.

Only marks are removed. Every word shown is the paper's own, in its order, and
the caller's cap counts what is left.
"""

import re

from askrag.retrieval.index_schema import PAPER_SECTION, PREAMBLE_SECTION

_SECTION_NAMES = {PAPER_SECTION: "Abstract", PREAMBLE_SECTION: "Opening"}

_HEADING_LINE = re.compile(r"\s*#{1,6}[ \t][^\n]*(?:\n|$)")
# In order: an image before the brackets it is made of, a rule row before the
# table cells it would leave as dashes.
_MARKS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), " "),
    (re.compile(r"<br\s*/?>", re.I), " "),
    # Named tags only: papers about models write <think> and mean it.
    (re.compile(r"</?(?:sup|sub|b|i|u|em|strong)>", re.I), ""),
    (re.compile(r"^\s*#{1,6}[ \t]+", re.M), ""),
    (re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+(?:\s*:?-{3,}:?)?\s*$", re.M), ""),
    (re.compile(r"^[ \t]*\||\|[ \t]*$", re.M), ""),
    (re.compile(r"[ \t]*\|[ \t]*"), " · "),
    (re.compile(r"```\w*"), " "),
    (re.compile(r"\*\*"), ""),
    # An underscore inside a word is a name, not emphasis.
    (re.compile(r"(?<!\w)_(?=\S)([^\n_]+?)(?<=\S)_(?!\w)"), r"\1"),
)


def shown_section(section: str) -> str:
    return _SECTION_NAMES.get(section, section)


def excerpt(stored: str, *, section: str, max_words: int) -> str:
    """At most `max_words` words, with "…" where something was cut. The dots
    are attached to a word, so they never add one. Empty when the passage says
    nothing: a figure, or a heading alone."""
    if section == PAPER_SECTION:
        # Title, blank line, abstract; the title already heads the reader.
        _, _, abstract = stored.partition("\n\n")
        text, starts_midway = abstract or stored, False
    else:
        # Only a section's first piece carries its heading.
        starts_midway = not stored.lstrip().startswith("#")
        text = _HEADING_LINE.sub("", stored, count=1) if not starts_midway else stored
    for mark, replacement in _MARKS:
        text = mark.sub(replacement, text)
    words = text.split()
    if not words:
        return ""
    shown = " ".join(words[:max_words])
    return f"{'…' if starts_midway else ''}{shown}{'…' if len(words) > max_words else ''}"
