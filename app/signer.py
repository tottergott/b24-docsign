from __future__ import annotations

import hashlib
import hmac
import io
import os
import secrets
import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from fastapi import HTTPException, status
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

from app.audit import AuditEvent, AuditLogger, mask_contact, mask_name
from app.config import MODULE_ROOT, Settings
from app.database import SigningDatabase
from app.schemas import (
    SignConfirmRequest,
    SignConfirmResponse,
    SignInitResponse,
    SignStatusResponse,
    SignVerifyResponse,
    validate_document_id,
    validate_signer_contact,
    validate_signer_name,
    validate_uuid_str,
)
from app.validator import FileValidationError, validate_file_bytes

BRAND_PRIMARY = "#02989E"
BRAND_HEADER_TEXT = "#FFFFFF"
BRAND_DARK = "#16575D"
BRAND_DECOR = "#00C4BB"
BRAND_INFO_BG = "#F5F5EF"
BRAND_TEXT = "#222222"
BRAND_MUTED = "#545454"
BRAND_ALERT = "#FF5757"

_FONT_REGULAR_CANDIDATES: tuple[Path, ...] = (
    MODULE_ROOT / "fonts" / "DejaVuSans.ttf",
    Path(r"C:\Windows\Fonts\arial.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
)

_FONT_BOLD_CANDIDATES: tuple[Path, ...] = (
    MODULE_ROOT / "fonts" / "DejaVuSans-Bold.ttf",
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
)

_REGISTERED_FONTS: tuple[str, str] | None = None


def _resolve_fonts() -> tuple[str, str]:
    global _REGISTERED_FONTS
    if _REGISTERED_FONTS is not None:
        return _REGISTERED_FONTS

    regular_path = next((p for p in _FONT_REGULAR_CANDIDATES if p.is_file()), None)
    bold_path = next((p for p in _FONT_BOLD_CANDIDATES if p.is_file()), None)

    if regular_path is None:
        _REGISTERED_FONTS = ("Helvetica", "Helvetica-Bold")
        return _REGISTERED_FONTS

    regular_name = "DocsignBrandRegular"
    if regular_name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(regular_name, str(regular_path)))

    if bold_path is not None:
        bold_name = "DocsignBrandBold"
        if bold_name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(bold_name, str(bold_path)))
    else:
        bold_name = regular_name

    _REGISTERED_FONTS = (regular_name, bold_name)
    return _REGISTERED_FONTS


