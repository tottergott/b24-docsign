from __future__ import annotations

import hmac
import ipaddress
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.security import APIKeyHeader

from app.audit import AuditEvent, AuditLogger
from app.config import Settings, load_settings
from app.database import SigningDatabase
from app.schemas import (
    AuditVerifyResponse,
    FileValidationResponse,
    HealthResponse,
    SignConfirmRequest,
    SignConfirmResponse,
    SignInitResponse,
    SignStatusResponse,
    SignVerifyResponse,
)
from app.signer import BaseSigningProvider, create_signing_provider
from app.validator import FileValidationError, read_upload_bounded, validate_file_bytes

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def _extract_client_ip(request: Request, trust_proxy_headers: bool) -> str:
    if trust_proxy_headers:
        forwarded_for = request.headers.get("X-Forwarded-For", "")
        if forwarded_for:
            first_ip = forwarded_for.split(",", 1)[0].strip()
            try:
                return str(ipaddress.ip_address(first_ip))
            except ValueError:
                pass
        real_ip = request.headers.get("X-Real-IP", "").strip()
        if real_ip:
            try:
                return str(ipaddress.ip_address(real_ip))
            except ValueError:
                pass
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings


def _get_audit(request: Request) -> AuditLogger:
    return request.app.state.audit


def _get_provider(request: Request) -> BaseSigningProvider:
    return request.app.state.provider


