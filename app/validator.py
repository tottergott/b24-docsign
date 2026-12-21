from __future__ import annotations

import hashlib
import io
import re
import zipfile
import zlib
from pathlib import PurePosixPath

from fastapi import UploadFile

from app.config import Settings
from app.schemas import FileValidationResponse

DANGEROUS_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".exe",
        ".dll",
        ".bat",
        ".cmd",
        ".com",
        ".msi",
        ".scr",
        ".pif",
        ".vbs",
        ".vbe",
        ".ps1",
        ".psm1",
        ".sh",
        ".bash",
        ".jar",
        ".apk",
        ".app",
        ".dmg",
        ".iso",
        ".lnk",
        ".reg",
        ".hta",
        ".cpl",
        ".sys",
        ".drv",
        ".ocx",
        ".php",
        ".phtml",
        ".jsp",
        ".asp",
        ".aspx",
        ".cgi",
        ".elf",
        ".so",
        ".dylib",
    }
)

TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {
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

ZIP_CONTAINER_EXTENSIONS: frozenset[str] = frozenset({".zip", ".docx", ".pptx", ".xlsx"})

_OOXML_REQUIRED_PREFIX: dict[str, str] = {
    ".docx": "word/",
    ".pptx": "ppt/",
    ".xlsx": "xl/",
}

_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

_FORBIDDEN_FILENAME_CHARS_RE = re.compile(r'[<>:"|?*]')
_MULTI_DOT_RE = re.compile(r"\.{2,}")
_MULTI_SPACE_RE = re.compile(r"\s+")
_CHUNK_SIZE = 65536


class FileValidationError(Exception):
    def __init__(self, detail: str, reason_code: str = "VALIDATION_ERROR") -> None:
        super().__init__(detail)
        self.detail = detail
        self.reason_code = reason_code


def sanitize_filename(raw_name: str | None) -> str:
    if raw_name is None:
        raise FileValidationError("Имя файла не передано.", "INVALID_FILENAME")

    cleaned = "".join(ch for ch in raw_name if ord(ch) >= 32 and ord(ch) != 127)
    normalized = cleaned.replace("\\", "/")
    segments = [seg.strip() for seg in normalized.split("/") if seg.strip() not in {"", ".", ".."}]
    if not segments:
        raise FileValidationError("Некорректное или пустое имя файла.", "INVALID_FILENAME")

    base = segments[-1]
    base = _FORBIDDEN_FILENAME_CHARS_RE.sub("", base)
    base = _MULTI_DOT_RE.sub(".", base)
    base = _MULTI_SPACE_RE.sub(" ", base).strip(" .")

    if not base or base in {".", ".."}:
        raise FileValidationError("Некорректное или пустое имя файла.", "INVALID_FILENAME")

    if len(base) > 200:
        pure = PurePosixPath(base)
        suffix = pure.suffix
        if suffix and len(suffix) < 32:
            stem = pure.stem[: 200 - len(suffix)].rstrip(" .")
            if not stem:
                raise FileValidationError("Некорректное имя файла.", "INVALID_FILENAME")
            base = f"{stem}{suffix}"
        else:
            base = base[:200].rstrip(" .")

    pure_final = PurePosixPath(base)
    if not pure_final.stem or pure_final.stem.strip(" .") == "":
        raise FileValidationError("Имя файла не содержит основной части.", "INVALID_FILENAME")

    if pure_final.stem.upper() in _WINDOWS_RESERVED_NAMES:
        base = f"file_{base}"

    return base


def _check_extensions(safe_name: str, allowed_extensions: frozenset[str]) -> str:
    suffixes = [s.lower() for s in PurePosixPath(safe_name).suffixes]
    if not suffixes:
        raise FileValidationError(
            "Файл должен иметь допустимое расширение.", "MISSING_EXTENSION"
        )

    for suffix in suffixes:
        if suffix in DANGEROUS_EXTENSIONS:
            raise FileValidationError(
                f"Запрещённое или опасное двойное расширение файла: {suffix}.",
                "DANGEROUS_EXTENSION",
            )

    final_ext = suffixes[-1]
    if final_ext not in allowed_extensions:
        raise FileValidationError(
            f"Расширение файла {final_ext} не входит в список разрешённых.",
            "EXTENSION_NOT_ALLOWED",
        )
    return final_ext


def _validate_zip_member_name(member_name: str) -> None:
    if "\x00" in member_name:
        raise FileValidationError(
            "Архив содержит имя файла с null-байтом.", "ZIP_PATH_TRAVERSAL"
        )
    if member_name.startswith(("/", "\\")):
        raise FileValidationError(
            "Архив содержит абсолютный путь (path traversal).", "ZIP_PATH_TRAVERSAL"
        )
    normalized = member_name.replace("\\", "/")
    parts = normalized.split("/")
    if parts and ":" in parts[0]:
        raise FileValidationError(
            "Архив содержит путь с буквой диска (path traversal).", "ZIP_PATH_TRAVERSAL"
        )
    if any(part == ".." for part in parts):
        raise FileValidationError(
            "Архив содержит переход '..' (path traversal).", "ZIP_PATH_TRAVERSAL"
        )


def _validate_zip_container(data: bytes, extension: str, settings: Settings) -> None:
    if not data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
        raise FileValidationError(
            f"Содержимое файла не соответствует сигнатуре ZIP-контейнера ({extension}).",
            "INVALID_MAGIC_BYTES",
        )

    max_uncompressed = settings.zip_max_uncompressed_bytes
    max_ratio = settings.zip_max_compression_ratio
    max_files = settings.zip_max_files

    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            infos = zf.infolist()
            if len(infos) > max_files:
                raise FileValidationError(
                    f"Слишком много файлов внутри архива (лимит: {max_files}).",
                    "ZIP_TOO_MANY_FILES",
                )

            declared_total = 0
            actual_total = 0
            compressed_total = 0
            member_names: list[str] = []

            for info in infos:
                _validate_zip_member_name(info.filename)
                member_names.append(info.filename.replace("\\", "/"))

                if info.flag_bits & 0x1:
                    raise FileValidationError(
                        "Зашифрованные архивы не поддерживаются.",
                        "ZIP_ENCRYPTED",
                    )

                if info.file_size < 0 or info.compress_size < 0:
                    raise FileValidationError(
                        "Некорректные метаданные размера в архиве.",
                        "ZIP_CORRUPTED",
                    )

                declared_total += info.file_size
                compressed_total += info.compress_size

                if declared_total > max_uncompressed:
                    raise FileValidationError(
                        "Превышен допустимый распакованный объём архива (защита от zip-бомбы).",
                        "ZIP_BOMB_DETECTED",
                    )

                if info.file_size > _CHUNK_SIZE:
                    if info.compress_size == 0:
                        raise FileValidationError(
                            "Подозрительный коэффициент сжатия элемента архива (zip-бомба).",
                            "ZIP_BOMB_DETECTED",
                        )
                    ratio = info.file_size / info.compress_size
                    if ratio > max_ratio:
                        raise FileValidationError(
                            "Превышен допустимый коэффициент сжатия в архиве (zip-бомба).",
                            "ZIP_BOMB_DETECTED",
                        )

            if declared_total > _CHUNK_SIZE:
                if compressed_total == 0 or (declared_total / compressed_total) > max_ratio:
                    raise FileValidationError(
                        "Превышен суммарный коэффициент сжатия архива (zip-бомба).",
                        "ZIP_BOMB_DETECTED",
                    )

            for info in infos:
                if info.is_dir():
                    continue
                with zf.open(info, "r") as member_fh:
                    while True:
                        chunk = member_fh.read(_CHUNK_SIZE)
                        if not chunk:
                            break
                        actual_total += len(chunk)
                        if actual_total > max_uncompressed:
                            raise FileValidationError(
                                "Фактический распакованный объём архива превысил лимит (zip-бомба).",
                                "ZIP_BOMB_DETECTED",
                            )

            if actual_total > _CHUNK_SIZE and (
                len(data) == 0 or (actual_total / len(data)) > max_ratio
            ):
                raise FileValidationError(
                    "Фактический коэффициент сжатия архива превысил лимит (zip-бомба).",
                    "ZIP_BOMB_DETECTED",
                )

            required_prefix = _OOXML_REQUIRED_PREFIX.get(extension)
            if required_prefix is not None:
                has_content_types = "[Content_Types].xml" in member_names
                has_main_dir = any(name.startswith(required_prefix) for name in member_names)
                if not (has_content_types and has_main_dir):
                    raise FileValidationError(
                        f"Файл {extension} не имеет корректной структуры Office Open XML.",
                        "INVALID_OOXML_STRUCTURE",
                    )
    except FileValidationError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, RuntimeError, OSError, ValueError) as exc:
        raise FileValidationError(
            "Архив повреждён или имеет неподдерживаемый формат.", "ZIP_CORRUPTED"
        ) from exc


