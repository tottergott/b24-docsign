from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile

from app.config import get_settings
from app.models import ApplicationCreate, ApplicationStatus, SigningWebhook, SubmissionStatus
from app.service import IntegrationService
from app.store import SubmissionStore


settings = get_settings()
store = SubmissionStore()
service = IntegrationService(settings, store)

app = FastAPI(title=settings.app_name)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/submissions", response_model=SubmissionStatus)
async def create_submission(payload: ApplicationCreate) -> SubmissionStatus:
    return await service.submit(payload)


@app.post("/api/submissions/{submission_id}/files")
async def upload_submission_files(
    submission_id: str,
    files: list[UploadFile] = File(...),
) -> dict[str, int | str | list[str]]:
    state = await store.get(submission_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Submission not found")
    if state.bitrix_entity_id is None:
        raise HTTPException(status_code=409, detail="Bitrix24 entity is not created")

    uploaded: list[str] = []
    for upload in files:
        content = await upload.read()
        if not content:
            continue
        from base64 import b64encode

        result = await service.bitrix.call(
            "disk.folder.uploadfile",
            {
                "id": settings.bitrix_disk_folder_id or 0,
                "fileName": upload.filename,
                "fileContent": b64encode(content).decode("ascii"),
            },
        )
        uploaded.append(upload.filename or "unnamed")

        if settings.bitrix_upload_to_timeline:
            await service.bitrix.add_timeline_comment(
                settings.bitrix_entity,
                state.bitrix_entity_id,
                f"Получен файл: {upload.filename}",
            )

    return {"submission_id": submission_id, "entity_id": state.bitrix_entity_id, "uploaded": uploaded}


@app.post("/api/submissions/{submission_id}/generate")
async def generate_documents(submission_id: str, background_tasks: BackgroundTasks) -> SubmissionStatus:
    state = await store.get(submission_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Submission not found")
    background_tasks.add_task(
        service.set_status,
        submission_id,
        ApplicationStatus.generating,
    )
    return state


@app.post("/api/submissions/{submission_id}/status", response_model=SubmissionStatus)
async def change_status(
    submission_id: str,
    status: ApplicationStatus,
    message: str | None = None,
) -> SubmissionStatus:
    return await service.set_status(submission_id, status, message)


@app.post("/api/signing/webhook", response_model=SubmissionStatus)
async def signing_webhook(payload: SigningWebhook) -> SubmissionStatus:
    status = ApplicationStatus.signed
    if payload.event in {"completed", "signed"}:
        status = ApplicationStatus.signed
    elif payload.event in {"ready", "awaiting_signature"}:
        status = ApplicationStatus.awaiting_signature
    elif payload.event in {"error", "failed"}:
        status = ApplicationStatus.error

    state = await service.set_status(payload.submission_id, status, payload.message)
    if payload.signed_documents:
        state.signed_document_urls = payload.signed_documents
        await store.set(state)
    return state


@app.get("/api/submissions/{submission_id}", response_model=SubmissionStatus)
async def get_submission(submission_id: str) -> SubmissionStatus:
    state = await store.get(submission_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Submission not found")
    return state
