from __future__ import annotations

import re
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_PHONE_CLEAN_RE = re.compile(r"[\s\-()]+")
_PHONE_RE = re.compile(r"^\+?\d{10,15}$")
_OTP_RE = re.compile(r"^\d{6}$")


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def validate_uuid_str(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("session_id должен быть строкой в формате UUID.")
    cleaned = value.strip()
    try:
        parsed = uuid.UUID(cleaned)
    except ValueError as exc:
        raise ValueError("Некорректный формат UUID для session_id.") from exc
    return str(parsed)


def validate_document_id(value: str) -> str:
    cleaned = value.strip()
    if not (1 <= len(cleaned) <= 128):
        raise ValueError("document_id должен содержать от 1 до 128 символов.")
    if _has_control_chars(cleaned):
        raise ValueError("document_id не должен содержать управляющие символы.")
    if "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ValueError("document_id не должен содержать разделители пути или '..'.")
    return cleaned


def validate_signer_name(value: str) -> str:
    cleaned = value.strip()
    if not (2 <= len(cleaned) <= 200):
        raise ValueError("signer_name должен содержать от 2 до 200 символов.")
    if _has_control_chars(cleaned):
        raise ValueError("signer_name не должен содержать управляющие символы.")
    return cleaned


def validate_signer_contact(value: str) -> str:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 254:
        raise ValueError("signer_contact должен быть непустым и не длиннее 254 символов.")
    if _has_control_chars(cleaned):
        raise ValueError("signer_contact не должен содержать управляющие символы.")
    if _EMAIL_RE.match(cleaned):
        return cleaned
    phone_normalized = _PHONE_CLEAN_RE.sub("", cleaned)
    if _PHONE_RE.match(phone_normalized):
        return cleaned
    raise ValueError("signer_contact должен быть корректным email или номером телефона.")


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(..., examples=["ok"])
    service: str = Field(..., examples=["b24-docsign-signing-security"])
    signing_provider: str = Field(..., examples=["otp_pep"])


class FileValidationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid: bool
    safe_filename: str
    extension: str
    size_bytes: int
    sha256: str


class SignInitResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    document_id: str
    status: str
    original_sha256: str
    expires_at_utc: str
    otp_code_for_delivery: str = Field(
        ...,
        description="Одноразовый код для отправки подписанту по email/SMS. Не передавать на фронтенд и не логировать.",
    )


class SignConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    otp_code: str
    explicit_consent: bool
    personal_data_consent: bool

    @field_validator("session_id")
    @classmethod
    def _check_session_id(cls, value: str) -> str:
        return validate_uuid_str(value)

    @field_validator("otp_code")
    @classmethod
    def _check_otp_code(cls, value: str) -> str:
        cleaned = value.strip()
        if not _OTP_RE.match(cleaned):
            raise ValueError("otp_code должен состоять ровно из 6 цифр.")
        return cleaned


class SignConfirmResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    status: str
    signed_at_utc: str
    original_sha256: str
    signed_sha256: str


class SignStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    document_id: str
    provider: str
    status: str
    signer_contact_masked: str
    original_sha256: str
    signed_sha256: str | None = None
    created_at_utc: str
    expires_at_utc: str
    signed_at_utc: str | None = None
    attempts: int
    max_attempts: int


class SignVerifyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    valid: bool
    expected_sha256: str | None = None
    actual_sha256: str
    status: str
    signed_at_utc: str | None = None
    detail: str


class AuditVerifyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chain_intact: bool
    records_checked: int
    broken_at_line: int | None = None
    error: str | None = None
