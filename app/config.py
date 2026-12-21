from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

MODULE_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pdf",
        ".docx",
        ".pptx",
        ".xlsx",
        ".zip",
        ".rar",
        ".7z",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".txt",
        ".md",
        ".csv",
        ".json",
        ".xml",
        ".py",
        ".js",
        ".ts",
        ".c",
        ".cpp",
        ".h",
        ".cs",
        ".java",
        ".html",
        ".css",
    }
)

SUPPORTED_PROVIDERS: frozenset[str] = frozenset({"otp_pep", "bitrix24_sign"})

_WEAK_SECRET_SUBSTRINGS: tuple[str, ...] = (
    "changeme",
    "replace",
    "example",
    "placeholder",
    "your_",
    "secret_key",
    "default",
    "test_key",
    "123456",
)


class ConfigurationError(RuntimeError):
    pass


def _validate_secret(name: str, value: str | None) -> str:
    if value is None:
        raise ConfigurationError(f"Не задана обязательная переменная окружения {name}.")
    cleaned = value.strip()
    if not cleaned:
        raise ConfigurationError(f"Переменная окружения {name} не должна быть пустой.")
    if len(cleaned) < 32:
        raise ConfigurationError(
            f"Переменная окружения {name} слишком короткая (минимум 32 символа)."
        )
    lowered = cleaned.lower()
    if any(token in lowered for token in _WEAK_SECRET_SUBSTRINGS):
        raise ConfigurationError(
            f"Переменная окружения {name} содержит небезопасное шаблонное значение."
        )
    if len(set(cleaned)) < 8:
        raise ConfigurationError(
            f"Переменная окружения {name} имеет слишком низкую энтропию."
        )
    return cleaned


def _parse_bool(name: str, raw: str | None, default: bool) -> bool:
    if raw is None or raw.strip() == "":
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigurationError(f"Некорректное булево значение для {name}.")


def _parse_int(name: str, raw: str | None, default: int) -> int:
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ConfigurationError(f"Некорректное целое число для {name}.") from exc


def _parse_float(name: str, raw: str | None, default: float) -> float:
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw.strip())
    except ValueError as exc:
        raise ConfigurationError(f"Некорректное число для {name}.") from exc


def _parse_extensions(raw: str | None) -> frozenset[str]:
    if raw is None or raw.strip() == "":
        return DEFAULT_ALLOWED_EXTENSIONS
    items: set[str] = set()
    for part in raw.split(","):
        ext = part.strip().lower()
        if not ext:
            continue
        if not ext.startswith("."):
            ext = f".{ext}"
        items.add(ext)
    if not items:
        raise ConfigurationError("Список ALLOWED_EXTENSIONS не должен быть пустым.")
    return frozenset(items)


def _resolve_path(raw: str | Path) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = MODULE_ROOT / path
    return path.resolve()


