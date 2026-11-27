"""The Guard: whether a submitted query may run at all.

It is evaluated before any database contact, so a refusal costs nothing and can
carry no risk. A refusal states the reason in terms Claude can act on, because a
refusal it cannot understand just invites the same query again.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from .audit import AuditLog, ToolRefused, explained_tool

#: What a submitted query must begin with, after its comments are removed.
STATEMENT_STARTS = ("SELECT", "WITH")

#: The submission is read one character at a time, and these are the runs that
#: are not code: a ``--`` comment to end of line, a ``/* */`` comment, a quoted
#: literal or identifier. Written once and used for both the copy and the blank
#: form, because two hand-rolled quote walks drift apart.
_LINE_COMMENT = "--"
_BLOCK_COMMENT = ("/*", "*/")

#: Oracle's alternative quoting, ``q'[it''s]'``, closes on the paired character.
_ALTERNATIVE_QUOTE_PAIRS = {"[": "]", "{": "}", "(": ")", "<": ">"}

#: ``FOR UPDATE`` may be written across a line break, so it is matched as words.
_FOR_UPDATE = re.compile(r"\bfor\s+update\b", re.IGNORECASE)

#: Keywords that write, change structure or shuttle control somewhere else. A
#: ``WITH`` clause may hold a DML statement, so none of these is provably read-only
#: even when the submission begins with SELECT or WITH.
BLOCKED_KEYWORDS = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "DROP",
    "ALTER",
    "CREATE",
    "TRUNCATE",
    "GRANT",
    "COMMIT",
    "CALL",
    "BEGIN",
    "DECLARE",
    "EXECUTE",
)

#: Whole words only: ``created``, ``updated_by`` and ``delete_flag`` are names, not
#: statements, so they must not be refused for sharing a prefix with a keyword.
_BLOCKED_KEYWORD = re.compile(
    r"\b(?:" + "|".join(BLOCKED_KEYWORDS) + r")\b", re.IGNORECASE
)

#: A built-in package reference is a package used as a qualifier, so the name is
#: only a reference when a member access follows it. Requiring the dot keeps a
#: column or table merely *named* ``UTL_SOMETHING`` readable while still catching
#: ``DBMS_XMLGEN.GETXML`` and the quoted spelling ``"DBMS_XMLGEN".GETXML``.
_BUILTIN_PACKAGE = re.compile(
    r'(?<![\w$#])"?((?:DBMS|UTL)_[A-Za-z0-9_$#]*)"?\s*\.', re.IGNORECASE
)


def guard_tool(
    audit: AuditLog, name: str, function: Callable[..., Any]
) -> Callable[..., Any]:
    """Wrap a Tool so a Guard refusal reaches the caller with its reason.

    The Audit Log and the reason translation are one wrapper in ``explained_tool``,
    in the order that makes the log complete: the Tool raises, the audited wrapper
    records the refusal, and only then is the reason turned into the error the
    caller sees. Composing them anywhere else invites the log to lose the refusal.
    """
    return explained_tool(audit, name, function, ToolRefused)


def guard_refusal(query: str) -> ToolRefused | None:
    """The refusal this query has earned, or None when it may run.

    Returning the refusal rather than raising keeps the rules readable as one
    list of checks, and lets the caller decide how to hand the reason on.
    """
    without_comments = strip_comments(query)
    words = without_comments.split()
    if not words:
        if query.strip():
            return ToolRefused(
                "the submission holds only comments, so there is nothing to run; "
                "submit one SELECT or WITH statement"
            )
        return ToolRefused("the submission is empty; submit one SELECT or WITH statement")

    first = words[0].upper()
    if first not in STATEMENT_STARTS:
        allowed = " or ".join(STATEMENT_STARTS)
        return ToolRefused(
            f"only a single {allowed} statement may be submitted, and this begins "
            f"with {first}; rewrite it as a read"
        )

    if _has_inner_separator(without_comments):
        return ToolRefused(
            "only one statement may be submitted; a ';' in the middle would let a second "
            "statement ride along, so split it into separate calls"
        )

    if _locks_rows(without_comments):
        return ToolRefused(
            "SELECT ... FOR UPDATE is refused: it would lock rows in the Dev Database. "
            "Submit the same SELECT without the FOR UPDATE clause"
        )

    code = code_only(query)
    keyword = _blocked_keyword_in(code)
    if keyword is not None:
        return ToolRefused(
            f"{keyword} is refused: it writes or changes structure, and only reads may be "
            f"submitted. Remove the {keyword} statement and submit a SELECT or WITH read"
        )

    package = _builtin_package_in(query)
    if package is not None:
        return ToolRefused(
            f"{package} is refused: the database's built-in DBMS_ and UTL_ packages can act "
            "on the Dev Database or reach the network, so they may not be called from a "
            "submitted query. Read the data with a plain SELECT instead"
        )
    return None


def strip_comments(query: str) -> str:
    """The query with its comments replaced by a space, literals kept.

    Comments are removed rather than skipped, so a comment cannot hide the start
    of the statement: what the caller sees as a comment and what the database
    sees as code are then the same text.
    """
    return _scan(query, keep_quoted=True)


def code_only(query: str) -> str:
    """The query with literals and identifiers blanked, so their contents are text.

    A blocked word or a ``;`` inside a quoted run is data, not SQL, and must not
    be read as one — which is exactly what would otherwise cause a false refusal.
    """
    return _scan(query, keep_quoted=False)


def code_and_names(query: str) -> str:
    """The query with text literals blanked but double-quoted names kept.

    A quoted identifier is still a name the database will resolve — Oracle reads
    ``"DBMS_XMLGEN".GETXML`` as the built-in — so the built-in rule has to see
    through the quotes even while it ignores text literals.
    """
    return _scan(query, keep_quoted=False, keep_identifiers=True)


def _has_inner_separator(query: str) -> bool:
    """Whether a ``;`` separates two statements rather than ending the one.

    A single trailing ``;`` is how SQL is normally written and is not a second
    statement. Anything before it is the smuggling case.
    """
    body = query.rstrip()
    if body.endswith(";"):
        body = body[:-1]
    return ";" in code_only(body)


def _locks_rows(query: str) -> bool:
    """Whether the statement asks for a row lock."""
    return _FOR_UPDATE.search(code_only(query)) is not None


def _blocked_keyword_in(code: str) -> str | None:
    """The first write or structure-changing keyword in the code, or None.

    Matched against ``code_only`` so the same word inside a text literal or a
    comment stays what it is there — text — and causes no false refusal.
    """
    match = _BLOCKED_KEYWORD.search(code)
    return None if match is None else match.group(0).upper()


def _builtin_package_in(query: str) -> str | None:
    """The first built-in DBMS_ or UTL_ package reference, or None.

    Read from the form where text literals are blanked but quoted identifiers are
    kept, because a quoted name still resolves to the built-in at the database.
    """
    match = _BUILTIN_PACKAGE.search(code_and_names(query))
    return None if match is None else match.group(1).upper()


def _scan(query: str, *, keep_quoted: bool, keep_identifiers: bool = False) -> str:
    """Walk the query, commenting and quoting aware, keeping or blanking runs."""
    out: list[str] = []
    index = 0
    length = len(query)
    while index < length:
        end = _end_of_comment(query, index)
        if end is not None:
            out.append(" ")
            index = end
            continue
        end = _end_of_quoted(query, index)
        if end is not None:
            keep = keep_quoted or (keep_identifiers and query[index] == '"')
            out.append(query[index:end] if keep else " ")
            index = end
            continue
        out.append(query[index])
        index += 1
    return "".join(out)


def _end_of_comment(query: str, start: int) -> int | None:
    """Where a comment starting here ends, or None when none starts here."""
    if query.startswith(_LINE_COMMENT, start):
        endings = [at for at in (query.find("\n", start), query.find("\r", start)) if at != -1]
        return min(endings) if endings else len(query)
    open_marker, close_marker = _BLOCK_COMMENT
    if query.startswith(open_marker, start):
        end = query.find(close_marker, start + len(open_marker))
        return len(query) if end == -1 else end + len(close_marker)
    return None


def _end_of_quoted(query: str, start: int) -> int | None:
    """Where a quoted run starting here ends, or None when none starts here."""
    if _starts_alternative_quote(query, start):
        return _end_of_alternative_quote(query, start)
    char = query[start]
    if char == "'":
        return _end_of_run(query, start, "'")
    if char == '"':
        return _end_of_run(query, start, '"')
    return None


def _starts_alternative_quote(query: str, start: int) -> bool:
    """Whether ``q'``, ``Q'``, ``nq'`` or ``NQ'`` opens an alternative quote here.

    The ``N`` prefix marks a national character set literal and does not change
    how the quoting works, so ``NQ'[it''s]'`` is one run exactly as ``Q'[it''s]'``
    is. Reading it as an identifier plus a plain literal would close the run at
    the apostrophe inside the text and let a later ``;`` look like SQL.
    """
    opening = start
    if query[opening] in "nN" and opening + 1 < len(query) and query[opening + 1] in "qQ":
        opening += 1
    if query[opening] not in "qQ":
        return False
    if opening + 1 >= len(query) or query[opening + 1] != "'":
        return False
    # ``seq'x'`` is an identifier followed by a literal, not an alternative quote.
    previous = query[start - 1] if start else ""
    return not (previous.isalnum() or previous in "_$#")


def _end_of_alternative_quote(query: str, start: int) -> int:
    """Where an alternative quote opened at ``start`` ends.

    The delimiter sits after ``q'``, or after ``Nq'`` when the national prefix is
    present, so it is found rather than assumed to be two characters along.
    """
    quote_at = start if query[start] in "qQ" else start + 1
    delimiter_at = quote_at + 2
    if delimiter_at >= len(query):
        return len(query)
    delimiter = query[delimiter_at]
    closing = _ALTERNATIVE_QUOTE_PAIRS.get(delimiter, delimiter) + "'"
    end = query.find(closing, delimiter_at + 1)
    return len(query) if end == -1 else end + len(closing)


def _end_of_run(query: str, start: int, quote: str) -> int:
    """Where a run opened by ``quote`` at ``start`` ends.

    A doubled quote inside the run is how the character itself is written, so it
    does not end the run.
    """
    index = start + 1
    length = len(query)
    while index < length:
        if query[index] == quote:
            if index + 1 < length and query[index + 1] == quote:
                index += 2
                continue
            return index + 1
        index += 1
    return length
