"""Identity normalization and canonical ID helpers.

See docs/contracts/identity-map-conventions.md.
"""

from __future__ import annotations

import re
import unicodedata

CANONICAL_ID_RE = re.compile(r"^[a-z0-9_]+:[a-z0-9][a-z0-9_.:-]*$")

_LEGAL_SUFFIXES = frozenset(
    {
        "llc",
        "lp",
        "llp",
        "lllp",
        "inc",
        "incorporated",
        "ltd",
        "limited",
        "corp",
        "corporation",
        "co",
        "company",
        "plc",
        "sa",
        "ag",
        "nv",
        "gmbh",
    }
)

_NON_ALNUM_RUN = re.compile(r"[^a-z0-9]+")
_DOT_BETWEEN_LETTERS = re.compile(r"(?<=[a-z0-9])\.(?=[a-z0-9])")


def normalize_name(text: str) -> str:
    """Normalize a display name to a lowercase underscore-separated key."""
    text = unicodedata.normalize("NFKC", text)
    text = text.casefold()
    text = text.replace("&", " and ")
    text = _DOT_BETWEEN_LETTERS.sub("", text)
    text = _NON_ALNUM_RUN.sub(" ", text)
    tokens = [token for token in text.split() if token]
    if tokens and tokens[0] == "the":
        tokens = tokens[1:]
    while len(tokens) > 1 and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()
    if not tokens:
        raise ValueError("name normalizes to empty string")
    return "_".join(tokens)


def canonical_id(entity_type: str, key: str) -> str:
    """Build a canonical ID from entity type and normalized key segment."""
    return f"{entity_type}:{key}"


def unresolved_id(entity_type: str, name: str) -> str:
    """Build an unresolved canonical ID from a display name."""
    return f"{entity_type}:unresolved_{normalize_name(name)}"


def is_canonical_id(value: str) -> bool:
    """Return whether ``value`` matches the fleet canonical ID pattern."""
    return CANONICAL_ID_RE.fullmatch(value) is not None