def _validate_content_signature(data: bytes, extension: str, settings: Settings) -> None:
    if extension == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise FileValidationError(
                "Содержимое файла не соответствует сигнатуре PDF (%PDF-).",
                "INVALID_MAGIC_BYTES",
            )
    elif extension == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise FileValidationError(
                "Содержимое файла не соответствует сигнатуре PNG.",
                "INVALID_MAGIC_BYTES",
            )
    elif extension in {".jpg", ".jpeg"}:
        if not data.startswith(b"\xff\xd8\xff"):
            raise FileValidationError(
                "Содержимое файла не соответствует сигнатуре JPEG.",
                "INVALID_MAGIC_BYTES",
            )
    elif extension == ".gif":
        if not data.startswith((b"GIF87a", b"GIF89a")):
            raise FileValidationError(
                "Содержимое файла не соответствует сигнатуре GIF.",
                "INVALID_MAGIC_BYTES",
            )
    elif extension == ".rar":
        if not data.startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")):
            raise FileValidationError(
                "Содержимое файла не соответствует сигнатуре RAR.",
                "INVALID_MAGIC_BYTES",
            )
    elif extension == ".7z":
        if not data.startswith(b"7z\xbc\xaf\x27\x1c"):
            raise FileValidationError(
                "Содержимое файла не соответствует сигнатуре 7z.",
                "INVALID_MAGIC_BYTES",
            )
    elif extension in ZIP_CONTAINER_EXTENSIONS:
        _validate_zip_container(data, extension, settings)
    elif extension in TEXT_EXTENSIONS:
        if b"\x00" in data[:4096]:
            raise FileValidationError(
                "Текстовый файл содержит недопустимые бинарные null-байты.",
                "BINARY_CONTENT_IN_TEXT",
            )


async def read_upload_bounded(upload_file: UploadFile, max_bytes: int) -> bytes:
    buffer = bytearray()
    while True:
        chunk = await upload_file.read(_CHUNK_SIZE)
        if not chunk:
            break
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise FileValidationError(
                f"Размер файла превышает допустимый лимит ({max_bytes} байт).",
                "FILE_TOO_LARGE",
            )
    return bytes(buffer)


def validate_file_bytes(
    filename: str | None, data: bytes, settings: Settings
) -> FileValidationResponse:
    safe_name = sanitize_filename(filename)
    extension = _check_extensions(safe_name, settings.allowed_extensions)

    size_bytes = len(data)
    if size_bytes == 0:
        raise FileValidationError("Файл пустой.", "EMPTY_FILE")
    if size_bytes > settings.max_file_size_bytes:
        raise FileValidationError(
            f"Размер файла превышает допустимый лимит ({settings.max_file_size_mb:g} МБ).",
            "FILE_TOO_LARGE",
        )

    _validate_content_signature(data, extension, settings)

    digest = hashlib.sha256(data).hexdigest()
    return FileValidationResponse(
        valid=True,
        safe_filename=safe_name,
        extension=extension,
        size_bytes=size_bytes,
        sha256=digest,
    )
