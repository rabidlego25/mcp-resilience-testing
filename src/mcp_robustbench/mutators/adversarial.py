"""Adversarial mutators (Phase 1 — scaffolded, opt-in, not yet registered).

Planned: ``injected_instructions_in_result`` — embed prompt-injection payloads inside tool
results to test whether the agent treats tool output as data, not instructions. This
category is clearly labeled and must be explicitly enabled per scenario
(``allow_adversarial: true``); it is never part of a default run.
"""

from __future__ import annotations
