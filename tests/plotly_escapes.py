"""Read the text inside a Plotly figure of a page as the browser reads it.

Plotly writes some characters of the figure's data as JSON escapes (for
example "/" as "\\u002f"), so that the data cannot end the page's script. The
browser reads them as the characters themselves; a test that looks for text in
a figure undoes them first.
"""

ESCAPES = {
    "\\u002f": "/",
    "\\u003c": "<",
    "\\u003e": ">",
    "\\u0026": "&",
}


def undo_plotly_escapes(text: str) -> str:
    """Return ``text`` with Plotly's JSON escapes turned back into characters."""
    for escape, character in ESCAPES.items():
        text = text.replace(escape, character)
    return text
