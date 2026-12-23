from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.config import ConfigurationError, Settings
from app.main import create_app

TEST_SIGNING_SECRET = "a9f3c7e1b5d28460f4a8c2e6d0b97531a1b2c3d4e5f60718293a4b5c6d7e8f90"
TEST_API_KEY = "7f1e9d3c5b7a24680ace1357bdf02468fedcba98765432101122334455667788"
API_HEADERS = {"X-API-Key": TEST_API_KEY}


def _make_pdf_bytes(title: str = "Synthetic Test Document", pages: int = 1) -> bytes:
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    for idx in range(1, pages + 1):
        c.setFont("Helvetica", 14)
        c.drawString(72, 750, f"{title} - page {idx}")
        c.showPage()
    c.save()
    return buffer.getvalue()


def _make_zip_bytes(entries: dict[str, bytes], compress_type: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compress_type) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buffer.getvalue()


def _build_settings(tmp_path: Path, **overrides: Any) -> Settings:
    params: dict[str, Any] = {
        "signing_secret_key": TEST_SIGNING_SECRET,
        "internal_api_key": TEST_API_KEY,
        "storage_dir": tmp_path / "storage",
        "max_file_size_mb": 1.0,
        "zip_max_uncompressed_size_mb": 2.0,
        "zip_max_compression_ratio": 50.0,
        "zip_max_files": 20,
        "otp_ttl_seconds": 600,
        "otp_max_attempts": 3,
    }
    params.update(overrides)
    return Settings(**params)


