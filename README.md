# b24-docsign

Система передачи авторских материалов, генерации PDF-документов и простого электронного подписания (ПЭП) с интеграцией в Битрикс24.

## Модули

| Папка | Задача | Стек | Порт |
| --- | --- | --- | --- |
| `frontend/` | Публичная форма, загрузка файлов, предпросмотр PDF, ввод OTP | React 18, Vite 5, Tailwind CSS, `react-pdf` | `5173` |
| `doc-generator/` | Подстановка данных в `.docx`-шаблоны и сборка PDF / комплекта | FastAPI, `docxtpl`, `pypdf`, `reportlab` | `8002` |
| `signing-security/` | Валидация файлов, ПЭП (OTP + лист PDF + SHA-256), аудит-лог | FastAPI, SQLite, `pypdf`, `reportlab` | `8003` |
| `bitrix-integration/` | Интеграция с Битрикс24 (CRM, файлы, статусы, уведомления) | FastAPI, `httpx`, `pydantic-settings` | `8000` |
| `документация/` | Анализ портала, настройка рабочего места, QA-план и отчёты | Markdown, Python | — |

## Запуск связки (Windows PowerShell)

### 1. `doc-generator` (порт `8002`)

```powershell
cd doc-generator
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8002 --reload
```

### 2. `signing-security` (порт `8003`)

```powershell
cd signing-security
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print('SIGNING_SECRET_KEY=' + secrets.token_hex(32)); print('INTERNAL_API_KEY=' + secrets.token_hex(32))"
```

Запишите оба ключа в `signing-security/.env` и запустите:

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8003 --reload
```

### 3. `frontend` (порт `5173`)

```powershell
cd frontend
npm install
npm run dev
```

Откройте `http://localhost:5173`. Vite dev-сервер проксирует `/docgen/*` на `8002` и `/api/*` на `8003` с серверной подстановкой `X-API-Key` из `signing-security/.env`. В dev-режиме 6-значный OTP после шага формирования документов выводится в терминал Vite (`[DEV OTP] session=... code=...`) и не возвращается в браузер.

### 4. `bitrix-integration` (порт `8000`)

Инструкция по настройке вебхука Битрикс24 и переменных окружения — в [bitrix-integration/README.md](bitrix-integration/README.md).

## Документация и тесты

- Аналитика, чек-лист портала и QA: [документация/README.md](документация/README.md)
- Меры ИБ и 63-ФЗ: [signing-security/docs/SECURITY_AND_SIGNING.md](signing-security/docs/SECURITY_AND_SIGNING.md)
- Тесты модуля подписания: `cd signing-security; .\.venv\Scripts\pytest.exe -v`
