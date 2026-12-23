from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from app.schemas import AuditVerifyResponse

GENESIS_HASH = "0" * 64

_PHONE_CLEAN_RE = re.compile(r"[\s\-()]+")

_REQUIRED_RECORD_KEYS: frozenset[str] = frozenset(
    {
        "timestamp_utc",
        "event",
        "session_id",
        "actor_ip",
        "details",
        "prev_hash",
        "entry_hash",
    }
)

_SENSITIVE_DETAIL_KEYS: frozenset[str] = frozenset(
    {
        "otp",
        "otp_code",
        "otp_code_for_delivery",
        "otp_hmac",
        "api_key",
        "internal_api_key",
        "signing_secret_key",
        "secret",
        "password",
        "signer_contact",
        "signer_name",
    }
)


class AuditEvent(str, Enum):
    FILE_VALIDATION = "FILE_VALIDATION"
    SIGN_SESSION_CREATED = "SIGN_SESSION_CREATED"
    SIGN_BAD_OTP = "SIGN_BAD_OTP"
    SIGN_EXPIRED = "SIGN_EXPIRED"
    SIGN_BLOCKED = "SIGN_BLOCKED"
    SIGN_INTEGRITY_ALERT = "SIGN_INTEGRITY_ALERT"
    SIGN_COMPLETED = "SIGN_COMPLETED"
    SIGN_VERIFY = "SIGN_VERIFY"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def mask_contact(contact: str) -> str:
    cleaned = contact.strip()
    if not cleaned:
        return "***"
    if "@" in cleaned:
        local, domain = cleaned.split("@", 1)
        if not local:
            return f"***@{domain}"
        prefix = local[:2] if len(local) >= 2 else local[0]
        return f"{prefix}***@{domain}"
    phone = _PHONE_CLEAN_RE.sub("", cleaned)
    if phone.startswith("+") and len(phone) >= 4:
        return f"{phone[:2]}***{phone[-2:]}"
    if len(phone) >= 4:
        return f"{phone[:1]}***{phone[-2:]}"
    return "***"


def mask_name(name: str) -> str:
    parts = [part for part in name.strip().split() if part]
    if not parts:
        return "***"
    return " ".join(f"{part[0]}***" for part in parts)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, dict):
        return _sanitize_details(value)
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _sanitize_details(details: dict[str, Any]) -> dict[str, Any]:
    sanitized: dict[str, Any] = {}
    for key, value in details.items():
        key_str = str(key)
        if key_str.lower() in _SENSITIVE_DETAIL_KEYS:
            sanitized[key_str] = "[REDACTED]"
        else:
            sanitized[key_str] = _sanitize_value(value)
    return sanitized


def _canonical_json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _compute_entry_hash(record_without_hash: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(record_without_hash).encode("utf-8")).hexdigest()


class AuditLogger:
    def __init__(self, log_path: Path) -> None:
        self.log_path = Path(log_path)
        self._lock = threading.Lock()

    def ensure_storage(self) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def _read_last_hash_unlocked(self) -> str:
        if not self.log_path.exists():
            return GENESIS_HASH
        last_non_empty = ""
        with self.log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if stripped:
                    last_non_empty = stripped
        if not last_non_empty:
            return GENESIS_HASH
        try:
            record = json.loads(last_non_empty)
            entry_hash = record.get("entry_hash")
            if isinstance(entry_hash, str) and entry_hash:
                return entry_hash
        except (json.JSONDecodeError, AttributeError):
            pass
        return "CORRUPTED_CHAIN"

    def log(
        self,
        event: str | AuditEvent,
        *,
        session_id: str | None = None,
        actor_ip: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        event_value = event.value if isinstance(event, AuditEvent) else str(event)
        safe_details = _sanitize_details(details or {})

        with self._lock:
            self.ensure_storage()
            prev_hash = self._read_last_hash_unlocked()
            record: dict[str, Any] = {
                "timestamp_utc": utc_now_iso(),
                "event": event_value,
                "session_id": session_id,
                "actor_ip": actor_ip,
                "details": safe_details,
                "prev_hash": prev_hash,
            }
            record["entry_hash"] = _compute_entry_hash(record)
            line = _canonical_json(record) + "\n"
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()
            return record

    def verify_chain(self) -> AuditVerifyResponse:
        with self._lock:
            if not self.log_path.exists():
                return AuditVerifyResponse(chain_intact=True, records_checked=0)

            expected_prev_hash = GENESIS_HASH
            records_checked = 0

            with self.log_path.open("r", encoding="utf-8") as fh:
                for line_no, raw_line in enumerate(fh, start=1):
                    stripped = raw_line.strip()
                    if not stripped:
                        continue
                    try:
                        record = json.loads(stripped)
                    except json.JSONDecodeError:
                        return AuditVerifyResponse(
                            chain_intact=False,
                            records_checked=records_checked,
                            broken_at_line=line_no,
                            error="Некорректный JSON в записи журнала аудита.",
                        )

                    if not isinstance(record, dict):
                        return AuditVerifyResponse(
                            chain_intact=False,
                            records_checked=records_checked,
                            broken_at_line=line_no,
                            error="Запись журнала аудита не является JSON-объектом.",
                        )

                    if not _REQUIRED_RECORD_KEYS.issubset(record.keys()):
                        return AuditVerifyResponse(
                            chain_intact=False,
                            records_checked=records_checked,
                            broken_at_line=line_no,
                            error="В записи журнала аудита отсутствуют обязательные поля.",
                        )

                    actual_prev = record.get("prev_hash")
                    actual_hash = record.get("entry_hash")
                    if not isinstance(actual_prev, str) or not isinstance(actual_hash, str):
                        return AuditVerifyResponse(
                            chain_intact=False,
                            records_checked=records_checked,
                            broken_at_line=line_no,
                            error="Поля prev_hash/entry_hash имеют некорректный тип.",
                        )

                    if not hmac.compare_digest(actual_prev, expected_prev_hash):
                        return AuditVerifyResponse(
                            chain_intact=False,
                            records_checked=records_checked,
                            broken_at_line=line_no,
                            error="Нарушена связность хэш-цепочки (несовпадение prev_hash).",
                        )

                    record_without_hash = {
                        key: value for key, value in record.items() if key != "entry_hash"
                    }
                    computed_hash = _compute_entry_hash(record_without_hash)
                    if not hmac.compare_digest(computed_hash, actual_hash):
                        return AuditVerifyResponse(
                            chain_intact=False,
                            records_checked=records_checked,
                            broken_at_line=line_no,
                            error="Нарушена целостность записи (несовпадение entry_hash).",
                        )

                    expected_prev_hash = actual_hash
                    records_checked += 1

            return AuditVerifyResponse(
                chain_intact=True,
                records_checked=records_checked,
            )