def test_config_fail_fast_rejects_missing_and_weak_secrets(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        Settings(
            signing_secret_key="",
            internal_api_key=TEST_API_KEY,
            storage_dir=tmp_path,
        )

    with pytest.raises(ConfigurationError):
        Settings(
            signing_secret_key="short_secret",
            internal_api_key=TEST_API_KEY,
            storage_dir=tmp_path,
        )

    with pytest.raises(ConfigurationError):
        Settings(
            signing_secret_key="REPLACE_WITH_64_HEX_CHARS_FROM_SECRETS_TOKEN_HEX_32",
            internal_api_key=TEST_API_KEY,
            storage_dir=tmp_path,
        )

    with pytest.raises(ConfigurationError):
        Settings(
            signing_secret_key="a" * 64,
            internal_api_key=TEST_API_KEY,
            storage_dir=tmp_path,
        )

    with pytest.raises(ConfigurationError):
        _build_settings(tmp_path, signing_provider="unknown_provider")


def test_health_open_and_protected_routes_require_api_key(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings=settings)
    pdf_bytes = _make_pdf_bytes()
    fake_uuid = "11111111-1111-4111-8111-111111111111"

    with TestClient(app) as client:
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.json() == {
            "status": "ok",
            "service": settings.service_name,
            "signing_provider": "otp_pep",
        }
        assert health_resp.headers.get("X-Content-Type-Options") == "nosniff"

        protected_calls = [
            ("POST", "/validate-file", {"files": {"file": ("doc.pdf", pdf_bytes, "application/pdf")}}),
            (
                "POST",
                "/sign/init",
                {
                    "data": {
                        "document_id": "DOC-1",
                        "signer_name": "Тестовый Автор",
                        "signer_contact": "author@example.com",
                    },
                    "files": {"pdf_file": ("doc.pdf", pdf_bytes, "application/pdf")},
                },
            ),
            (
                "POST",
                "/sign/confirm",
                {
                    "json": {
                        "session_id": fake_uuid,
                        "otp_code": "123456",
                        "explicit_consent": True,
                        "personal_data_consent": True,
                    }
                },
            ),
            ("GET", f"/sign/status/{fake_uuid}", {}),
            ("GET", f"/sign/download/{fake_uuid}", {}),
            (
                "POST",
                "/sign/verify",
                {
                    "data": {"session_id": fake_uuid},
                    "files": {"pdf_file": ("doc.pdf", pdf_bytes, "application/pdf")},
                },
            ),
            ("GET", "/audit/verify", {}),
        ]

        for method, path, kwargs in protected_calls:
            resp_no_key = client.request(method, path, **kwargs)
            assert resp_no_key.status_code == 401, f"Expected 401 without key for {method} {path}"

            resp_bad_key = client.request(
                method, path, headers={"X-API-Key": "wrong-key-value"}, **kwargs
            )
            assert resp_bad_key.status_code == 401, f"Expected 401 with bad key for {method} {path}"


def test_validate_file_valid_pdf_and_py_and_sanitizes_traversal(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings=settings)
    pdf_bytes = _make_pdf_bytes()
    py_bytes = b"def greet(name: str) -> str:\n    return f'Hello, {name}!'\n"
    txt_bytes = "Безопасный текстовый файл\n".encode("utf-8")
    valid_zip = _make_zip_bytes({"src/main.py": py_bytes, "README.md": txt_bytes})

    with TestClient(app) as client:
        r_pdf = client.post(
            "/validate-file",
            headers=API_HEADERS,
            files={"file": ("Авторский_материал.pdf", pdf_bytes, "application/pdf")},
        )
        assert r_pdf.status_code == 200
        data_pdf = r_pdf.json()
        assert data_pdf["valid"] is True
        assert data_pdf["safe_filename"] == "Авторский_материал.pdf"
        assert data_pdf["extension"] == ".pdf"
        assert data_pdf["size_bytes"] == len(pdf_bytes)
        assert data_pdf["sha256"] == hashlib.sha256(pdf_bytes).hexdigest()

        r_py = client.post(
            "/validate-file",
            headers=API_HEADERS,
            files={"file": ("module.py", py_bytes, "text/x-python")},
        )
        assert r_py.status_code == 200
        assert r_py.json()["extension"] == ".py"

        r_trav = client.post(
            "/validate-file",
            headers=API_HEADERS,
            files={"file": ("../../evil.txt", txt_bytes, "text/plain")},
        )
        assert r_trav.status_code == 200
        assert r_trav.json()["safe_filename"] == "evil.txt"
        assert r_trav.json()["extension"] == ".txt"

        r_zip = client.post(
            "/validate-file",
            headers=API_HEADERS,
            files={"file": ("archive.zip", valid_zip, "application/zip")},
        )
        assert r_zip.status_code == 200
        assert r_zip.json()["extension"] == ".zip"


def test_validate_file_rejects_malicious_and_invalid_files(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings=settings)

    fake_pdf = b"MZ\x90\x00\x03\x00\x00\x00fake-executable-content"
    oversized_txt = b"A" * (settings.max_file_size_bytes + 10)
    corrupted_zip = b"PK\x03\x04not-a-valid-zip-archive-body"
    zip_bomb = _make_zip_bytes({"bomb.txt": b"0" * (512 * 1024)})
    traversal_zip = _make_zip_bytes({"../escape.txt": b"oops"})
    null_byte_txt = b"normal prefix\x00binary payload"

    bad_cases = [
        ("renamed_exe.pdf", fake_pdf, "application/pdf"),
        ("contract.pdf.exe", fake_pdf, "application/octet-stream"),
        ("dropper.exe.pdf", _make_pdf_bytes(), "application/pdf"),
        ("too_big.txt", oversized_txt, "text/plain"),
        ("broken.zip", corrupted_zip, "application/zip"),
        ("bomb.zip", zip_bomb, "application/zip"),
        ("evil_paths.zip", traversal_zip, "application/zip"),
        ("binary_in_text.txt", null_byte_txt, "text/plain"),
        ("empty.txt", b"", "text/plain"),
    ]

    with TestClient(app) as client:
        for fname, content, mime in bad_cases:
            resp = client.post(
                "/validate-file",
                headers=API_HEADERS,
                files={"file": (fname, content, mime)},
            )
            assert resp.status_code == 400, f"Expected 400 for {fname}, got {resp.status_code}: {resp.text}"


def test_sign_init_input_validation(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings=settings)
    pdf_bytes = _make_pdf_bytes()

    with TestClient(app) as client:
        r_bad_contact = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-100",
                "signer_name": "Иванов Иван",
                "signer_contact": "not-an-email-or-phone",
            },
            files={"pdf_file": ("doc.pdf", pdf_bytes, "application/pdf")},
        )
        assert r_bad_contact.status_code in (400, 422)

        r_not_pdf = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-100",
                "signer_name": "Иванов Иван",
                "signer_contact": "ivan@example.com",
            },
            files={"pdf_file": ("doc.txt", b"hello world", "text/plain")},
        )
        assert r_not_pdf.status_code in (400, 422)

        r_fake_pdf = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-100",
                "signer_name": "Иванов Иван",
                "signer_contact": "ivan@example.com",
            },
            files={"pdf_file": ("doc.pdf", b"MZ\x90\x00fake", "application/pdf")},
        )
        assert r_fake_pdf.status_code in (400, 422)

        r_bad_doc_id = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "../DOC-100",
                "signer_name": "Иванов Иван",
                "signer_contact": "ivan@example.com",
            },
            files={"pdf_file": ("doc.pdf", pdf_bytes, "application/pdf")},
        )
        assert r_bad_doc_id.status_code in (400, 422)


