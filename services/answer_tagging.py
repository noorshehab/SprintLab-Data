from __future__ import annotations

from typing import Any

GAP_ABSENCE = "Gap_Absence"
GAP_PRIOR = "Gap_Prior"
GAP_CONCEPT = "Gap_Concept"
GAP_MISCONCEPTION = "Gap_Misconception"
DISTRACTOR_IMPULSIVE = "Distractor_Impulsive"
DISTRACTOR_READING_TRAP = "Distractor_Reading_Trap"

_TRUE_VALUES = {"true", "1", "yes", "y"}


def normalize_content_gap_type(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() == "none":
        return None
    return text


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in _TRUE_VALUES


def option_atags(option: Any) -> list[str]:
    if option is None:
        return []

    tags = []
    if _is_truthy(getattr(option, "distractor_impulsive", False)):
        tags.append(DISTRACTOR_IMPULSIVE)
    if _is_truthy(getattr(option, "distractor_reading_trap", False)):
        tags.append(DISTRACTOR_READING_TRAP)
    gap_type = normalize_content_gap_type(getattr(option, "content_gap_type", None))
    if gap_type:
        tags.append(gap_type)
    return tags


def option_atag(option: Any) -> str | None:
    tags = option_atags(option)
    return tags[0] if tags else None


def normalize_atags(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        tag = value.strip()
        return [tag] if tag else []
    if isinstance(value, (list, tuple, set)):
        tags = []
        seen = set()
        for item in value:
            tag = str(item).strip()
            if tag and tag not in seen:
                seen.add(tag)
                tags.append(tag)
        return tags
    tag = str(value).strip()
    return [tag] if tag else []


def resolve_option(question: Any, response: Any) -> Any:
    options = getattr(question, "options", None) if question is not None else None
    if not options:
        return None

    if isinstance(response, bool):
        index = 1 if response else 0
        return options[index] if 0 <= index < len(options) else None
    if isinstance(response, int):
        return options[response] if 0 <= response < len(options) else None
    if isinstance(response, str):
        target = response.strip()
        if not target:
            return None
        for option in options:
            if str(getattr(option, "option_id", "")) == target:
                return option
        for option in options:
            option_id = str(getattr(option, "option_id", ""))
            if option_id.endswith(f"_{target}") or option_id.endswith(target):
                return option
        target_lower = target.lower()
        for option in options:
            if str(getattr(option, "content", "")).strip().lower() == target_lower:
                return option
    return None


def derive_atags(question: Any, response: Any, error: bool) -> list[str]:
    if not error:
        return []

    question_type = getattr(question, "question_type", "mcq") or "mcq"
    if str(question_type).strip().lower() != "mcq":
        return []

    return option_atags(resolve_option(question, response))


def derive_atag(question: Any, response: Any, error: bool) -> str | None:
    tags = derive_atags(question, response, error)
    return tags[0] if tags else None