def _parse_utc_iso(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.{secrets.token_hex(6)}.tmp")
    try:
        with tmp_path.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _build_signing_sheet_pdf(
    *,
    session_id: str,
    document_id: str,
    signer_name: str,
    signer_contact: str,
    original_sha256: str,
    signed_at_utc: str,
    signer_ip: str,
) -> bytes:
    font_regular, font_bold = _resolve_fonts()
    page_width, page_height = A4
    margin_x = 18 * mm
    content_width = page_width - 2 * margin_x

    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    c.setTitle("Лист электронного подписания документа (ПЭП)")

    header_height = 32 * mm
    header_y = page_height - header_height
    c.setFillColor(colors.HexColor(BRAND_PRIMARY))
    c.rect(0, header_y, page_width, header_height, stroke=0, fill=1)

    decor_height = 3.2 * mm
    c.setFillColor(colors.HexColor(BRAND_DECOR))
    c.rect(0, header_y - decor_height, page_width, decor_height, stroke=0, fill=1)

    c.setFillColor(colors.HexColor(BRAND_HEADER_TEXT))
    c.setFont(font_bold, 15)
    c.drawString(margin_x, page_height - 15 * mm, "ЛИСТ ЭЛЕКТРОННОГО ПОДПИСАНИЯ ДОКУМЕНТА (ПЭП)")
    c.setFont(font_regular, 9.5)
    c.drawString(
        margin_x,
        page_height - 23 * mm,
        "Система b24-docsign • Простая электронная подпись (подтверждение OTP и явного согласия)",
    )

    cursor_y = header_y - decor_height - 12 * mm
    badge_width = 72 * mm
    badge_height = 9 * mm
    c.setFillColor(colors.HexColor(BRAND_DECOR))
    c.roundRect(margin_x, cursor_y - badge_height, badge_width, badge_height, 2 * mm, stroke=0, fill=1)
    c.setFillColor(colors.HexColor(BRAND_DARK))
    c.setFont(font_bold, 9.5)
    c.drawString(margin_x + 4 * mm, cursor_y - 6.1 * mm, "СТАТУС: ДОКУМЕНТ ПОДПИСАН (ПЭП)")

    c.setFillColor(colors.HexColor(BRAND_MUTED))
    c.setFont(font_regular, 8.5)
    c.drawRightString(
        page_width - margin_x,
        cursor_y - 6 * mm,
        f"Дата формирования (UTC): {signed_at_utc}",
    )

    cursor_y -= badge_height + 10 * mm
    c.setFillColor(colors.HexColor(BRAND_DARK))
    c.setFont(font_bold, 12)
    c.drawString(margin_x, cursor_y, "Сведения о сессии подписания и подписанте")

    cursor_y -= 4 * mm
    label_style = ParagraphStyle(
        name="BrandLabel",
        fontName=font_bold,
        fontSize=9,
        leading=12,
        textColor=colors.HexColor(BRAND_DARK),
    )
    value_style = ParagraphStyle(
        name="BrandValue",
        fontName=font_regular,
        fontSize=9.2,
        leading=12.5,
        textColor=colors.HexColor(BRAND_TEXT),
        wordWrap="CJK",
    )
    hash_style = ParagraphStyle(
        name="BrandHash",
        fontName=font_regular,
        fontSize=8.0,
        leading=11,
        textColor=colors.HexColor(BRAND_TEXT),
        wordWrap="CJK",
    )
    alert_title_style = ParagraphStyle(
        name="BrandAlertTitle",
        fontName=font_bold,
        fontSize=9.5,
        leading=12.5,
        textColor=colors.HexColor(BRAND_ALERT),
    )
    alert_body_style = ParagraphStyle(
        name="BrandAlertBody",
        fontName=font_regular,
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor(BRAND_TEXT),
    )

    rows: list[tuple[str, str, ParagraphStyle]] = [
        ("ID сессии подписания", session_id, value_style),
        ("ID документа", document_id, value_style),
        ("ФИО подписанта", signer_name, value_style),
        ("Контакт подписанта", signer_contact, value_style),
        (
            "Способ подтверждения",
            "Одноразовый код (OTP, HMAC-SHA256) + явное согласие с условиями соглашения о ПЭП "
            "и согласие на обработку персональных данных",
            value_style,
        ),
        ("Дата и время подписания (UTC)", signed_at_utc, value_style),
        ("IP-адрес подписанта", signer_ip, value_style),
        ("SHA-256 исходной редакции", original_sha256, hash_style),
    ]

    pad_x = 6 * mm
    pad_y = 5 * mm
    row_gap = 4 * mm
    label_col_w = 56 * mm
    value_col_w = content_width - 2 * pad_x - label_col_w - 4 * mm

    prepared_rows: list[tuple[Paragraph, Paragraph, float]] = []
    total_rows_height = 0.0
    for label_text, value_text, style in rows:
        p_label = Paragraph(escape(label_text), label_style)
        p_value = Paragraph(escape(value_text), style)
        _, lh = p_label.wrap(label_col_w, page_height)
        _, vh = p_value.wrap(value_col_w, page_height)
        row_h = max(lh, vh)
        prepared_rows.append((p_label, p_value, row_h))
        total_rows_height += row_h + row_gap
    total_rows_height -= row_gap

    box_height = total_rows_height + 2 * pad_y
    box_bottom = cursor_y - box_height

    c.setFillColor(colors.HexColor(BRAND_INFO_BG))
    c.setStrokeColor(colors.HexColor(BRAND_DARK))
    c.setLineWidth(1.0)
    c.roundRect(margin_x, box_bottom, content_width, box_height, 2.5 * mm, stroke=1, fill=1)

    row_top = cursor_y - pad_y
    for idx, (p_label, p_value, row_h) in enumerate(prepared_rows):
        p_label.drawOn(c, margin_x + pad_x, row_top - row_h)
        p_value.drawOn(c, margin_x + pad_x + label_col_w + 4 * mm, row_top - row_h)
        row_top -= row_h
        if idx < len(prepared_rows) - 1:
            sep_y = row_top - row_gap / 2
            c.setStrokeColor(colors.HexColor(BRAND_DECOR))
            c.setLineWidth(0.45)
            c.line(margin_x + pad_x, sep_y, margin_x + content_width - pad_x, sep_y)
            row_top -= row_gap

    alert_top = box_bottom - 10 * mm
    alert_title = Paragraph("КОНТРОЛЬ ЦЕЛОСТНОСТИ И ЗАЩИТА ОТ ПОДДЕЛКИ", alert_title_style)
    alert_body = Paragraph(
        escape(
            "Контрольная сумма SHA-256 исходной редакции документа и итогового подписанного PDF "
            "зафиксирована в защищённом реестре сессий и неизменяемом журнале аудита "
            "(хэш-цепочка SHA-256). Любое изменение хотя бы одного байта документа приводит к "
            "несовпадению контрольной суммы при проверке подлинности."
        ),
        alert_body_style,
    )
    inner_alert_w = content_width - 14 * mm
    _, at_h = alert_title.wrap(inner_alert_w, page_height)
    _, ab_h = alert_body.wrap(inner_alert_w, page_height)
    alert_height = at_h + ab_h + 11 * mm
    alert_bottom = alert_top - alert_height

    c.setFillColor(colors.HexColor("#FFFFFF"))
    c.setStrokeColor(colors.HexColor(BRAND_ALERT))
    c.setLineWidth(1.2)
    c.roundRect(margin_x, alert_bottom, content_width, alert_height, 2 * mm, stroke=1, fill=1)

    c.setFillColor(colors.HexColor(BRAND_ALERT))
    c.rect(margin_x, alert_bottom + 1 * mm, 2.5 * mm, alert_height - 2 * mm, stroke=0, fill=1)

    alert_title.drawOn(c, margin_x + 7 * mm, alert_top - 4.5 * mm - at_h)
    alert_body.drawOn(c, margin_x + 7 * mm, alert_top - 6.5 * mm - at_h - ab_h)

    footer_y = 24 * mm
    c.setStrokeColor(colors.HexColor(BRAND_DARK))
    c.setLineWidth(0.5)
    c.line(margin_x, footer_y + 6 * mm, page_width - margin_x, footer_y + 6 * mm)

    c.setFillColor(colors.HexColor(BRAND_MUTED))
    c.setFont(font_regular, 7.8)
    c.drawString(
        margin_x,
        footer_y + 1.5 * mm,
        "Правовое основание: простая электронная подпись (ст. 6 и ст. 9 Федерального закона № 63-ФЗ).",
    )
    c.drawString(
        margin_x,
        footer_y - 3 * mm,
        "Итоговая формулировка соглашения об использовании ПЭП подлежит согласованию с заказчиком / юристом.",
    )
    c.drawString(
        margin_x,
        footer_y - 7.5 * mm,
        "Обработка персональных данных и формирование листа подписания выполнены локально в контуре сервиса.",
    )

    c.showPage()
    c.save()
    return buffer.getvalue()


def _merge_pdf_with_signing_sheet(
    *,
    original_bytes: bytes,
    signing_sheet_bytes: bytes,
    signer_name: str,
    signed_at_utc: str,
    session_id: str,
    original_sha256: str,
) -> bytes:
    original_reader = PdfReader(io.BytesIO(original_bytes))
    sheet_reader = PdfReader(io.BytesIO(signing_sheet_bytes))

    writer = PdfWriter()
    for page in original_reader.pages:
        writer.add_page(page)
    for page in sheet_reader.pages:
        writer.add_page(page)

    writer.add_metadata(
        {
            "/SignedBy": signer_name,
            "/SignedAtUTC": signed_at_utc,
            "/SigningSessionID": session_id,
            "/OriginalSHA256": original_sha256,
            "/ConsentAccepted": "true",
            "/Producer": "b24-docsign signing-security (OTP PEP)",
        }
    )

    out_buffer = io.BytesIO()
    writer.write(out_buffer)
    return out_buffer.getvalue()


def _ensure_uuid(session_id: str) -> str:
    try:
        return validate_uuid_str(session_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


class BaseSigningProvider(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str:
        ...

    @abstractmethod
    def init_signing(
        self,
        *,
        document_id: str,
        signer_name: str,
        signer_contact: str,
        original_filename: str,
        pdf_bytes: bytes,
        actor_ip: str,
    ) -> SignInitResponse:
        ...

    @abstractmethod
    def confirm_signing(
        self, request: SignConfirmRequest, *, actor_ip: str
    ) -> SignConfirmResponse:
        ...

    @abstractmethod
    def get_status(self, session_id: str) -> SignStatusResponse:
        ...

    @abstractmethod
    def get_signed_file_path(self, session_id: str) -> Path:
        ...

    @abstractmethod
    def verify_signed_document(
        self, *, session_id: str, pdf_bytes: bytes, actor_ip: str
    ) -> SignVerifyResponse:
        ...


class OtpPepSigningProvider(BaseSigningProvider):
    def __init__(
        self, settings: Settings, db: SigningDatabase, audit: AuditLogger
    ) -> None:
        self._settings = settings
        self._db = db
        self._audit = audit

    @property
    def provider_name(self) -> str:
        return "otp_pep"

    def _compute_otp_hmac(self, session_id: str, otp_code: str) -> str:
        message = f"{session_id}:{otp_code}".encode("utf-8")
        key = self._settings.signing_secret_key.encode("utf-8")
        return hmac.new(key, message, hashlib.sha256).hexdigest()

    def _validate_pdf_strict(self, filename: str | None, pdf_bytes: bytes) -> str:
        try:
            validation = validate_file_bytes(filename, pdf_bytes, self._settings)
        except FileValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.detail,
            ) from exc

        if validation.extension != ".pdf":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Для подписания принимаются только файлы в формате PDF.",
            )

        try:
            reader = PdfReader(io.BytesIO(pdf_bytes))
            if reader.is_encrypted:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Зашифрованные PDF-файлы не поддерживаются для подписания.",
                )
            if len(reader.pages) < 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="PDF-документ не содержит ни одной страницы.",
                )
        except HTTPException:
            raise
        except (PdfReadError, ValueError, KeyError, OSError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Не удалось разобрать PDF-файл: документ повреждён.",
            ) from exc

        return validation.safe_filename

    def init_signing(
        self,
        *,
        document_id: str,
        signer_name: str,
        signer_contact: str,
        original_filename: str,
        pdf_bytes: bytes,
        actor_ip: str,
    ) -> SignInitResponse:
        try:
            clean_doc_id = validate_document_id(document_id)
            clean_name = validate_signer_name(signer_name)
            clean_contact = validate_signer_contact(signer_contact)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        safe_filename = self._validate_pdf_strict(original_filename, pdf_bytes)

        session_id = str(uuid.uuid4())
        original_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
        original_path = self._settings.originals_dir / f"{session_id}_original.pdf"
        _atomic_write_bytes(original_path, pdf_bytes)

        otp_code = f"{secrets.randbelow(1_000_000):06d}"
        otp_hmac = self._compute_otp_hmac(session_id, otp_code)

        now_dt = datetime.now(timezone.utc)
        expires_dt = now_dt + timedelta(seconds=self._settings.otp_ttl_seconds)
        created_at_utc = _format_utc_iso(now_dt)
        expires_at_utc = _format_utc_iso(expires_dt)

        self._db.create_session(
            session_id=session_id,
            document_id=clean_doc_id,
            provider=self.provider_name,
            signer_name=clean_name,
            signer_contact=clean_contact,
            original_filename=safe_filename,
            original_path=str(original_path.resolve()),
            original_sha256=original_sha256,
            otp_hmac=otp_hmac,
            max_attempts=self._settings.otp_max_attempts,
            created_at_utc=created_at_utc,
            expires_at_utc=expires_at_utc,
            signer_ip=actor_ip,
        )

        self._audit.log(
            AuditEvent.SIGN_SESSION_CREATED,
            session_id=session_id,
            actor_ip=actor_ip,
            details={
                "document_id": clean_doc_id,
                "provider": self.provider_name,
                "signer_name_masked": mask_name(clean_name),
                "signer_contact_masked": mask_contact(clean_contact),
                "original_filename": safe_filename,
                "original_sha256": original_sha256,
                "expires_at_utc": expires_at_utc,
            },
        )

        return SignInitResponse(
            session_id=session_id,
            document_id=clean_doc_id,
            status="pending",
            original_sha256=original_sha256,
            expires_at_utc=expires_at_utc,
            otp_code_for_delivery=otp_code,
        )

    def confirm_signing(
        self, request: SignConfirmRequest, *, actor_ip: str
    ) -> SignConfirmResponse:
        if not request.explicit_consent or not request.personal_data_consent:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Для подписания необходимы оба явных согласия: "
                    "explicit_consent=true и personal_data_consent=true."
                ),
            )

        session_id = request.session_id
        pending_audit_events: list[tuple[AuditEvent, dict[str, Any]]] = []
        error_to_raise: HTTPException | None = None
        result: SignConfirmResponse | None = None

        with self._db.immediate_transaction() as conn:
            row = conn.execute(
                "SELECT * FROM signing_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Сессия подписания не найдена.",
                )

            session = dict(row)
            current_status = session["status"]
            if current_status == "signed":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Документ по данной сессии уже подписан.",
                )
            if current_status == "blocked":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Сессия заблокирована из-за превышения лимита попыток OTP.",
                )
            if current_status == "expired":
                raise HTTPException(
                    status_code=status.HTTP_410_GONE,
                    detail="Срок действия одноразового кода истёк.",
                )

            now_dt = datetime.now(timezone.utc)
            expires_dt = _parse_utc_iso(session["expires_at_utc"])
            if now_dt > expires_dt:
                conn.execute(
                    "UPDATE signing_sessions SET status = 'expired' WHERE session_id = ?",
                    (session_id,),
                )
                pending_audit_events.append(
                    (
                        AuditEvent.SIGN_EXPIRED,
                        {
                            "document_id": session["document_id"],
                            "expires_at_utc": session["expires_at_utc"],
                        },
                    )
                )
                error_to_raise = HTTPException(
                    status_code=status.HTTP_410_GONE,
                    detail="Срок действия одноразового кода истёк.",
                )
            elif session["attempts"] >= session["max_attempts"]:
                conn.execute(
                    "UPDATE signing_sessions SET status = 'blocked' WHERE session_id = ?",
                    (session_id,),
                )
                pending_audit_events.append(
                    (
                        AuditEvent.SIGN_BLOCKED,
                        {
                            "document_id": session["document_id"],
                            "attempts": session["attempts"],
                            "max_attempts": session["max_attempts"],
                        },
                    )
                )
                error_to_raise = HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Сессия заблокирована из-за превышения лимита попыток OTP.",
                )
            else:
                expected_hmac = session["otp_hmac"]
                candidate_hmac = self._compute_otp_hmac(session_id, request.otp_code)
                if not hmac.compare_digest(candidate_hmac, expected_hmac):
                    new_attempts = int(session["attempts"]) + 1
                    is_blocked = new_attempts >= int(session["max_attempts"])
                    new_status = "blocked" if is_blocked else "pending"
                    conn.execute(
                        """
                        UPDATE signing_sessions
                        SET attempts = ?, status = ?
                        WHERE session_id = ?
                        """,
                        (new_attempts, new_status, session_id),
                    )
                    pending_audit_events.append(
                        (
                            AuditEvent.SIGN_BAD_OTP,
                            {
                                "document_id": session["document_id"],
                                "attempts": new_attempts,
                                "max_attempts": session["max_attempts"],
                            },
                        )
                    )
                    if is_blocked:
                        pending_audit_events.append(
                            (
                                AuditEvent.SIGN_BLOCKED,
                                {
                                    "document_id": session["document_id"],
                                    "attempts": new_attempts,
                                    "max_attempts": session["max_attempts"],
                                },
                            )
                        )
                        error_to_raise = HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail="Неверный код подтверждения. Лимит попыток исчерпан, сессия заблокирована.",
                        )
                    else:
                        remaining = int(session["max_attempts"]) - new_attempts
                        error_to_raise = HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Неверный код подтверждения. Осталось попыток: {remaining}.",
                        )
                else:
                    originals_root = self._settings.originals_dir.resolve()
                    original_path = Path(session["original_path"]).resolve()
                    if (
                        not original_path.is_relative_to(originals_root)
                        or not original_path.is_file()
                    ):
                        pending_audit_events.append(
                            (
                                AuditEvent.SIGN_INTEGRITY_ALERT,
                                {
                                    "document_id": session["document_id"],
                                    "reason": "original_file_missing_or_invalid_path",
                                },
                            )
                        )
                        error_to_raise = HTTPException(
                            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail="Нарушение целостности: исходный файл документа недоступен.",
                        )
                    else:
                        original_bytes = original_path.read_bytes()
                        recomputed_sha256 = hashlib.sha256(original_bytes).hexdigest()
                        if not hmac.compare_digest(
                            recomputed_sha256, session["original_sha256"]
                        ):
                            pending_audit_events.append(
                                (
                                    AuditEvent.SIGN_INTEGRITY_ALERT,
                                    {
                                        "document_id": session["document_id"],
                                        "reason": "original_sha256_mismatch",
                                        "expected_sha256": session["original_sha256"],
                                        "actual_sha256": recomputed_sha256,
                                    },
                                )
                            )
                            error_to_raise = HTTPException(
                                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail=(
                                    "Обнаружено нарушение целостности исходного документа "
                                    "(несовпадение SHA-256). Подписание остановлено."
                                ),
                            )
                        else:
                            signed_at_utc = _format_utc_iso(now_dt)
                            sheet_bytes = _build_signing_sheet_pdf(
                                session_id=session_id,
                                document_id=session["document_id"],
                                signer_name=session["signer_name"],
                                signer_contact=session["signer_contact"],
                                original_sha256=session["original_sha256"],
                                signed_at_utc=signed_at_utc,
                                signer_ip=actor_ip,
                            )
                            signed_bytes = _merge_pdf_with_signing_sheet(
                                original_bytes=original_bytes,
                                signing_sheet_bytes=sheet_bytes,
                                signer_name=session["signer_name"],
                                signed_at_utc=signed_at_utc,
                                session_id=session_id,
                                original_sha256=session["original_sha256"],
                            )
                            signed_sha256 = hashlib.sha256(signed_bytes).hexdigest()
                            signed_path = (
                                self._settings.signed_dir / f"{session_id}_signed.pdf"
                            ).resolve()
                            _atomic_write_bytes(signed_path, signed_bytes)

                            conn.execute(
                                """
                                UPDATE signing_sessions
                                SET status = 'signed',
                                    signed_path = ?,
                                    signed_sha256 = ?,
                                    signed_at_utc = ?,
                                    signer_ip = ?,
                                    explicit_consent = 1,
                                    personal_data_consent = 1
                                WHERE session_id = ?
                                """,
                                (
                                    str(signed_path),
                                    signed_sha256,
                                    signed_at_utc,
                                    actor_ip,
                                    session_id,
                                ),
                            )
                            pending_audit_events.append(
                                (
                                    AuditEvent.SIGN_COMPLETED,
                                    {
                                        "document_id": session["document_id"],
                                        "signer_contact_masked": mask_contact(
                                            session["signer_contact"]
                                        ),
                                        "original_sha256": session["original_sha256"],
                                        "signed_sha256": signed_sha256,
                                        "signed_at_utc": signed_at_utc,
                                    },
                                )
                            )
                            result = SignConfirmResponse(
                                session_id=session_id,
                                status="signed",
                                signed_at_utc=signed_at_utc,
                                original_sha256=session["original_sha256"],
                                signed_sha256=signed_sha256,
                            )

        for event, details in pending_audit_events:
            self._audit.log(
                event,
                session_id=session_id,
                actor_ip=actor_ip,
                details=details,
            )

        if error_to_raise is not None:
            raise error_to_raise
        assert result is not None
        return result

    def get_status(self, session_id: str) -> SignStatusResponse:
        clean_id = _ensure_uuid(session_id)
        session = self._db.get_session(clean_id)
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Сессия подписания не найдена.",
            )

        effective_status = session["status"]
        if effective_status == "pending":
            if datetime.now(timezone.utc) > _parse_utc_iso(session["expires_at_utc"]):
                effective_status = "expired"

        return SignStatusResponse(
            session_id=session["session_id"],
            document_id=session["document_id"],
            provider=session["provider"],
            status=effective_status,
            signer_contact_masked=mask_contact(session["signer_contact"]),
            original_sha256=session["original_sha256"],
            signed_sha256=session["signed_sha256"],
            created_at_utc=session["created_at_utc"],
            expires_at_utc=session["expires_at_utc"],
            signed_at_utc=session["signed_at_utc"],
            attempts=int(session["attempts"]),
            max_attempts=int(session["max_attempts"]),
        )

    def get_signed_file_path(self, session_id: str) -> Path:
        clean_id = _ensure_uuid(session_id)
        session = self._db.get_session(clean_id)
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Сессия подписания не найдена.",
            )
        if session["status"] != "signed" or not session["signed_path"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Подписанный документ ещё не сформирован.",
            )

        signed_root = self._settings.signed_dir.resolve()
        candidate = Path(session["signed_path"]).resolve()
        if not candidate.is_relative_to(signed_root):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Недопустимый путь к подписанному файлу.",
            )
        if not candidate.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Подписанный файл не найден на диске.",
            )
        return candidate

    def verify_signed_document(
        self, *, session_id: str, pdf_bytes: bytes, actor_ip: str
    ) -> SignVerifyResponse:
        clean_id = _ensure_uuid(session_id)
        if not pdf_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Передан пустой файл для проверки.",
            )
        if len(pdf_bytes) > self._settings.max_file_size_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Размер проверяемого файла превышает допустимый лимит.",
            )

        session = self._db.get_session(clean_id)
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Сессия подписания не найдена.",
            )

        actual_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
        expected_sha256: str | None = session["signed_sha256"]
        session_status = session["status"]

        if session_status != "signed" or not expected_sha256:
            valid = False
            detail = "Сессия не завершена подписанием — эталонная контрольная сумма отсутствует."
        elif hmac.compare_digest(actual_sha256, expected_sha256):
            valid = True
            detail = "Контрольная сумма SHA-256 совпадает. Целостность подписанного PDF подтверждена."
        else:
            valid = False
            detail = "Контрольная сумма SHA-256 не совпадает. Документ был изменён или не соответствует сессии."

        self._audit.log(
            AuditEvent.SIGN_VERIFY,
            session_id=clean_id,
            actor_ip=actor_ip,
            details={
                "document_id": session["document_id"],
                "valid": valid,
                "actual_sha256": actual_sha256,
                "expected_sha256": expected_sha256,
                "status": session_status,
            },
        )

        return SignVerifyResponse(
            session_id=clean_id,
            valid=valid,
            expected_sha256=expected_sha256,
            actual_sha256=actual_sha256,
            status=session_status,
            signed_at_utc=session["signed_at_utc"],
            detail=detail,
        )