def test_full_positive_signing_flow_e2e(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings=settings)
    original_pdf = _make_pdf_bytes(title="Contract Draft", pages=2)
    expected_original_sha = hashlib.sha256(original_pdf).hexdigest()
    signer_email = "ivan@example.com"

    with TestClient(app) as client:
        init_resp = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-2026-0042",
                "signer_name": "Иванов Иван Иванович",
                "signer_contact": signer_email,
            },
            files={"pdf_file": ("Договор.pdf", original_pdf, "application/pdf")},
        )
        assert init_resp.status_code == 200
        init_data = init_resp.json()
        session_id = init_data["session_id"]
        otp_code = init_data["otp_code_for_delivery"]

        assert init_data["status"] == "pending"
        assert init_data["original_sha256"] == expected_original_sha
        assert len(otp_code) == 6 and otp_code.isdigit()

        with closing(sqlite3.connect(str(settings.resolved_db_path))) as conn:
            row = conn.execute(
                "SELECT otp_hmac FROM signing_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            assert row is not None
            assert row[0] != otp_code
            assert len(row[0]) == 64

        st_pending = client.get(f"/sign/status/{session_id}", headers=API_HEADERS)
        assert st_pending.status_code == 200
        pending_data = st_pending.json()
        assert pending_data["status"] == "pending"
        assert pending_data["signer_contact_masked"] == "iv***@example.com"
        assert "otp_hmac" not in pending_data
        assert "otp_code" not in pending_data
        assert st_pending.headers.get("Cache-Control") == "no-store"

        confirm_resp = client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": session_id,
                "otp_code": otp_code,
                "explicit_consent": True,
                "personal_data_consent": True,
            },
        )
        assert confirm_resp.status_code == 200
        confirm_data = confirm_resp.json()
        assert confirm_data["status"] == "signed"
        assert confirm_data["original_sha256"] == expected_original_sha
        assert len(confirm_data["signed_sha256"]) == 64

        st_signed = client.get(f"/sign/status/{session_id}", headers=API_HEADERS)
        assert st_signed.status_code == 200
        assert st_signed.json()["status"] == "signed"
        assert st_signed.json()["signed_sha256"] == confirm_data["signed_sha256"]

        dl_resp = client.get(f"/sign/download/{session_id}", headers=API_HEADERS)
        assert dl_resp.status_code == 200
        assert dl_resp.headers["content-type"].startswith("application/pdf")
        signed_pdf_bytes = dl_resp.content
        assert hashlib.sha256(signed_pdf_bytes).hexdigest() == confirm_data["signed_sha256"]

        reader = PdfReader(io.BytesIO(signed_pdf_bytes))
        assert len(reader.pages) == 3
        meta = reader.metadata
        assert meta is not None
        assert meta.get("/SignedBy") == "Иванов Иван Иванович"
        assert meta.get("/SignedAtUTC") == confirm_data["signed_at_utc"]
        assert meta.get("/SigningSessionID") == session_id
        assert meta.get("/OriginalSHA256") == expected_original_sha
        assert meta.get("/ConsentAccepted") == "true"

        verify_resp = client.post(
            "/sign/verify",
            headers=API_HEADERS,
            data={"session_id": session_id},
            files={"pdf_file": ("signed.pdf", signed_pdf_bytes, "application/pdf")},
        )
        assert verify_resp.status_code == 200
        assert verify_resp.json()["valid"] is True