def require_api_key(
    request: Request,
    api_key: str | None = Depends(_api_key_header),
) -> None:
    expected: str = request.app.state.settings.internal_api_key
    if not api_key or not hmac.compare_digest(api_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Недействительный или отсутствующий ключ API (X-API-Key).",
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        active_settings = settings if settings is not None else load_settings()
        active_settings.originals_dir.mkdir(parents=True, exist_ok=True)
        active_settings.signed_dir.mkdir(parents=True, exist_ok=True)

        db = SigningDatabase(active_settings.resolved_db_path)
        db.init_db()

        audit = AuditLogger(active_settings.resolved_audit_log_path)
        audit.ensure_storage()

        provider = create_signing_provider(active_settings, db, audit)

        app.state.settings = active_settings
        app.state.db = db
        app.state.audit = audit
        app.state.provider = provider
        yield

    app = FastAPI(
        title="b24-docsign — signing-security",
        version="1.0.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def add_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith(("/sign", "/audit")):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(NotImplementedError)
    async def handle_not_implemented(
        request: Request, exc: NotImplementedError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            content={"detail": str(exc)},
        )

    @app.get(
        "/health",
        response_model=HealthResponse,
        tags=["Система"],
    )
    async def health(active_settings: Settings = Depends(_get_settings)) -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=active_settings.service_name,
            signing_provider=active_settings.signing_provider,
        )

    @app.post(
        "/validate-file",
        response_model=FileValidationResponse,
        tags=["Валидация файлов"],
        dependencies=[Depends(require_api_key)],
    )
    async def validate_file(
        request: Request,
        file: UploadFile = File(...),
        active_settings: Settings = Depends(_get_settings),
        audit: AuditLogger = Depends(_get_audit),
    ) -> FileValidationResponse:
        actor_ip = _extract_client_ip(request, active_settings.trust_proxy_headers)
        raw_filename = file.filename
        try:
            data = await read_upload_bounded(file, active_settings.max_file_size_bytes)
            result = validate_file_bytes(raw_filename, data, active_settings)
        except FileValidationError as exc:
            audit.log(
                AuditEvent.FILE_VALIDATION,
                actor_ip=actor_ip,
                details={
                    "valid": False,
                    "reason_code": exc.reason_code,
                    "detail": exc.detail,
                },
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.detail,
            ) from exc
        finally:
            await file.close()

        audit.log(
            AuditEvent.FILE_VALIDATION,
            actor_ip=actor_ip,
            details={
                "valid": True,
                "safe_filename": result.safe_filename,
                "extension": result.extension,
                "size_bytes": result.size_bytes,
                "sha256": result.sha256,
            },
        )
        return result

    @app.post(
        "/sign/init",
        response_model=SignInitResponse,
        tags=["Подписание (ПЭП)"],
        dependencies=[Depends(require_api_key)],
    )
    async def sign_init(
        request: Request,
        document_id: str = Form(...),
        signer_name: str = Form(...),
        signer_contact: str = Form(...),
        pdf_file: UploadFile = File(...),
        active_settings: Settings = Depends(_get_settings),
        provider: BaseSigningProvider = Depends(_get_provider),
    ) -> SignInitResponse:
        actor_ip = _extract_client_ip(request, active_settings.trust_proxy_headers)
        try:
            pdf_bytes = await read_upload_bounded(
                pdf_file, active_settings.max_file_size_bytes
            )
        except FileValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.detail,
            ) from exc
        finally:
            await pdf_file.close()

        return provider.init_signing(
            document_id=document_id,
            signer_name=signer_name,
            signer_contact=signer_contact,
            original_filename=pdf_file.filename or "",
            pdf_bytes=pdf_bytes,
            actor_ip=actor_ip,
        )

    @app.post(
        "/sign/confirm",
        response_model=SignConfirmResponse,
        tags=["Подписание (ПЭП)"],
        dependencies=[Depends(require_api_key)],
    )
    async def sign_confirm(
        request: Request,
        payload: SignConfirmRequest,
        active_settings: Settings = Depends(_get_settings),
        provider: BaseSigningProvider = Depends(_get_provider),
    ) -> SignConfirmResponse:
        actor_ip = _extract_client_ip(request, active_settings.trust_proxy_headers)
        return provider.confirm_signing(payload, actor_ip=actor_ip)

    @app.get(
        "/sign/status/{session_id}",
        response_model=SignStatusResponse,
        tags=["Подписание (ПЭП)"],
        dependencies=[Depends(require_api_key)],
    )
    async def sign_status(
        session_id: str,
        provider: BaseSigningProvider = Depends(_get_provider),
    ) -> SignStatusResponse:
        return provider.get_status(session_id)

    @app.get(
        "/sign/download/{session_id}",
        tags=["Подписание (ПЭП)"],
        dependencies=[Depends(require_api_key)],
    )
    async def sign_download(
        session_id: str,
        provider: BaseSigningProvider = Depends(_get_provider),
    ) -> FileResponse:
        signed_path = provider.get_signed_file_path(session_id)
        return FileResponse(
            path=str(signed_path),
            media_type="application/pdf",
            filename=signed_path.name,
        )

    @app.post(
        "/sign/verify",
        response_model=SignVerifyResponse,
        tags=["Подписание (ПЭП)"],
        dependencies=[Depends(require_api_key)],
    )
    async def sign_verify(
        request: Request,
        session_id: str = Form(...),
        pdf_file: UploadFile = File(...),
        active_settings: Settings = Depends(_get_settings),
        provider: BaseSigningProvider = Depends(_get_provider),
    ) -> SignVerifyResponse:
        actor_ip = _extract_client_ip(request, active_settings.trust_proxy_headers)
        try:
            pdf_bytes = await read_upload_bounded(
                pdf_file, active_settings.max_file_size_bytes
            )
        except FileValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.detail,
            ) from exc
        finally:
            await pdf_file.close()

        return provider.verify_signed_document(
            session_id=session_id,
            pdf_bytes=pdf_bytes,
            actor_ip=actor_ip,
        )

    @app.get(
        "/audit/verify",
        response_model=AuditVerifyResponse,
        tags=["Аудит и ИБ"],
        dependencies=[Depends(require_api_key)],
    )
    async def audit_verify(
        audit: AuditLogger = Depends(_get_audit),
    ) -> AuditVerifyResponse:
        return audit.verify_chain()

    return app


app = create_app()
