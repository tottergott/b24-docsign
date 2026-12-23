from dataclasses import dataclass
from pathlib import Path
import os

ROOT_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    templates_dir: Path
    output_dir: Path
    base_url: str
    cors_origins: list[str]
    libreoffice_bin: str
    font_path: str


def load_settings() -> Settings:
    templates_dir = Path(os.getenv("DOCGEN_TEMPLATES_DIR", ROOT_DIR / "templates"))
    output_dir = Path(os.getenv("DOCGEN_OUTPUT_DIR", ROOT_DIR / "storage" / "generated"))
    if not templates_dir.is_absolute():
        templates_dir = ROOT_DIR / templates_dir
    if not output_dir.is_absolute():
        output_dir = ROOT_DIR / output_dir

    origins_raw = os.getenv(
        "DOCGEN_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    )
    cors_origins = [o.strip() for o in origins_raw.split(",") if o.strip()]

    return Settings(
        templates_dir=templates_dir,
        output_dir=output_dir,
        base_url=os.getenv("DOCGEN_BASE_URL", "").rstrip("/"),
        cors_origins=cors_origins,
        libreoffice_bin=os.getenv("DOCGEN_LIBREOFFICE_BIN", "").strip(),
        font_path=os.getenv("DOCGEN_FONT_PATH", "").strip(),
    )
