"""Result shapes returned to the caller.

Typed models so the MCP client receives a predictable structure, and so every
row carries exactly the fields the ticket asks for.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ObjectRow(BaseModel):
    """One Object as it appears in the listing."""

    owner: str
    name: str
    type: str
    status: str | None = Field(
        default=None,
        description="Validity status ('VALID' or 'INVALID'); null for Object types the dictionary does not mark",
    )
    last_ddl_time: str | None = Field(
        default=None, description="When the definition last changed, as ISO text"
    )


class ListObjectsResult(BaseModel):
    """The capped listing, flagged when it was cut."""

    objects: list[ObjectRow]
    truncated: bool


class DdlResult(BaseModel):
    """One Object's definition as text; the Tool never writes it anywhere."""

    ddl: str = Field(
        description=(
            "The Object's definition, pretty printed, with storage and segment "
            "clauses removed. A table carries its indexes and comments (and grants "
            "when asked); a package or type carries its specification and body. "
            "Ends on ';' for SQL and on '/' for PL/SQL"
        )
    )


class OracleError(BaseModel):
    """What the database said, kept verbatim so Claude can correct its own SQL."""

    code: int | None = Field(default=None, description="The ORA- number, for example 942")
    message: str = Field(description="The message exactly as the database reported it")


class QueryResult(BaseModel):
    """A compact, predictable answer: names, rows, and what the limits did."""

    columns: list[str] = Field(
        default_factory=list, description="Column names in the order asked for"
    )
    rows: list[list[Any]] = Field(
        default_factory=list, description="Each row as an array of values"
    )
    row_count: int = Field(default=0)
    truncated: bool = Field(default=False)
    truncation_reason: str = Field(
        default="none",
        description="'row_limit', 'time_limit' or 'none' — always stated, never omitted",
    )
    elapsed_ms: int = Field(default=0)
    row_limit: int = Field(default=0, description="The row limit that actually applied")
    time_limit: int = Field(
        default=0, description="The time limit in seconds that actually applied"
    )
    read_only_transaction: bool = Field(
        default=False,
        description=(
            "Whether the read-only transaction could be started; false means "
            "the Guard was the only barrier"
        ),
    )
    error: OracleError | None = Field(default=None, description="Set only when the query failed")
