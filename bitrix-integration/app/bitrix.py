from pathlib import Path
from typing import Any

import httpx


class BitrixError(RuntimeError):
    pass


class BitrixClient:
    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url.rstrip("/") + "/"

    async def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(self.webhook_url + method, json=params or {})
            response.raise_for_status()
            payload = response.json()
        if "error" in payload:
            raise BitrixError(f"{payload.get('error')}: {payload.get('error_description')}")
        return payload.get("result")

    async def create_or_update_entity(
        self,
        entity: str,
        fields: dict[str, Any],
        entity_id: int | None = None,
    ) -> int:
        prefix = f"crm.{entity}"
        if entity_id:
            await self.call(f"{prefix}.update", {"id": entity_id, "fields": fields})
            return entity_id
        result = await self.call(f"{prefix}.add", {"fields": fields})
        if not isinstance(result, int):
            raise BitrixError("Bitrix24 did not return a numeric entity id")
        return result

    async def add_timeline_comment(self, entity: str, entity_id: int, text: str) -> Any:
        return await self.call(
            "crm.timeline.comment.add",
            {
                "fields": {
                    "ENTITY_TYPE": entity.upper(),
                    "ENTITY_ID": entity_id,
                    "COMMENT": text,
                }
            },
        )

    async def upload_to_disk(self, folder_id: int, file_path: Path) -> dict[str, Any]:
        return await self.call(
            "disk.folder.uploadfile",
            {
                "id": folder_id,
                "data": {
                    "NAME": file_path.name,
                },
            },
        )

    async def notify_user(self, user_id: int, message: str) -> Any:
        return await self.call(
            "im.notify",
            {
                "to": user_id,
                "message": message,
                "type": "SYSTEM",
            },
        )

    async def start_business_process(
        self,
        template_id: int,
        entity: str,
        entity_id: int,
        parameters: dict[str, Any],
    ) -> Any:
        return await self.call(
            "bizproc.workflow.start",
            {
                "TEMPLATE_ID": template_id,
                "DOCUMENT_ID": [f"crm_{entity}", str(entity_id)],
                "PARAMETERS": parameters,
            },
        )
