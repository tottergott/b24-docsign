from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ApplicationStatus(str, Enum):
    received = "received"
    generating = "generating"
    awaiting_signature = "awaiting_signature"
    signed = "signed"
    completed = "completed"
    error = "error"


class ApplicationCreate(BaseModel):
    external_id: str | None = None
    title: str = "Новая заявка"
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    assignee_id: int | None = None
    fields: dict[str, Any] = Field(default_factory=dict)


class SubmissionStatus(BaseModel):
    submission_id: str
    status: ApplicationStatus
    bitrix_entity_id: int | None = None
    document_urls: list[str] = Field(default_factory=list)
    signed_document_urls: list[str] = Field(default_factory=list)
    message: str | None = None


class SigningWebhook(BaseModel):
    submission_id: str
    event: str
    signed_documents: list[str] = Field(default_factory=list)
    signers: list[dict[str, Any]] = Field(default_factory=list)
    message: str | None = None
