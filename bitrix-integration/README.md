# Bitrix24 FastAPI Integration

Сервис принимает форму и файлы, создаёт/обновляет лиды в Битрикс24 через incoming webhook,
ведёт состояния заявки и отправляет уведомления участникам.

## Запуск

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
uvicorn app.main:app --reload
```

Заполните `.env`:

- `BITRIX_WEBHOOK_URL` - полный URL входящего вебхука Битрикс24 с `/` на конце.
- `BITRIX_ENTITY` - `lead`, `deal` или другая CRM-сущность с поддержкой `.add/.update`.
- `BITRIX_NOTIFY_USER_IDS` - ID сотрудников через запятую.
- `BITRIX_BUSINESS_PROCESS_TEMPLATE_ID` - необязательный шаблон бизнес-процесса.
- `DOCUMENT_SERVICE_URL` и `SIGNING_SERVICE_URL` зарезервированы для реальных HTTP-интеграций.

## Основные endpoints

- `POST /api/submissions` - принять данные формы.
- `POST /api/submissions/{submission_id}/files` - загрузить multipart-файлы.
- `POST /api/submissions/{submission_id}/generate` - перевести заявку в статус генерации.
- `POST /api/submissions/{submission_id}/status?status=awaiting_signature` - изменить статус.
- `POST /api/signing/webhook` - callback модуля подписания.
- `GET /api/submissions/{submission_id}` - получить состояние заявки.
- `GET /health` - проверка доступности.
