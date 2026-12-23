from pathlib import Path
import json

from app.schemas import TemplateMeta


class TemplateRegistry:
    def __init__(self, templates_dir: Path):
        self.templates_dir = templates_dir
        self.registry_path = templates_dir / "registry.json"

    def _read_raw(self) -> list[dict]:
        if not self.registry_path.exists():
            return []
        return json.loads(self.registry_path.read_text(encoding="utf-8"))

    def _write_raw(self, items: list[dict]) -> None:
        self.templates_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path.write_text(
            json.dumps(items, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def list_templates(self) -> list[TemplateMeta]:
        return [TemplateMeta(**item) for item in self._read_raw()]

    def get(self, template_id: str) -> TemplateMeta | None:
        for item in self.list_templates():
            if item.id == template_id:
                return item
        return None

    def get_file_path(self, template_id: str) -> Path | None:
        meta = self.get(template_id)
        if not meta:
            return None
        path = (self.templates_dir / meta.filename).resolve()
        if not path.is_relative_to(self.templates_dir.resolve()) or not path.exists():
            return None
        return path

    def upsert(self, meta: TemplateMeta, content: bytes) -> TemplateMeta:
        self.templates_dir.mkdir(parents=True, exist_ok=True)
        target = (self.templates_dir / meta.filename).resolve()
        if not target.is_relative_to(self.templates_dir.resolve()):
            raise ValueError("Некорректное имя файла шаблона")
        target.write_bytes(content)

        items = [i for i in self._read_raw() if i.get("id") != meta.id]
        items.append(meta.model_dump())
        self._write_raw(items)
        return meta

    def delete(self, template_id: str) -> bool:
        items = self._read_raw()
        target_item = next((i for i in items if i.get("id") == template_id), None)
        if not target_item:
            return False

        remaining = [i for i in items if i.get("id") != template_id]
        self._write_raw(remaining)

        file_path = (self.templates_dir / target_item["filename"]).resolve()
        if file_path.is_relative_to(self.templates_dir.resolve()) and file_path.exists():
            file_path.unlink()
        return True
