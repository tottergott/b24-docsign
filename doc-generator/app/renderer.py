from pathlib import Path
from xml.sax.saxutils import escape
import hashlib
import shutil
import subprocess
import tempfile

from docx import Document as DocxDocument
from docxtpl import DocxTemplate
from pypdf import PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/arial.ttf",
]


def format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} Б"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} КБ"
    return f"{size_bytes / (1024 * 1024):.2f} МБ"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class DocumentRenderer:
    def __init__(self, libreoffice_bin: str = "", font_path: str = ""):
        self.libreoffice_bin = self._detect_libreoffice(libreoffice_bin)
        self.font_name = self._register_font(font_path)

    @staticmethod
    def _detect_libreoffice(configured: str) -> str | None:
        if configured and shutil.which(configured):
            return configured
        for binary in ("soffice", "libreoffice"):
            found = shutil.which(binary)
            if found:
                return found
        return None

    @staticmethod
    def _register_font(configured: str) -> str:
        candidates = [configured] if configured else []
        candidates.extend(FONT_CANDIDATES)
        for path in candidates:
            if path and Path(path).exists():
                font_name = "DocGenUnicode"
                if font_name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(font_name, path))
                return font_name
        return "Helvetica"

    @property
    def engine_name(self) -> str:
        return "libreoffice" if self.libreoffice_bin else "reportlab"

    def render_docx_to_pdf(self, template_path: Path, context: dict, output_pdf: Path) -> Path:
        output_pdf.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            rendered_docx = Path(tmp) / "rendered.docx"
            tpl = DocxTemplate(str(template_path))
            tpl.render(context)
            tpl.save(str(rendered_docx))

            if self.libreoffice_bin:
                self._convert_with_libreoffice(rendered_docx, output_pdf)
            else:
                self._convert_with_reportlab(rendered_docx, output_pdf)
        return output_pdf

    def _convert_with_libreoffice(self, docx_path: Path, output_pdf: Path) -> None:
        out_dir = docx_path.parent
        subprocess.run(
            [
                self.libreoffice_bin,
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                str(out_dir),
                str(docx_path),
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
        )
        generated = out_dir / f"{docx_path.stem}.pdf"
        shutil.move(str(generated), str(output_pdf))

    def _convert_with_reportlab(self, docx_path: Path, output_pdf: Path) -> None:
        doc = DocxDocument(str(docx_path))
        pdf = SimpleDocTemplate(
            str(output_pdf),
            pagesize=A4,
            leftMargin=20 * mm,
            rightMargin=20 * mm,
            topMargin=20 * mm,
            bottomMargin=20 * mm,
        )

        title_style = ParagraphStyle(
            "DocTitle",
            fontName=self.font_name,
            fontSize=14,
            leading=18,
            spaceAfter=10,
        )
        body_style = ParagraphStyle(
            "DocBody",
            fontName=self.font_name,
            fontSize=10,
            leading=14,
            spaceAfter=6,
        )
        cell_style = ParagraphStyle(
            "DocCell",
            fontName=self.font_name,
            fontSize=9,
            leading=12,
        )

        story = []
        paragraphs = list(doc.paragraphs)
        tables = list(doc.tables)
        p_idx = 0
        t_idx = 0

        for child in doc.element.body:
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p" and p_idx < len(paragraphs):
                text = paragraphs[p_idx].text.strip()
                style_name = paragraphs[p_idx].style.name if paragraphs[p_idx].style else ""
                p_idx += 1
                if not text:
                    story.append(Spacer(1, 4))
                    continue
                style = title_style if "Heading" in style_name or "Title" in style_name else body_style
                story.append(Paragraph(escape(text).replace("\n", "<br/>"), style))
            elif tag == "tbl" and t_idx < len(tables):
                table = tables[t_idx]
                t_idx += 1
                rows = [
                    [Paragraph(escape(cell.text.strip()), cell_style) for cell in row.cells]
                    for row in table.rows
                ]
                if rows:
                    rl_table = Table(rows, repeatRows=1)
                    rl_table.setStyle(
                        TableStyle(
                            [
                                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8F1F2")),
                                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#B0BEC5")),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                                ("TOPPADDING", (0, 0), (-1, -1), 4),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                            ]
                        )
                    )
                    story.append(Spacer(1, 4))
                    story.append(rl_table)
                    story.append(Spacer(1, 8))

        if not story:
            story.append(Paragraph("Пустой документ", body_style))
        pdf.build(story)

    def merge_pdfs(self, pdf_paths: list[Path], output_pdf: Path) -> Path:
        output_pdf.parent.mkdir(parents=True, exist_ok=True)
        writer = PdfWriter()
        for path in pdf_paths:
            writer.append(str(path))
        with output_pdf.open("wb") as f:
            writer.write(f)
        return output_pdf