class Bitrix24SignProvider(BaseSigningProvider):
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def provider_name(self) -> str:
        return "bitrix24_sign"

    def _not_implemented(self) -> None:
        raise NotImplementedError(
            "Провайдер bitrix24_sign зарезервирован для коммерческого тарифа Битрикс24 "
            "с поддержкой штатной «Битрикс24 Подписи» и REST API. "
            "Для текущей архитектуры установите SIGNING_PROVIDER=otp_pep."
        )

    def init_signing(
        self,
        *,
        document_id: str,
        signer_name: str,
        signer_contact: str,
        original_filename: str,
        pdf_bytes: bytes,
        actor_ip: str,
    ) -> SignInitResponse:
        self._not_implemented()
        raise AssertionError("unreachable")

    def confirm_signing(
        self, request: SignConfirmRequest, *, actor_ip: str
    ) -> SignConfirmResponse:
        self._not_implemented()
        raise AssertionError("unreachable")

    def get_status(self, session_id: str) -> SignStatusResponse:
        self._not_implemented()
        raise AssertionError("unreachable")

    def get_signed_file_path(self, session_id: str) -> Path:
        self._not_implemented()
        raise AssertionError("unreachable")

    def verify_signed_document(
        self, *, session_id: str, pdf_bytes: bytes, actor_ip: str
    ) -> SignVerifyResponse:
        self._not_implemented()
        raise AssertionError("unreachable")


def create_signing_provider(
    settings: Settings, db: SigningDatabase, audit: AuditLogger
) -> BaseSigningProvider:
    if settings.signing_provider == "otp_pep":
        return OtpPepSigningProvider(settings=settings, db=db, audit=audit)
    if settings.signing_provider == "bitrix24_sign":
        return Bitrix24SignProvider(settings=settings)
    raise ValueError(f"Неподдерживаемый провайдер подписания: {settings.signing_provider}")
