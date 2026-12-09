import hashlib
import json
from dataclasses import dataclass
from typing import Any


def _normalize_value(value: Any) -> Any:
    """Recursively normalize values for deterministic JSON serialization."""
    if isinstance(value, str):
        # Collapse extra whitespace and trim so minor formatting differences don't bust cache
        return " ".join(value.strip().split())
    if isinstance(value, dict):
        return {str(k): _normalize_value(v) for k, v in sorted(value.items(), key=lambda item: str(item[0]))}
    if isinstance(value, (list, tuple)):
        return [_normalize_value(item) for item in value]
    return value


@dataclass(frozen=True)
class CacheKeySpec:
    """Everything that affects the generated post-feedback output."""
    pipeline_type: str          # e.g. "language_stem", "language_distractor", "working_memory", "misconception", "prerequisite"
    template_version: str       # e.g. "v1.2"
    model: str                  # e.g. "google/gemini-2.5-flash" (or actual model returned)
    max_chars: int = 130
    payload: dict[str, Any] = None  # type: ignore[assignment]


class PostFeedbackHashingService:
    """Generates deterministic SHA-256 cache keys for pre-emptive LLM post-feedback."""

    def __init__(self, namespace: str = "sprintlab_post_feedback") -> None:
        self.namespace = namespace

    def build_canonical_payload(self, spec: CacheKeySpec) -> dict[str, Any]:
        return {
            "namespace": self.namespace,
            "pipeline_type": _normalize_value(spec.pipeline_type),
            "template_version": _normalize_value(spec.template_version),
            "model": _normalize_value(spec.model),
            "max_chars": spec.max_chars,
            "payload": _normalize_value(spec.payload or {}),
        }

    def hash_spec(self, spec: CacheKeySpec) -> str:
        canonical_dict = self.build_canonical_payload(spec)
        canonical_json = json.dumps(
            canonical_dict,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    def hash_question_feedback(
        self,
        *,
        pipeline_type: str,
        template_version: str,
        model: str,
        question_id: str,
        question_text: str,
        explanation: str,
        diagnosis: str | None = None,
        answer_id: str | None = None,
        extra_context: dict[str, Any] | None = None,
        max_chars: int = 130,
    ) -> str:
        payload: dict[str, Any] = {
            "question_id": question_id,
            "question_text": question_text,
            "explanation": explanation,
            "diagnosis": diagnosis,
            "answer_id": answer_id,
            "context": extra_context or {},
        }
        spec = CacheKeySpec(
            pipeline_type=pipeline_type,
            template_version=template_version,
            model=model,
            max_chars=max_chars,
            payload=payload,
        )
        return self.hash_spec(spec)