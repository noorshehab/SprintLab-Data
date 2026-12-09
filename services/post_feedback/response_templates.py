from pydantic import BaseModel, Field, model_validator


class LanguagePostFeedbackResponse(BaseModel):
    language_difficulty_source: str = Field(
        description="Short callout pointing out the specific source of language difficulty in the question."
    )
    edited_explanation: str = Field(
        description="Adjusted core explanation tailored to the language challenge within the 130-character total budget."
    )

    @property
    def combined_text(self) -> str:
        return f"{self.language_difficulty_source.strip()} {self.edited_explanation.strip()}".strip()

    @model_validator(mode="after")
    def validate_total_length(self) -> "LanguagePostFeedbackResponse":
        src = self.language_difficulty_source.strip()
        exp = self.edited_explanation.strip()
        if not src or not exp:
            raise ValueError("Both language_difficulty_source and edited_explanation are required.")
        total = len(f"{src} {exp}")
        if total > 130:
            raise ValueError(
                f"Combined length of language_difficulty_source and edited_explanation must be <= 130 characters; got {total}."
            )
        self.language_difficulty_source = src
        self.edited_explanation = exp
        return self


class WorkingMemoryPostFeedbackResponse(BaseModel):
    extracted_info: str = Field(
        description="Key pieces of information the student needed to extract from the question."
    )
    edited_explanation: str = Field(
        description="Adjusted explanation showing how the extracted information is used to answer the question."
    )

    @property
    def combined_text(self) -> str:
        return f"{self.extracted_info.strip()} {self.edited_explanation.strip()}".strip()

    @model_validator(mode="after")
    def validate_total_length(self) -> "WorkingMemoryPostFeedbackResponse":
        ext = self.extracted_info.strip()
        exp = self.edited_explanation.strip()
        if not ext or not exp:
            raise ValueError("Both extracted_info and edited_explanation are required.")
        total = len(f"{ext} {exp}")
        if total > 130:
            raise ValueError(
                f"Combined length of extracted_info and edited_explanation must be <= 130 characters; got {total}."
            )
        self.extracted_info = ext
        self.edited_explanation = exp
        return self

class MisconceptionPostFeedbackResponse(BaseModel):
    misconception_callout: str = Field(
        description="Concise statement of the misconception factored into the feedback."
    )
    edited_explanation: str = Field(
        description="Adjusted explanation addressing the misconception within the 130-character total budget."
    )

    @property
    def combined_text(self) -> str:
        return f"{self.misconception_callout.strip()} {self.edited_explanation.strip()}".strip()

    @model_validator(mode="after")
    def validate_total_length(self) -> "MisconceptionPostFeedbackResponse":
        call = self.misconception_callout.strip()
        exp = self.edited_explanation.strip()
        if not call or not exp:
            raise ValueError("Both misconception_callout and edited_explanation are required.")
        total = len(f"{call} {exp}")
        if total > 130:
            raise ValueError(
                f"Combined length of misconception_callout and edited_explanation must be <= 130 characters; got {total}."
            )
        self.misconception_callout = call
        self.edited_explanation = exp
        return self

class PrerequisitePostFeedbackResponse(BaseModel):
    prerequisite_callout: str = Field(
        description="Concise prerequisite concept reminder factored into the feedback."
    )
    edited_explanation: str = Field(
        description="Adjusted explanation integrating the prerequisite concept within the 130-character total budget."
    )

    @property
    def combined_text(self) -> str:
        return f"{self.prerequisite_callout.strip()} {self.edited_explanation.strip()}".strip()

    @model_validator(mode="after")
    def validate_total_length(self) -> "PrerequisitePostFeedbackResponse":
        pre = self.prerequisite_callout.strip()
        exp = self.edited_explanation.strip()
        if not pre or not exp:
            raise ValueError("Both prerequisite_callout and edited_explanation are required.")
        total = len(f"{pre} {exp}")
        if total > 130:
            raise ValueError(
                f"Combined length of prerequisite_callout and edited_explanation must be <= 130 characters; got {total}."
            )
        self.prerequisite_callout = pre
        self.edited_explanation = exp
        return self  

