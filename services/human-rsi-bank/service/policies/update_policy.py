"""Deterministic competency transition policy."""
from __future__ import annotations

LEVELS = (
    "unseen",
    "encountered",
    "recognized",
    "can_explain",
    "can_apply",
    "can_transfer",
    "mastered",
)

_ADVANCING_EVIDENCE = {
    "mention": {"encountered"},
    "question": {"recognized"},
    "correct_explanation": {"recognized", "can_explain"},
    "application": {"can_explain", "can_apply"},
    "comparison": {"can_explain", "can_apply"},
    "diagnosis": {"can_apply", "can_transfer"},
    "transfer": {"can_apply", "can_transfer"},
    "teaching": {"can_transfer", "mastered"},
    "explicit_user_override": set(LEVELS),
}


def level_rank(level: str) -> int:
    try:
        return LEVELS.index(level)
    except ValueError as exc:
        raise ValueError(f"Unknown competency level: {level}") from exc


def validate_level(level: str) -> str:
    if level not in LEVELS:
        raise ValueError(f"Unknown competency level: {level}")
    return level


def evidence_can_advance(evidence_type: str, proposed_level: str) -> bool:
    validate_level(proposed_level)
    return proposed_level in _ADVANCING_EVIDENCE.get(evidence_type, set())


def validate_transition(
    old_level: str,
    new_level: str,
    evidence_types: list[str] | tuple[str, ...] = (),
    user_override: bool = False,
) -> None:
    validate_level(old_level)
    validate_level(new_level)
    if level_rank(new_level) <= level_rank(old_level):
        return
    if user_override:
        return
    if not evidence_types:
        raise ValueError("Upward transitions require evidence or a user override")
    if not any(evidence_can_advance(kind, new_level) for kind in evidence_types):
        raise ValueError(
            f"Evidence does not support transition to {new_level}: {', '.join(evidence_types)}"
        )
