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


class RetrievalModeUpdate(BaseModel):
    mode: Literal["hybrid_graph", "vectorless_ml", "vectorless_llm"]
