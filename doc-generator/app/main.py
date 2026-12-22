from datetime import datetime
from pathlib import Path
import hashlib
import json
import re
import uuid

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse

from app.config import Settings, load_settings
from app.registry import TemplateRegistry
from app.renderer import DocumentRenderer, format_size, sha256_file
from app.schemas import (
    GeneratedDocument,
    GenerateRequest,
    GenerateResponse,
    MaterialEntry,
    MaterialInput,
    TemplateMeta,
)

DOC_ID_RE = re.compile(r"^[a-f0-9]{32}$")


def build_materials(files: list[MaterialInput]) -> list[MaterialEntry]:
    result = []
    for idx, item in enumerate(files, start=1):
        ext = Path(item.name).suffix.lower() or "-"
        result.append(
            MaterialEntry(
                index=idx,
                name=Path(item.name).name,
                extension=ext,
                size_bytes=item.size_bytes,
                size_human=format_size(item.size_bytes),
                sha256=item.sha256,
            )
        )
    return result


def build_url(request: Request, base_url: str, path: str) -> str:
    prefix = base_url or str(request.base_url).rstrip("/")
    return f"{prefix}{path}"


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or load_settings()
    registry = TemplateRegistry(cfg.templates_dir)
    renderer = DocumentRenderer(cfg.libreoffice_bin, cfg.font_path)
    cfg.output_dir.mkdir(parents=True, exist_ok=True)

    app = FastAPI(title="b24-docsign Document Generator", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def resolve_pdf(doc_id: str) -> Path:
        if not DOC_ID_RE.match(doc_id):
            raise HTTPException(status_code=400, detail="Некорректный идентификатор документа")
        pdf_path = (cfg.output_dir / f"{doc_id}.pdf").resolve()
        if not pdf_path.is_relative_to(cfg.output_dir.resolve()) or not pdf_path.exists():
            raise HTTPException(status_code=404, detail="Документ не найден")
        return pdf_path

    def generate_package(payload: GenerateRequest, request: Request) -> GenerateResponse:
        now = datetime.now().astimezone()
        bundle_id = uuid.uuid4().hex
        materials = build_materials(payload.files)
        base_context = {
            "fullName": payload.fullName,
            "email": payload.email,
            "phone": payload.phone or "-",
            "projectTitle": payload.projectTitle,
            "projectDescription": payload.projectDescription or "-",
            "generatedAt": now.strftime("%d.%m.%Y %H:%M"),
            "generatedDate": now.strftime("%d.%m.%Y"),
            "bundleId": bundle_id[:8].upper(),
            "files": [m.model_dump() for m in materials],
            "filesCount": len(materials),
            **payload.extra,
        }

        generated_docs: list[GeneratedDocument] = []
        generated_paths: list[Path] = []

        for tpl_id in payload.documents:
            meta = registry.get(tpl_id)
            tpl_path = registry.get_file_path(tpl_id)
            if not meta or not tpl_path:
                raise HTTPException(status_code=404, detail=f"Шаблон '{tpl_id}' не найден")

            doc_id = uuid.uuid4().hex
            pdf_path = cfg.output_dir / f"{doc_id}.pdf"
            context = {
                **base_context,
                "documentTitle": meta.title,
                "documentNumber": doc_id[:8].upper(),
                "templateVersion": meta.version,
            }
            renderer.render_docx_to_pdf(tpl_path, context, pdf_path)
            generated_paths.append(pdf_path)
            generated_docs.append(
                GeneratedDocument(
                    id=doc_id,
                    template_id=meta.id,
                    title=meta.title,
                    url=build_url(request, cfg.base_url, f"/api/documents/{doc_id}/preview"),
                    download_url=build_url(request, cfg.base_url, f"/api/documents/{doc_id}/download"),
                    sha256=sha256_file(pdf_path),
                )
            )

        bundle_path = cfg.output_dir / f"{bundle_id}.pdf"
        renderer.merge_pdfs(generated_paths, bundle_path)
        bundle_doc = GeneratedDocument(
            id=bundle_id,
            template_id="bundle",
            title="Полный комплект документов",
            url=build_url(request, cfg.base_url, f"/api/documents/{bundle_id}/preview"),
            download_url=build_url(request, cfg.base_url, f"/api/documents/{bundle_id}/download"),
            sha256=sha256_file(bundle_path),
        )

        return GenerateResponse(
            ok=True,
            bundle_id=bundle_id,
            generated_at=now.isoformat(),
            documents=generated_docs,
            bundle=bundle_doc,
            materials=materials,
        )

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/docs")

    @app.get("/health")
    def health() -> dict:
        return {
            "status": "ok",
            "pdf_engine": renderer.engine_name,
            "templates_count": len(registry.list_templates()),
        }

    @app.get("/api/templates", response_model=list[TemplateMeta])
    def list_templates() -> list[TemplateMeta]:
        return registry.list_templates()

    @app.post("/api/templates", response_model=TemplateMeta, status_code=201)
    async def upload_template(
        template_id: str = Form(...),
        title: str = Form(...),
        version: str = Form("1.0"),
        description: str = Form(""),
        file: UploadFile = File(...),
    ) -> TemplateMeta:
        if not file.filename or not file.filename.lower().endswith(".docx"):
            raise HTTPException(status_code=400, detail="Поддерживаются только шаблоны .docx")
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Файл шаблона пуст")
        meta = TemplateMeta(
            id=template_id,
            title=title,
            filename=f"{template_id}.docx",
            version=version,
            description=description,
        )
        return registry.upsert(meta, content)

    @app.delete("/api/templates/{template_id}")
    def delete_template(template_id: str) -> dict:
        if not registry.delete(template_id):
            raise HTTPException(status_code=404, detail="Шаблон не найден")
        return {"ok": True, "deleted": template_id}

    @app.post("/api/documents/generate", response_model=GenerateResponse)
    def generate_documents_json(payload: GenerateRequest, request: Request) -> GenerateResponse:
        return generate_package(payload, request)

    @app.post("/api/documents/generate-multipart", response_model=GenerateResponse)
    async def generate_documents_multipart(
        request: Request,
        payload_json: str = Form(...),
        files: list[UploadFile] = File(default=[]),
    ) -> GenerateResponse:
        try:
            raw = json.loads(payload_json)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="Некорректный JSON в payload_json") from exc

        materials_input: list[MaterialInput] = []
        for upload in files:
            content = await upload.read()
            materials_input.append(
                MaterialInput(
                    name=upload.filename or "unnamed",
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                )
            )
            await upload.close()

        raw["files"] = [m.model_dump() for m in materials_input]
        payload = GenerateRequest(**raw)
        return generate_package(payload, request)

    @app.get("/api/documents/{doc_id}/preview")
    def preview_document(doc_id: str) -> FileResponse:
        pdf_path = resolve_pdf(doc_id)
        return FileResponse(
            path=str(pdf_path),
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{doc_id}.pdf"'},
        )

    @app.get("/api/documents/{doc_id}/download")
    def download_document(doc_id: str) -> FileResponse:
        pdf_path = resolve_pdf(doc_id)
        return FileResponse(
            path=str(pdf_path),
            media_type="application/pdf",
            filename=f"document-{doc_id[:8]}.pdf",
        )

    return app


app = create_app()
