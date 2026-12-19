from typing import Literal

from pydantic import BaseModel, Field


class User(BaseModel):
    id: str = Field(pattern=r"^(CU|ST)-[0-9]{3,10}$")
    role: Literal["customer", "claims_executive", "claims_manager"]


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    user: User
    conversation_id: str | None = Field(default=None, max_length=100)
    document_ids: list[str] = Field(default_factory=list, max_length=10)


class Reply(BaseModel):
    answer: str = Field(min_length=1, max_length=20000)
    value: str | float | int | None = None
    sources: list[str] = Field(default_factory=list, max_length=30)
    refused: bool = False
    mode: str = "rag"
    evidence: list[dict] = Field(default_factory=list)
    trace_id: str | None = None


class FeedbackSubmission(BaseModel):
    rating: Literal["up", "down"]
    question: str = Field(min_length=1, max_length=2000)
    trace_id: str | None = None
    failure_tag: str = Field(default="general", max_length=64)
    original_value: str | float | int | None = None
    expected_value: str | float | int | None = None
    expected_source: str | None = Field(default=None, max_length=300)
    manager_note: str = Field(default="", max_length=1000)


class EvalSuiteRequest(BaseModel):
    suite_name: Literal["smoke_fast", "custom_16", "official_53", "feedback_regression"] = "smoke_fast"
    retrieval_mode: Literal["hybrid_graph", "vectorless_ml", "vectorless_llm"] = "hybrid_graph"


class PromoteFeedbackRequest(BaseModel):
    trigger_override: str | None = Field(default=None, max_length=200)
    hint_override: str | None = Field(default=None, max_length=600)
    retrieval_mode: Literal["hybrid_graph", "vectorless_ml", "vectorless_llm"] = "hybrid_graph"


class RollbackVersionRequest(BaseModel):
    target_version: int = Field(ge=1)


class RetrievalModeUpdate(BaseModel):
    mode: Literal["hybrid_graph", "vectorless_ml", "vectorless_llm"]
