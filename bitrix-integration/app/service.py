from uuid import uuid4

import httpx

from app.bitrix import BitrixClient, BitrixError
from app.config import Settings
from app.models import ApplicationCreate, ApplicationStatus, SubmissionStatus


class IntegrationService:
    def __init__(self, settings: Settings, store):
        self.settings = settings
        self.store = store
        self.bitrix = BitrixClient(settings.bitrix_webhook_url)

    async def submit(self, data: ApplicationCreate) -> SubmissionStatus:
        submission_id = data.external_id or str(uuid4())
        state = SubmissionStatus(submission_id=submission_id, status=ApplicationStatus.received)
        await self.store.set(state)

        fields = {
            "TITLE": data.title,
            "NAME": data.name,
            "PHONE": [{"VALUE": data.phone, "VALUE_TYPE": "WORK"}] if data.phone else None,
            "EMAIL": [{"VALUE": data.email, "VALUE_TYPE": "WORK"}] if data.email else None,
            "ASSIGNED_BY_ID": data.assignee_id,
            **data.fields,
        }
        fields = {key: value for key, value in fields.items() if value is not None}

        try:
            entity_id = await self.bitrix.create_or_update_entity(
                self.settings.bitrix_entity,
                fields,
            )
            state.bitrix_entity_id = entity_id
            await self.bitrix.add_timeline_comment(
                self.settings.bitrix_entity,
                entity_id,
                f"Форма отправлена. Submission ID: {submission_id}",
            )
            await self.notify_participants(
                f"Новая заявка #{submission_id} получена в Битрикс24."
            )
            await self.store.set(state)
            return state
        except (BitrixError, httpx.HTTPError) as exc:
            await self.fail(state, f"Ошибка отправки в Битрикс24: {exc}")
            raise

    async def set_status(
        self,
        submission_id: str,
        status: ApplicationStatus,
        message: str | None = None,
    ) -> SubmissionStatus:
        state = await self.store.get(submission_id)
        if state is None:
            state = SubmissionStatus(submission_id=submission_id, status=status)
        state.status = status
        state.message = message
        await self.store.set(state)

        if status == ApplicationStatus.awaiting_signature:
            await self.notify_participants(f"Заявка #{submission_id}: документы готовы, требуется подпись.")
        elif status == ApplicationStatus.signed:
            await self.notify_participants(f"Заявка #{submission_id}: документы подписаны.")
        elif status == ApplicationStatus.completed:
            await self.notify_participants(f"Заявка #{submission_id}: готово.")
        elif status == ApplicationStatus.error:
            await self.fail(state, message or "Произошла ошибка.")
        return state

    async def fail(self, state: SubmissionStatus, message: str) -> SubmissionStatus:
        state.status = ApplicationStatus.error
        state.message = message
        await self.store.set(state)
        await self.notify_participants(f"Ошибка заявки #{state.submission_id}: {message}")
        return state

    async def notify_participants(self, message: str) -> None:
        for user_id in self.settings.notify_user_ids:
            await self.bitrix.notify_user(user_id, message)