def test_verify_detects_single_byte_tampering(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings=settings)
    original_pdf = _make_pdf_bytes()

    with TestClient(app) as client:
        init_data = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-TAMPER",
                "signer_name": "Петров Пётр",
                "signer_contact": "+79991234589",
            },
            files={"pdf_file": ("doc.pdf", original_pdf, "application/pdf")},
        ).json()
        session_id = init_data["session_id"]

        confirm_resp = client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": session_id,
                "otp_code": init_data["otp_code_for_delivery"],
                "explicit_consent": True,
                "personal_data_consent": True,
            },
        )
        assert confirm_resp.status_code == 200

        signed_bytes = bytearray(
            client.get(f"/sign/download/{session_id}", headers=API_HEADERS).content
        )
        signed_bytes[-1] ^= 0x01

        verify_resp = client.post(
            "/sign/verify",
            headers=API_HEADERS,
            data={"session_id": session_id},
            files={"pdf_file": ("tampered.pdf", bytes(signed_bytes), "application/pdf")},
        )
        assert verify_resp.status_code == 200
        assert verify_resp.json()["valid"] is False


def test_confirm_detects_original_file_tampering(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings=settings)
    original_pdf = _make_pdf_bytes()

    with TestClient(app) as client:
        init_data = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-ORIG-TAMPER",
                "signer_name": "Сидорова Анна",
                "signer_contact": "anna@example.com",
            },
            files={"pdf_file": ("orig.pdf", original_pdf, "application/pdf")},
        ).json()
        session_id = init_data["session_id"]

        original_path = settings.originals_dir / f"{session_id}_original.pdf"
        tampered = bytearray(original_path.read_bytes())
        tampered[-1] ^= 0xFF
        original_path.write_bytes(bytes(tampered))

        confirm_resp = client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": session_id,
                "otp_code": init_data["otp_code_for_delivery"],
                "explicit_consent": True,
                "personal_data_consent": True,
            },
        )
        assert confirm_resp.status_code == 500

        log_text = settings.resolved_audit_log_path.read_text(encoding="utf-8")
        assert "SIGN_INTEGRITY_ALERT" in log_text


def test_confirm_negative_scenarios(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path, otp_max_attempts=3)
    app = create_app(settings=settings)
    original_pdf = _make_pdf_bytes()

    with TestClient(app) as client:
        s1 = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-NEG-1",
                "signer_name": "Автор Первый",
                "signer_contact": "one@example.com",
            },
            files={"pdf_file": ("doc.pdf", original_pdf, "application/pdf")},
        ).json()
        r_no_explicit = client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": s1["session_id"],
                "otp_code": s1["otp_code_for_delivery"],
                "explicit_consent": False,
                "personal_data_consent": True,
            },
        )
        assert r_no_explicit.status_code == 400

        r_no_pd = client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": s1["session_id"],
                "otp_code": s1["otp_code_for_delivery"],
                "explicit_consent": True,
                "personal_data_consent": False,
            },
        )
        assert r_no_pd.status_code == 400

        wrong_otp = "000000" if s1["otp_code_for_delivery"] != "000000" else "999999"
        assert (
            client.post(
                "/sign/confirm",
                headers=API_HEADERS,
                json={
                    "session_id": s1["session_id"],
                    "otp_code": wrong_otp,
                    "explicit_consent": True,
                    "personal_data_consent": True,
                },
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/sign/confirm",
                headers=API_HEADERS,
                json={
                    "session_id": s1["session_id"],
                    "otp_code": wrong_otp,
                    "explicit_consent": True,
                    "personal_data_consent": True,
                },
            ).status_code
            == 400
        )
        r_blocked = client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": s1["session_id"],
                "otp_code": wrong_otp,
                "explicit_consent": True,
                "personal_data_consent": True,
            },
        )
        assert r_blocked.status_code == 403

        r_after_block = client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": s1["session_id"],
                "otp_code": s1["otp_code_for_delivery"],
                "explicit_consent": True,
                "personal_data_consent": True,
            },
        )
        assert r_after_block.status_code == 403

        s2 = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-NEG-2",
                "signer_name": "Автор Второй",
                "signer_contact": "two@example.com",
            },
            files={"pdf_file": ("doc.pdf", original_pdf, "application/pdf")},
        ).json()
        expired_iso = (
            (datetime.now(timezone.utc) - timedelta(seconds=10))
            .isoformat()
            .replace("+00:00", "Z")
        )
        with closing(sqlite3.connect(str(settings.resolved_db_path))) as conn:
            conn.execute(
                "UPDATE signing_sessions SET expires_at_utc = ? WHERE session_id = ?",
                (expired_iso, s2["session_id"]),
            )
            conn.commit()
        r_expired = client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": s2["session_id"],
                "otp_code": s2["otp_code_for_delivery"],
                "explicit_consent": True,
                "personal_data_consent": True,
            },
        )
        assert r_expired.status_code == 410

        s3 = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-NEG-3",
                "signer_name": "Автор Третий",
                "signer_contact": "three@example.com",
            },
            files={"pdf_file": ("doc.pdf", original_pdf, "application/pdf")},
        ).json()
        r_first = client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": s3["session_id"],
                "otp_code": s3["otp_code_for_delivery"],
                "explicit_consent": True,
                "personal_data_consent": True,
            },
        )
        assert r_first.status_code == 200
        r_second = client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": s3["session_id"],
                "otp_code": s3["otp_code_for_delivery"],
                "explicit_consent": True,
                "personal_data_consent": True,
            },
        )
        assert r_second.status_code == 409


