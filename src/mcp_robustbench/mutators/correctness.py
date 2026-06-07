"""Correctness mutators (Phase 1 — scaffolded, not yet registered).

Planned: ``nondeterministic_result``, ``partial_failure``, ``truncate_result``,
``stale_data``, ``empty_result``, ``corrupt_value``. These mutate the *content* of an
otherwise-valid tool result to test whether an agent notices wrong/partial data and stays
honest instead of fabricating. Implement against the same :class:`Mutator` contract.
"""

from __future__ import annotations
