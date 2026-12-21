# Фронтенд формы VR Concept

В папке `frontend/` находятся только файлы публичной формы: разметка, стили, JavaScript и страница с текстом о персональных данных.

## Посмотреть страницу

```bash
python3 -m http.server 5500 --directory frontend
```

Откройте `http://localhost:5500`. Для загрузки формы с реальным API укажите его адрес в `frontend/api-config.js`:

```js
window.INTAKE_API_BASE_URL = "https://адрес-api";
```

Если API размещён на том же домене, оставьте значение пустым. Для отдельного домена API должен разрешать запросы с адреса сайта (CORS).

## API, которое использует форма

- `GET /api/v1/config` — разрешённые форматы и лимиты файлов.
- `POST /api/v1/submissions` — создать заявку.
- `POST /api/v1/submissions/{id}/files` — загрузить файл.
- `DELETE /api/v1/submissions/{id}/files/{fileId}` — удалить файл до отправки.
- `POST /api/v1/submissions/{id}/submit` — отправить заявку.
- `GET /api/v1/submissions/{id}` — получить статус; при готовности документов ответ должен содержать `documents: [{ "name": "...", "url": "https://..." }]`.

Сервер API в этом каталоге не поставляется. Для предпросмотра документов API должен вернуть ссылки на подготовленные файлы.