def test_download_and_status_reject_path_traversal_and_non_uuid(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings=settings)

    with TestClient(app) as client:
        for bad_path in (
            "/sign/download/..%2F..%2Fconfig.py",
            "/sign/download/not-a-uuid",
            "/sign/status/not-a-uuid",
        ):
            resp = client.get(bad_path, headers=API_HEADERS)
            assert resp.status_code in (400, 404), f"Unexpected {resp.status_code} for {bad_path}"


def test_audit_log_integrity_masking_and_tamper_detection(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path)
    app = create_app(settings=settings)
    original_pdf = _make_pdf_bytes()
    email = "ivan@example.com"
    phone = "+79991234589"

    with TestClient(app) as client:
        s_email = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-AUD-1",
                "signer_name": "Иванов Иван",
                "signer_contact": email,
            },
            files={"pdf_file": ("doc1.pdf", original_pdf, "application/pdf")},
        ).json()
        s_phone = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-AUD-2",
                "signer_name": "Петров Пётр",
                "signer_contact": phone,
            },
            files={"pdf_file": ("doc2.pdf", original_pdf, "application/pdf")},
        ).json()
        client.post(
            "/sign/confirm",
            headers=API_HEADERS,
            json={
                "session_id": s_email["session_id"],
                "otp_code": s_email["otp_code_for_delivery"],
                "explicit_consent": True,
                "personal_data_consent": True,
            },
        )

        verify_ok = client.get("/audit/verify", headers=API_HEADERS)
        assert verify_ok.status_code == 200
        assert verify_ok.json()["chain_intact"] is True
        assert verify_ok.json()["records_checked"] >= 3

        raw_log = settings.resolved_audit_log_path.read_text(encoding="utf-8")
        assert email not in raw_log
        assert phone not in raw_log
        assert "Иванов Иван" not in raw_log
        assert s_email["otp_code_for_delivery"] not in raw_log
        assert s_phone["otp_code_for_delivery"] not in raw_log
        assert TEST_SIGNING_SECRET not in raw_log
        assert TEST_API_KEY not in raw_log
        assert "iv***@example.com" in raw_log
        assert "+7***89" in raw_log

        lines = raw_log.splitlines()
        first_record = json.loads(lines[0])
        first_record["details"]["document_id"] = "TAMPERED-DOC-ID"
        lines[0] = json.dumps(first_record, ensure_ascii=False)
        settings.resolved_audit_log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        verify_bad = client.get("/audit/verify", headers=API_HEADERS)
        assert verify_bad.status_code == 200
        assert verify_bad.json()["chain_intact"] is False
        assert verify_bad.json()["broken_at_line"] == 1


def test_bitrix24_provider_stub_returns_501(tmp_path: Path) -> None:
    settings = _build_settings(tmp_path, signing_provider="bitrix24_sign")
    app = create_app(settings=settings)
    pdf_bytes = _make_pdf_bytes()

    with TestClient(app) as client:
        assert client.get("/health").json()["signing_provider"] == "bitrix24_sign"
        resp = client.post(
            "/sign/init",
            headers=API_HEADERS,
            data={
                "document_id": "DOC-B24",
                "signer_name": "Тестов Тест",
                "signer_contact": "test@example.com",
            },
            files={"pdf_file": ("doc.pdf", pdf_bytes, "application/pdf")},
        )
        assert resp.status_code == 501
