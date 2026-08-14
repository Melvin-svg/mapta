from pydantic import BaseModel


class CreateAssessmentRequest(BaseModel):
    target_id: str = "juice-shop"


class AssessmentSummary(BaseModel):
    job_id: str
    state: str
    stopped_reason: str | None = None
    tool_calls: int
    retries: int
    findings: list[dict]
