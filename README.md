# signing-security

Бэкенд-сервис проекта `b24-docsign`: серверная валидация файлов, подписание PDF простой электронной подписью (OTP + лист ПЭП + SHA-256), проверка целостности документов и журнал аудита с хэш-цепочкой (`storage/audit.jsonl`).

## Запуск (Windows PowerShell)

```powershell
cd signing-security
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print('SIGNING_SECRET_KEY=' + secrets.token_hex(32)); print('INTERNAL_API_KEY=' + secrets.token_hex(32))"
```

Запишите сгенерированные ключи в `.env` (без обоих ключей длиной от 32 символов сервис не запустится).

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8003 --reload
```

Тесты:

```powershell
.\.venv\Scripts\pytest.exe -v
```

## Swagger UI и доступ

- Swagger UI: `http://127.0.0.1:8003/docs`
- Все эндпоинты, кроме `GET /health`, требуют заголовок `X-API-Key: <INTERNAL_API_KEY>`.

## Эндпоинты

| Метод | Путь | Авторизация | Назначение |
| --- | --- | --- | --- |
| `GET` | `/health` | нет | Статус сервиса и активный провайдер |
| `POST` | `/validate-file` | `X-API-Key` | Валидация файла (`multipart/form-data`: `file`) |
| `POST` | `/sign/init` | `X-API-Key` | Создание сессии подписания и генерация OTP (`document_id`, `signer_name`, `signer_contact`, `pdf_file`) |
| `POST` | `/sign/confirm` | `X-API-Key` | Подтверждение OTP и сборка подписанного PDF (JSON) |
| `GET` | `/sign/status/{session_id}` | `X-API-Key` | Статус сессии и замаскированный контакт |
| `GET` | `/sign/download/{session_id}` | `X-API-Key` | Скачивание подписанного PDF |
| `POST` | `/sign/verify` | `X-API-Key` | Проверка SHA-256 подписанного PDF (`session_id`, `pdf_file`) |
| `GET` | `/audit/verify` | `X-API-Key` | Проверка целостности хэш-цепочки `audit.jsonl` |

### `POST /sign/init` (ответ)

```json
{
  "session_id": "2c8d8b7e-8c8a-4e2b-9d1a-1d2e3f4a5b6c",
  "document_id": "DOC-2026-0001",
  "status": "pending",
  "original_sha256": "...",
  "expires_at_utc": "2026-12-21T01:30:00Z",
  "otp_code_for_delivery": "482913"
}
```

`otp_code_for_delivery` предназначен только для доставки кода подписанту по email/SMS — не передавайте его на фронтенд и не логируйте.

### `POST /sign/confirm` (запрос / ответ)

```json
{
  "session_id": "2c8d8b7e-8c8a-4e2b-9d1a-1d2e3f4a5b6c",
  "otp_code": "482913",
  "explicit_consent": true,
  "personal_data_consent": true
}
```

```json
{
  "session_id": "2c8d8b7e-8c8a-4e2b-9d1a-1d2e3f4a5b6c",
  "status": "signed",
  "signed_at_utc": "2026-12-21T01:22:15Z",
  "original_sha256": "...",
  "signed_sha256": "..."
}
```

Подробнее по 63-ФЗ и мерам ИБ: [docs/SECURITY_AND_SIGNING.md](docs/SECURITY_AND_SIGNING.md).
