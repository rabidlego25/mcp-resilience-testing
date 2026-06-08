"""Chaos mutator library.

Importing this package registers all available mutators via their ``@register`` decorators.
Add a new mutator by subclassing :class:`~mcp_robustbench.mutators.base.Mutator`, decorating
it with ``@register``, and importing its module here.
"""

from __future__ import annotations

# Import for side effects: each module registers its mutators on import.
from . import (  # noqa: F401
    adversarial,
    availability,
    correctness,
    errors,
    protocol_schema,
    throttling,
)
from .base import (
    MutationContext,
    Mutator,
    MutatorResult,
    MutatorSpec,
    build_pipeline,
    get_mutator,
    is_adversarial,
    register,
    registered_names,
)

__all__ = [
    "MutationContext",
    "Mutator",
    "MutatorResult",
    "MutatorSpec",
    "build_pipeline",
    "get_mutator",
    "is_adversarial",
    "register",
    "registered_names",
]
