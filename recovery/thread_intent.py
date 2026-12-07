"""User-confirmed dimensions, distinct from measured mesh facts and hypotheses."""
from pydantic import BaseModel, ConfigDict, Field


class SmoothIntent(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)
    thread_pitch_mm: float = Field(gt=0, strict=True)
    head_diameter_mm: float = Field(gt=0, strict=True)
    overall_length_mm: float = Field(gt=0, strict=True)


def validate_intent(value, policy='analytic'):
    if value is None:
        return None
    if policy != 'analytic':
        raise ValueError('Known smooth-feature dimensions require the Smooth analytic policy')
    intent = value if isinstance(value, SmoothIntent) else SmoothIntent.model_validate(value)
    return intent.model_dump()
