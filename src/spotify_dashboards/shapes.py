"""Narrow external containers while keeping their contents untrusted."""

from typing import TypeGuard


def is_mapping(value: object) -> TypeGuard[dict[object, object]]:
    """Check for a dictionary without assuming key or value types."""
    return isinstance(value, dict)


def is_list(value: object) -> TypeGuard[list[object]]:
    """Check for a list without assuming item types."""
    return isinstance(value, list)
