from __future__ import annotations

import hashlib
from pathlib import Path

from services.post_feedback.pipeline_parent import PipelineParts
from services.post_feedback.response_templates import (
    LanguagePostFeedbackResponse,
    MisconceptionPostFeedbackResponse,
    PrerequisitePostFeedbackResponse,
    WorkingMemoryPostFeedbackResponse,
)

TEMPLATE_DIR = Path(__file__).resolve().parent / 'jinja_templates'
GAP_PRIOR = 'gap_prior'
MISCONCEPTION = 'misconception'
LANGUAGE_STEM = 'language_stem'
LANGUAGE_OPTION = 'language_option'
WORKING_MEMORY = 'working_memory'


def _load_template(name: str):
    from jinja2 import Template
    return Template((TEMPLATE_DIR / name).read_text(encoding='utf-8'))


def _template_version(name: str) -> str:
    digest = hashlib.sha256((TEMPLATE_DIR / name).read_bytes()).hexdigest()
    return digest[:12]


def _parts(pipeline_type: str, template_name: str, response_model) -> PipelineParts:
    return PipelineParts(
        pipeline_type=pipeline_type,
        template_version=_template_version(template_name),
        template=_load_template(template_name),
        response_model=response_model,
    )


def build_pipeline_parts() -> dict[str, PipelineParts]:
    return {
        GAP_PRIOR: _parts(
            GAP_PRIOR, 'gap_prior.j2', PrerequisitePostFeedbackResponse),
        MISCONCEPTION: _parts(
            MISCONCEPTION, 'misconception_option.j2',
            MisconceptionPostFeedbackResponse),
        LANGUAGE_STEM: _parts(
            LANGUAGE_STEM, 'language_question.j2', LanguagePostFeedbackResponse),
        LANGUAGE_OPTION: _parts(
            LANGUAGE_OPTION, 'language_option.j2', LanguagePostFeedbackResponse),
        WORKING_MEMORY: _parts(
            WORKING_MEMORY, 'working_memory.j2',
            WorkingMemoryPostFeedbackResponse),
    }
