# doc-generator

Модуль генерации документов в PDF для проекта `b24-docsign` (блок 2 ТЗ):
- подстановка данных анкеты в `.docx`-шаблоны заказчика (`docxtpl` / Jinja2);
- автоматическое формирование перечня переданных файлов;
- генерация отдельных PDF-документов и единого PDF-комплекта (`pypdf`);
- отдача PDF на предпросмотр (`inline`) и скачивание (`attachment`);
- добавление и обновление шаблонов без изменения кода (через папку `templates/` или REST API).

## Запуск локально (Windows PowerShell)

```powershell
cd doc-generator
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8002 --reload
```

Swagger UI: `http://127.0.0.1:8002/docs`

> Если в системе установлен LibreOffice (`soffice`), конвертация `.docx → .pdf` выполняется через него. Если LibreOffice нет, сервис автоматически использует встроенный PDF-рендерер (`reportlab`) с поддержкой кириллицы.

## Эндпоинты

| Метод | Путь | Назначение |
| --- | --- | --- |
| `GET` | `/health` | Статус сервиса, активный PDF-движок, число шаблонов |
| `GET` | `/api/templates` | Список доступных шаблонов |
| `POST` | `/api/templates` | Загрузить или обновить `.docx`-шаблон без правки кода |
| `DELETE` | `/api/templates/{template_id}` | Удалить шаблон |
| `POST` | `/api/documents/generate` | Сгенерировать отдельные PDF и комплект (JSON) |
| `POST` | `/api/documents/generate-multipart` | Сгенерировать PDF с загрузкой реальных файлов материалов |
| `GET` | `/api/documents/{doc_id}/preview` | Предпросмотр PDF (`Content-Disposition: inline`) для `react-pdf` |
| `GET` | `/api/documents/{doc_id}/download` | Скачивание отдельного PDF или комплекта |

## Как добавить или обновить шаблон без правки кода

Доступны два способа:
1. **Через файлы:** положите новый `.docx` в `templates/` и добавьте запись в `templates/registry.json` — сервис подхватит его автоматически без перезапуска.
2. **Через API:** отправьте `POST /api/templates` (`multipart/form-data`: `template_id`, `title`, `version`, `description`, `file`).

### Доступные переменные в `.docx`-шаблонах

- `{{ fullName }}`, `{{ email }}`, `{{ phone }}`
- `{{ projectTitle }}`, `{{ projectDescription }}`
- `{{ documentTitle }}`, `{{ documentNumber }}`, `{{ templateVersion }}`
- `{{ bundleId }}`, `{{ generatedDate }}`, `{{ generatedAt }}`
- `{{ filesCount }}` и цикл по таблице переданных файлов:
  `{%tr for item in files %}` → `{{ item.index }}`, `{{ item.name }}`, `{{ item.extension }}`, `{{ item.size_human }}`, `{{ item.sha256 }}` → `{%tr endfor %}`
- любые дополнительные поля, переданные в `extra`.

## Подключение к фронту (`feature/frontend-form`)

В `src/api/api.js` достаточно заменить заглушки:

```js
let lastBundleDownloadUrl = null;

export async function generateDocuments(payload) {
  const form = new FormData();
  const { files = [], ...rest } = payload;
  form.append('payload_json', JSON.stringify(rest));
  files.forEach((file) => form.append('files', file));

  const res = await fetch('http://127.0.0.1:8002/api/documents/generate-multipart', {
    method: 'POST',
    body: form,
  });
  if (!res.ok) throw new Error('Не удалось сформировать документы');
  const data = await res.json();
  lastBundleDownloadUrl = data.bundle?.download_url || null;
  return data;
}

export async function confirmSigning() {
  return {
    ok: true,
    signedDocumentUrl: lastBundleDownloadUrl,
    signedAt: new Date().toISOString(),
  };
}
```

Ответ уже содержит `ok` и `documents: [{ id, title, url }]`, которые ожидает `ApplicationFlow.jsx` и `PdfPreview.jsx`, а также `bundle` (общий PDF-комплект) и `sha256` для передачи в `back-IS` (`POST /sign/init`).
