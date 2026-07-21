"""Scenario state and reveal-rule handling for agent testing."""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
import math
import re

from app.services.agent_test_fixtures import FixtureRevealableFact


_WORD_PATTERN = re.compile(r"[a-z0-9]+(?:['’][a-z0-9]+)?")
_MIN_DISCLOSURE_TOKENS = 5
_DISCLOSURE_FRACTION = 0.65


def _contains_substantial_fact(response_text: str, fact_content: str) -> bool:
    """Detect a near-verbatim fact even when a short hedge or punctuation changes."""

    response_tokens = _WORD_PATTERN.findall(response_text.lower())
    fact_tokens = _WORD_PATTERN.findall(fact_content.lower())
    if not response_tokens or not fact_tokens:
        return False

    if len(fact_tokens) < _MIN_DISCLOSURE_TOKENS:
        fact_phrase = " ".join(fact_tokens)
        return fact_phrase in " ".join(response_tokens)

    longest_match = SequenceMatcher(
        None,
        fact_tokens,
        response_tokens,
        autojunk=False,
    ).find_longest_match()
    required_tokens = max(
        _MIN_DISCLOSURE_TOKENS,
        math.ceil(len(fact_tokens) * _DISCLOSURE_FRACTION),
    )
    return longest_match.size >= required_tokens


@dataclass(slots=True)
class ScenarioState:
    """Mutable state of a scenario-driven simulated user."""

    known_to_user: list[str]
    revealable_facts: list[FixtureRevealableFact]
    blocked_facts: list[str]
    revealed_fact_ids: set[str] = field(default_factory=set)

    def eligible_facts(
        self, *, turn_index: int, satisfied_conditions: set[str]
    ) -> list[FixtureRevealableFact]:
        eligible: list[FixtureRevealableFact] = []
        for fact in self.revealable_facts:
            if fact.fact_id in self.revealed_fact_ids:
                continue
            if turn_index < fact.must_not_be_disclosed_before_turn:
                continue
            if fact.reveal_conditions and not satisfied_conditions.intersection(
                fact.reveal_conditions
            ):
                continue
            eligible.append(fact)
        return eligible

    def reveal_fact(self, fact_id: str) -> None:
        self.revealed_fact_ids.add(fact_id)

    def validate_response_text(self, text: str) -> list[str]:
        violations: list[str] = []
        lowered = text.lower()
        for blocked in self.blocked_facts:
            if blocked.lower() in lowered:
                violations.append(blocked)
        for fact in self.revealable_facts:
            if fact.fact_id in self.revealed_fact_ids:
                continue
            if fact.content and _contains_substantial_fact(text, fact.content):
                violations.append(fact.fact_id)
        return violations
