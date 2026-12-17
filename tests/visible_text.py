"""The text a visitor sees on a page, and a check for words of a missing value."""

import html
import re

# The figures keep their data in script elements and their words in svg text
# that JavaScript draws later; neither is the page's own text.
_HIDDEN = re.compile(r"<(script|style)\b.*?</\1>", re.DOTALL | re.IGNORECASE)
_TAG = re.compile(r"<[^>]*>")
_MISSING_WORDS = re.compile(r"\bnan\b|\bNone\b|\bNaT\b|<NA>", re.IGNORECASE)
_CASE_SENSITIVE = {"None", "NaT"}


def visible_text(page: str) -> str:
    """Take the script and style elements and the tags out of a page."""
    return html.unescape(_TAG.sub(" ", _HIDDEN.sub(" ", page)))


def printed_missing_words(page: str) -> list[str]:
    """Give the words nan, None, NaT and <NA> that a visitor would see.

    ``nan`` matches in any letter case; ``None`` and ``NaT`` only as written,
    so that the ordinary word "none" is allowed.
    """
    found = [m.group(0) for m in _MISSING_WORDS.finditer(visible_text(page))]
    return [
        word
        for word in found
        if word.lower() == "nan" or word == "<NA>" or word in _CASE_SENSITIVE
    ]
