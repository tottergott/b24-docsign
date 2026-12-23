from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "VR4 Bitrix24 Integration"
    bitrix_webhook_url: str = Field(..., description="Incoming webhook URL with trailing slash")
    bitrix_entity: str = "lead"
    bitrix_disk_folder_id: int | None = None
    bitrix_upload_to_timeline: bool = True
    bitrix_business_process_template_id: int | None = None
    bitrix_notify_user_ids: str = ""
    document_service_url: str | None = None
    document_service_token: str | None = None
    signing_service_url: str | None = None
    signing_service_token: str | None = None
    notification_chat_id: int | None = None
    public_base_url: str = "http://localhost:8000"

    @property
    def notify_user_ids(self) -> list[int]:
        return [int(value.strip()) for value in self.bitrix_notify_user_ids.split(",") if value.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
