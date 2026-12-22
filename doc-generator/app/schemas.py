from typing import Any
from pydantic import BaseModel, Field, field_validator
import re

TEMPLATE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


class TemplateMeta(BaseModel):
    id: str
    title: str
    filename: str
    version: str = "1.0"
    description: str = ""

    @field_validator("id")
    @classmethod
    def check_id(cls, value: str) -> str:
        if not TEMPLATE_ID_RE.match(value):
            raise ValueError("Некорректный идентификатор шаблона")
        return value


class MaterialInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    size_bytes: int = Field(default=0, ge=0)
    sha256: str = ""


class MaterialEntry(BaseModel):
    index: int
    name: str
    extension: str
    size_bytes: int
    size_human: str
    sha256: str = ""


class GenerateRequest(BaseModel):
    fullName: str = Field(..., min_length=1, max_length=200)
    email: str = Field(..., min_length=3, max_length=200)
    phone: str = Field(default="", max_length=50)
    projectTitle: str = Field(..., min_length=1, max_length=300)
    projectDescription: str = Field(default="", max_length=5000)
    documents: list[str] = Field(..., min_length=1)
    files: list[MaterialInput] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class GeneratedDocument(BaseModel):
    id: str
    template_id: str
    title: str
    url: str
    download_url: str
    sha256: str


class GenerateResponse(BaseModel):
    ok: bool = True
    bundle_id: str
    generated_at: str
    documents: list[GeneratedDocument]
    bundle: GeneratedDocument
    materials: list[MaterialEntry]