@dataclass(frozen=True)
class Settings:
    signing_secret_key: str = field(repr=False)
    internal_api_key: str = field(repr=False)
    storage_dir: Path
    service_name: str = "b24-docsign-signing-security"
    app_host: str = "127.0.0.1"
    app_port: int = 8003
    signing_provider: str = "otp_pep"
    db_path: Path | None = None
    audit_log_path: Path | None = None
    max_file_size_mb: float = 25.0
    allowed_extensions: frozenset[str] = DEFAULT_ALLOWED_EXTENSIONS
    zip_max_uncompressed_size_mb: float = 100.0
    zip_max_compression_ratio: float = 100.0
    zip_max_files: int = 500
    otp_ttl_seconds: int = 600
    otp_max_attempts: int = 5
    trust_proxy_headers: bool = True
    bitrix24_webhook_url: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "signing_secret_key",
            _validate_secret("SIGNING_SECRET_KEY", self.signing_secret_key),
        )
        object.__setattr__(
            self,
            "internal_api_key",
            _validate_secret("INTERNAL_API_KEY", self.internal_api_key),
        )
        object.__setattr__(self, "storage_dir", _resolve_path(self.storage_dir))

        if self.db_path is not None:
            object.__setattr__(self, "db_path", _resolve_path(self.db_path))
        if self.audit_log_path is not None:
            object.__setattr__(
                self, "audit_log_path", _resolve_path(self.audit_log_path)
            )

        provider = self.signing_provider.strip().lower()
        if provider not in SUPPORTED_PROVIDERS:
            raise ConfigurationError(
                f"Неподдерживаемый SIGNING_PROVIDER: {provider!r}. "
                f"Допустимые значения: {', '.join(sorted(SUPPORTED_PROVIDERS))}."
            )
        object.__setattr__(self, "signing_provider", provider)

        if not (1 <= self.app_port <= 65535):
            raise ConfigurationError("APP_PORT должен быть в диапазоне 1..65535.")
        if self.max_file_size_mb <= 0:
            raise ConfigurationError("MAX_FILE_SIZE_MB должен быть больше 0.")
        if self.zip_max_uncompressed_size_mb <= 0:
            raise ConfigurationError(
                "ZIP_MAX_UNCOMPRESSED_SIZE_MB должен быть больше 0."
            )
        if self.zip_max_compression_ratio <= 1:
            raise ConfigurationError("ZIP_MAX_COMPRESSION_RATIO должен быть больше 1.")
        if self.zip_max_files < 1:
            raise ConfigurationError("ZIP_MAX_FILES должен быть не меньше 1.")
        if self.otp_ttl_seconds < 1:
            raise ConfigurationError("OTP_TTL_SECONDS должен быть не меньше 1.")
        if self.otp_max_attempts < 1:
            raise ConfigurationError("OTP_MAX_ATTEMPTS должен быть не меньше 1.")
        if not self.allowed_extensions:
            raise ConfigurationError("ALLOWED_EXTENSIONS не должен быть пустым.")

    @property
    def originals_dir(self) -> Path:
        return self.storage_dir / "originals"

    @property
    def signed_dir(self) -> Path:
        return self.storage_dir / "signed"

    @property
    def resolved_db_path(self) -> Path:
        return self.db_path or (self.storage_dir / "signing.db")

    @property
    def resolved_audit_log_path(self) -> Path:
        return self.audit_log_path or (self.storage_dir / "audit.jsonl")

    @property
    def max_file_size_bytes(self) -> int:
        return int(self.max_file_size_mb * 1024 * 1024)

    @property
    def zip_max_uncompressed_bytes(self) -> int:
        return int(self.zip_max_uncompressed_size_mb * 1024 * 1024)


def load_settings(
    env_file: Path | str | None = None, *, load_env_file: bool = True
) -> Settings:
    if load_env_file:
        dotenv_path = Path(env_file) if env_file is not None else (MODULE_ROOT / ".env")
        load_dotenv(dotenv_path=dotenv_path, override=False)

    webhook_raw = os.getenv("BITRIX24_WEBHOOK_URL", "").strip()
    storage_raw = os.getenv("STORAGE_DIR", "storage").strip() or "storage"

    return Settings(
        service_name=os.getenv("SERVICE_NAME", "b24-docsign-signing-security").strip()
        or "b24-docsign-signing-security",
        app_host=os.getenv("APP_HOST", "127.0.0.1").strip() or "127.0.0.1",
        app_port=_parse_int("APP_PORT", os.getenv("APP_PORT"), 8003),
        signing_provider=os.getenv("SIGNING_PROVIDER", "otp_pep").strip() or "otp_pep",
        signing_secret_key=os.getenv("SIGNING_SECRET_KEY", ""),
        internal_api_key=os.getenv("INTERNAL_API_KEY", ""),
        storage_dir=Path(storage_raw),
        max_file_size_mb=_parse_float(
            "MAX_FILE_SIZE_MB", os.getenv("MAX_FILE_SIZE_MB"), 25.0
        ),
        allowed_extensions=_parse_extensions(os.getenv("ALLOWED_EXTENSIONS")),
        zip_max_uncompressed_size_mb=_parse_float(
            "ZIP_MAX_UNCOMPRESSED_SIZE_MB",
            os.getenv("ZIP_MAX_UNCOMPRESSED_SIZE_MB"),
            100.0,
        ),
        zip_max_compression_ratio=_parse_float(
            "ZIP_MAX_COMPRESSION_RATIO",
            os.getenv("ZIP_MAX_COMPRESSION_RATIO"),
            100.0,
        ),
        zip_max_files=_parse_int("ZIP_MAX_FILES", os.getenv("ZIP_MAX_FILES"), 500),
        otp_ttl_seconds=_parse_int(
            "OTP_TTL_SECONDS", os.getenv("OTP_TTL_SECONDS"), 600
        ),
        otp_max_attempts=_parse_int(
            "OTP_MAX_ATTEMPTS", os.getenv("OTP_MAX_ATTEMPTS"), 5
        ),
        trust_proxy_headers=_parse_bool(
            "TRUST_PROXY_HEADERS", os.getenv("TRUST_PROXY_HEADERS"), True
        ),
        bitrix24_webhook_url=webhook_raw or None,
    )
