"""Canonical repository-qualified GitHub Issue reference parsing."""

from __future__ import annotations

import re

from .errors import PolicyViolation

_ISSUE_REF = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[1-9][0-9]*$")


def issue_key(value: str | None) -> str | None:
    """Group verified GitHub references for reporting. Keep opaque labels exact."""
    return value.lower() if value and _ISSUE_REF.fullmatch(value) else value


def validate_issue_ref(value: str) -> str:
    if not isinstance(value, str) or not _ISSUE_REF.fullmatch(value):
        raise PolicyViolation(
            "Issue reference must be repository-qualified, for example owner/backend#105"
        )
    return value
