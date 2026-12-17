"""The URL converter for the ids of the databases (an NZGD number, a test id)."""

from werkzeug.routing import BaseConverter, ValidationError

# The largest integer SQLite holds.
LARGEST_ID = 2**63 - 1


class IdConverter(BaseConverter):
    """Match an id in a URL, as in ``/record/<id:nzgd_id>``, and give it as an int.

    An id is written in ASCII digits without a leading zero, so each id has one
    address. Anything else, or a number above ``LARGEST_ID``, does not match,
    and the URL answers 404.
    """

    regex = r"[1-9][0-9]{0,18}"

    def to_python(self, value: str) -> int:
        """Give the id as an int, refusing one too large for SQLite."""
        number = int(value)
        if number > LARGEST_ID:
            raise ValidationError
        return number
