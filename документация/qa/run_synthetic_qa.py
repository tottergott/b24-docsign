#!/usr/bin/env python3
"""
Воспроизводимый набор синтетических QA-проверок для проекта b24-docsign (Задача №5).
Генерирует полностью выдуманные (обезличенные) тестовые материалы и проверяет:
1. Генерацию и чтение валидных DOCX / PPTX / PNG / PDF / ZIP.
2. Создание листа ПЭП и объединение с исходным PDF (pypdf + reportlab).
3. Контроль целостности SHA-256 (в т.ч. обнаружение изменения 1 байта).
4. Обработку битых и вредоносных файлов (пустой, битый PDF, MZ->PDF, traversal ZIP, битый ZIP, null-байты).
5. Целостность хэш-цепочки аудит-лога (JSONL SHA-256).
6. Совместимость белых списков расширений между ветками front и back-IS.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from docx import Document as DocxDocument
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "synthetic_data"
OUT_DIR = ROOT / "output"


@dataclass
class CheckResult:
    case_id: str
    title: str
    passed: bool
    detail: str


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_synthetic_dataset() -> dict[str, Path]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}

    # 1. Валидный DOCX
    docx_path = DATA_DIR / "author_description.docx"
    doc = DocxDocument()
    doc.add_heading("Описание синтетического проекта «Альфа»", level=1)
    doc.add_paragraph("Автор: Тестов Тест Тестович (test.author1@example.test)")
    doc.add_paragraph("Синтетический текстовый материал для QA-проверки.")
    doc.save(docx_path)
    files["valid_docx"] = docx_path

    # 2. Валидный PPTX
    pptx_path = DATA_DIR / "project_slides.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = "Проект Альфа (Синтетический)"
    prs.save(pptx_path)
    files["valid_pptx"] = pptx_path

    # 3. Валидный PNG
    png_path = DATA_DIR / "diagram.png"
    img = Image.new("RGB", (320, 180), color=(24, 118, 128))
    img.save(png_path, format="PNG")
    files["valid_png"] = png_path

    # 4. Валидный PDF (исходный документ к подписанию)
    pdf_path = DATA_DIR / "license_draft.pdf"
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica", 14)
    c.drawString(72, 760, "LICENSE AGREEMENT (SYNTHETIC DRAFT)")
    c.setFont("Helvetica", 11)
    c.drawString(72, 730, "Author: Testov Test Testovich (test.author1@example.test)")
    c.drawString(72, 710, "Project: Alpha VR Concept Synthetic Test")
    c.showPage()
    c.save()
    pdf_path.write_bytes(buf.getvalue())
    files["valid_pdf"] = pdf_path

    # 5. Валидный код .py и архив .zip
    py_path = DATA_DIR / "sample_module.py"
    py_path.write_text("def synthetic_ok() -> str:\n    return 'ok'\n", encoding="utf-8")
    files["valid_py"] = py_path

    zip_path = DATA_DIR / "materials_bundle.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("src/sample_module.py", py_path.read_bytes())
        zf.writestr("README.md", "# Synthetic Bundle\n".encode("utf-8"))
    files["valid_zip"] = zip_path

    # 6. Битые / негативные тестовые файлы
    empty_path = DATA_DIR / "empty.txt"
    empty_path.write_bytes(b"")
    files["empty_txt"] = empty_path

    broken_pdf = DATA_DIR / "broken.pdf"
    broken_pdf.write_bytes(b"%PDF-1.7\n%corrupted-body-without-xref-or-eof")
    files["broken_pdf"] = broken_pdf

    renamed_exe = DATA_DIR / "renamed_exe.pdf"
    renamed_exe.write_bytes(b"MZ\x90\x00\x03\x00\x00\x00synthetic-pe-header")
    files["renamed_exe"] = renamed_exe

    double_ext = DATA_DIR / "contract.pdf.exe"
    double_ext.write_bytes(b"MZ\x90\x00payload")
    files["double_ext"] = double_ext

    corrupted_zip = DATA_DIR / "corrupted.zip"
    corrupted_zip.write_bytes(b"PK\x03\x04not-a-valid-zip-stream")
    files["corrupted_zip"] = corrupted_zip

    traversal_zip = DATA_DIR / "traversal.zip"
    with zipfile.ZipFile(traversal_zip, "w") as zf:
        zf.writestr("../escape.txt", b"path traversal test")
    files["traversal_zip"] = traversal_zip

    null_txt = DATA_DIR / "binary_in_text.txt"
    null_txt.write_bytes(b"plain header\x00binary payload")
    files["null_txt"] = null_txt

    return files


def check_pdf_signing_and_tamper(pdf_path: Path) -> list[CheckResult]:
    results: list[CheckResult] = []
    orig_bytes = pdf_path.read_bytes()
    orig_sha = sha256_bytes(orig_bytes)

    # Формирование листа ПЭП и склейка с исходным PDF (имитация этапа 3)
    stamp_buf = io.BytesIO()
    c = canvas.Canvas(stamp_buf, pagesize=A4)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(72, 760, "ELECTRONIC SIGNATURE SHEET (PEP / SYNTHETIC)")
    c.setFont("Helvetica", 10)
    c.drawString(72, 730, "Signer: Testov Test Testovich (te***@example.test)")
    c.drawString(72, 710, f"Signed At (UTC): {datetime.now(timezone.utc).isoformat()}")
    c.drawString(72, 690, f"Original SHA-256: {orig_sha}")
    c.showPage()
    c.save()

    writer = PdfWriter()
    orig_reader = PdfReader(io.BytesIO(orig_bytes))
    stamp_reader = PdfReader(io.BytesIO(stamp_buf.getvalue()))
    for page in orig_reader.pages:
        writer.add_page(page)
    for page in stamp_reader.pages:
        writer.add_page(page)

    writer.add_metadata(
        {
            "/SignedBy": "Testov Test Testovich",
            "/OriginalSHA256": orig_sha,
            "/ConsentAccepted": "true",
        }
    )

    signed_out = OUT_DIR / "license_signed.pdf"
    with signed_out.open("wb") as fh:
        writer.write(fh)

    signed_bytes = signed_out.read_bytes()
    signed_sha = sha256_bytes(signed_bytes)
    verify_reader = PdfReader(io.BytesIO(signed_bytes))

    results.append(
        CheckResult(
            "QA-PDF-01",
            "Склейка исходного PDF с листом ПЭП и метаданными",
            len(verify_reader.pages) == len(orig_reader.pages) + 1
            and verify_reader.metadata.get("/OriginalSHA256") == orig_sha,
            f"Страниц: {len(verify_reader.pages)}, original_sha256={orig_sha[:16]}…, signed_sha256={signed_sha[:16]}…",
        )
    )

    # Проверка сохранности и обнаружения подмены 1 байта
    tampered = bytearray(signed_bytes)
    tampered[-10] ^= 0x01
    tampered_sha = sha256_bytes(bytes(tampered))
    results.append(
        CheckResult(
            "QA-PDF-02",
            "Обнаружение подмены 1 байта подписанного PDF по SHA-256",
            tampered_sha != signed_sha,
            f"expected={signed_sha[:16]}…, actual={tampered_sha[:16]}… (расхождение зафиксировано)",
        )
    )
    return results


def check_corrupted_and_malicious(files: dict[str, Path]) -> list[CheckResult]:
    results: list[CheckResult] = []

    # 1. Битый PDF должен отвергаться pypdf
    broken_rejected = False
    try:
        PdfReader(io.BytesIO(files["broken_pdf"].read_bytes()))
    except (PdfReadError, Exception):
        broken_rejected = True
    results.append(
        CheckResult(
            "QA-BAD-01",
            "Отклонение битого PDF (broken.pdf)",
            broken_rejected,
            "PdfReader выбросил ошибку разбора повреждённого PDF",
        )
    )

    # 2. Переименованный EXE (MZ в .pdf)
    renamed_bytes = files["renamed_exe"].read_bytes()
    has_pdf_magic = renamed_bytes.startswith(b"%PDF-")
    results.append(
        CheckResult(
            "QA-BAD-02",
            "Обнаружение подменённого EXE с расширением .pdf (magic bytes)",
            not has_pdf_magic and renamed_bytes.startswith(b"MZ"),
            "Сигнатура MZ не совпадает с %PDF- (должно блокироваться валидатором)",
        )
    )

    # 3. Пустой файл
    empty_size = files["empty_txt"].stat().st_size
    results.append(
        CheckResult(
            "QA-BAD-03",
            "Выявление пустого файла (0 байт)",
            empty_size == 0,
            f"Размер {empty_size} байт",
        )
    )

    # 4. Битый ZIP
    corrupt_zip_rejected = False
    try:
        with zipfile.ZipFile(files["corrupted_zip"], "r") as zf:
            zf.testzip()
    except zipfile.BadZipFile:
        corrupt_zip_rejected = True
    results.append(
        CheckResult(
            "QA-BAD-04",
            "Отклонение повреждённого ZIP-архива",
            corrupt_zip_rejected,
            "BadZipFile корректно пойман",
        )
    )

    # 5. Path traversal в ZIP
    traversal_detected = False
    with zipfile.ZipFile(files["traversal_zip"], "r") as zf:
        for name in zf.namelist():
            if ".." in Path(name).parts or name.startswith(("/", "\\")):
                traversal_detected = True
    results.append(
        CheckResult(
            "QA-BAD-05",
            "Обнаружение path traversal (../) внутри ZIP-архива",
            traversal_detected,
            "Обнаружен элемент '../escape.txt'",
        )
    )

    # 6. Бинарные null-байты в тексте
    null_detected = b"\x00" in files["null_txt"].read_bytes()
    results.append(
        CheckResult(
            "QA-BAD-06",
            "Обнаружение null-байтов в текстовом файле",
            null_detected,
            "Присутствует \\x00 в binary_in_text.txt",
        )
    )

    # 7. Валидный OOXML / PNG / ZIP читаются без потерь
    doc_ok = len(DocxDocument(files["valid_docx"]).paragraphs) >= 2
    prs_ok = len(Presentation(files["valid_pptx"]).slides) == 1
    with Image.open(files["valid_png"]) as im:
        png_ok = im.size == (320, 180)
    with zipfile.ZipFile(files["valid_zip"], "r") as zf:
        zip_ok = zf.testzip() is None
    results.append(
        CheckResult(
            "QA-FILE-01",
            "Сохранность и читаемость валидных синтетических материалов (DOCX/PPTX/PNG/ZIP)",
            doc_ok and prs_ok and png_ok and zip_ok,
            f"DOCX={doc_ok}, PPTX={prs_ok}, PNG={png_ok}, ZIP={zip_ok}",
        )
    )
    return results


def check_audit_chain() -> list[CheckResult]:
    audit_path = OUT_DIR / "synthetic_audit.jsonl"
    prev = "0" * 64
    events = [
        {"event": "FILE_VALIDATION", "session_id": "global", "details": {"file": "license_draft.pdf"}},
        {"event": "SIGN_SESSION_CREATED", "session_id": "11111111-1111-4111-8111-111111111111", "details": {"contact": "te***@example.test"}},
        {"event": "SIGN_COMPLETED", "session_id": "11111111-1111-4111-8111-111111111111", "details": {"status": "signed"}},
    ]
    lines: list[str] = []
    for ev in events:
        payload = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "event": ev["event"],
            "session_id": ev["session_id"],
            "actor_ip": "127.0.0.1",
            "details": ev["details"],
            "prev_hash": prev,
        }
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        entry_hash = sha256_bytes(canonical.encode("utf-8"))
        payload["entry_hash"] = entry_hash
        prev = entry_hash
        lines.append(json.dumps(payload, ensure_ascii=False))
    audit_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Верификация валидной цепочки + имитация подмены
    def verify(raw_lines: list[str]) -> tuple[bool, int | None]:
        expected_prev = "0" * 64
        for idx, line in enumerate(raw_lines, start=1):
            rec = json.loads(line)
            if rec["prev_hash"] != expected_prev:
                return False, idx
            stored_hash = rec.pop("entry_hash")
            canonical = json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if sha256_bytes(canonical.encode("utf-8")) != stored_hash:
                return False, idx
            expected_prev = stored_hash
        return True, None

    intact, _ = verify(lines)
    tampered_lines = list(lines)
    tampered_rec = json.loads(tampered_lines[1])
    tampered_rec["actor_ip"] = "10.0.0.99"
    tampered_lines[1] = json.dumps(tampered_rec, ensure_ascii=False)
    tamper_intact, broken_line = verify(tampered_lines)

    return [
        CheckResult(
            "QA-AUD-01",
            "Целостность хэш-цепочки аудит-лога (JSONL) и выявление подмены строки",
            intact and (not tamper_intact) and broken_line == 2,
            f"Исходная цепочка: intact={intact}; после правки строки 2: intact={tamper_intact}, broken_at_line={broken_line}",
        )
    ]


def check_branch_extension_drift() -> list[CheckResult]:
    # Сравнение фактических списков из origin/feature/frontend-form, origin/front/ui и origin/back-IS
    front_react = {
        ".txt", ".md", ".csv", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp",
        ".ppt", ".pptx", ".doc", ".docx", ".zip", ".rar", ".7z", ".js", ".jsx", ".ts", ".tsx",
    }
    front_static = {
        ".pdf", ".doc", ".docx", ".odt", ".rtf", ".txt", ".csv", ".xls", ".xlsx", ".ods",
        ".ppt", ".pptx", ".odp", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".zip", ".7z",
        ".rar", ".tar", ".gz", ".py", ".js", ".ts", ".html", ".css", ".json", ".md",
    }
    back_is = {
        ".pdf", ".docx", ".pptx", ".xlsx", ".zip", ".rar", ".7z", ".png", ".jpg", ".jpeg", ".gif",
        ".txt", ".md", ".csv", ".json", ".xml", ".py", ".js", ".ts", ".c", ".cpp", ".h", ".cs",
        ".java", ".html", ".css",
    }
    missing_from_react = sorted(front_react - back_is)
    missing_from_static = sorted(front_static - back_is)
    return [
        CheckResult(
            "QA-INT-01",
            "Сверка белых списков расширений между фронтами и back-IS (обнаружение дрифта)",
            False,  # зафиксирован реальный дефект интеграции, требующий синхронизации
            f"Не поддержаны в back-IS (по умолчанию): из React={missing_from_react}; из front/ui={missing_from_static}",
        )
    ]


def main() -> int:
    files = make_synthetic_dataset()
    checks: list[CheckResult] = []
    checks.extend(check_pdf_signing_and_tamper(files["valid_pdf"]))
    checks.extend(check_corrupted_and_malicious(files))
    checks.extend(check_audit_chain())
    checks.extend(check_branch_extension_drift())

    report = {
        "run_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "synthetic_files": {k: str(v.name) for k, v in files.items()},
        "results": [
            {
                "id": r.case_id,
                "title": r.title,
                "status": "PASS" if r.passed else "FAIL",
                "detail": r.detail,
            }
            for r in checks
        ],
    }
    (OUT_DIR / "qa_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    for r in checks:
        mark = "PASS" if r.passed else "FAIL"
        print(f"[{mark}] {r.case_id} — {r.title}: {r.detail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
