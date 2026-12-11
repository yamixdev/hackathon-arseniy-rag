# Контракт HTTP API

Базовый префикс `/api`. Запросы и ответы используют JSON в UTF-8. Загрузка
документов использует `multipart/form-data`.

## Состояние сервиса

`GET /api/health`

```json
{
  "status": "degraded",
  "version": "0.1.0",
  "index": {"documents": 4, "chunks": 4, "indexed_at": "2026-12-11T13:58:00Z"},
  "llm": {"configured": false, "model": "gpt-4o-mini", "reachable": null}
}
```

`status` принимает `ok` при готовом индексе и настроенной модели или `degraded`
при пустом индексе, в режиме демо или после ошибки провайдера.
`reachable` описывает последний запрос к модели. До первого запроса поле равно
`null`. Проверка состояния сама к провайдеру не обращается.

## Компании

`GET /api/companies` возвращает объект с массивом `companies`. У каждой компании
есть `id`, `name`, `kind` (`parent` или `subsidiary`) и `documents`. Счётчик
показывает число индексированных документов, закреплённых за компанией.

## Вопрос

`POST /api/ask`

```json
{
  "question": "Какие тарифы на абонентское обслуживание?",
  "company": "arsenal",
  "top_k": 8,
  "history": [{"role": "user", "content": "…"}, {"role": "assistant", "content": "…"}]
}
```

- `question` обязателен. Длина от 1 до 2000 символов.
- `company` ограничивает поиск указанной компанией и общими документами.
  При `null` или отсутствующем поле поиск идёт по всем документам.
- `top_k` задаёт число фрагментов от 1 до 8. По умолчанию используется `TOP_K` сервера.
- `history` опциональна. Допускается до шести сообщений. Предыдущий вопрос
  используется только для разрешения местоимений в текущем.

Пример ответа HTTP 200:

```json
{
  "request_id": "q_0123456789abcdef",
  "status": "ok",
  "answer_md": "Тариф «Стандарт» стоит 550 рублей в месяц [1].",
  "confidence": "high",
  "missing_info": false,
  "sources": [
    {
      "id": 1,
      "chunk_id": 1,
      "doc_id": "demo-service",
      "doc_title": "Демо: абонентское обслуживание",
      "company": "shared",
      "doc_type": "regulation",
      "page": 2,
      "section": "Тарифы",
      "snippet": "Тариф «Стандарт» для абонентского обслуживания стоит 550 рублей в месяц…",
      "score": 1.94
    }
  ],
  "latency_ms": 180
}
```

`id` соответствует номеру ссылки в `answer_md`. `page` и `section` равны `null`,
если метаданных нет в индексе. `score` содержит оценку BM25. `confidence` принимает
`high`, `medium` или `low`.

| Статус | Поведение интерфейса |
|---|---|
| `ok` | Показывает ответ и карточки источников. Режим демо и резервный ответ содержат выдержки с `confidence: "low"`. |
| `no_answer` | Показывает отказ. Список источников пуст. |
| `clarification` | Показывает текст уточнения в поле `question` и кнопки из `options: [{id, label}]`. |
| `error` | Зарезервировано для ошибок внутри ответа. Ошибки текущего API передаются HTTP-кодами. |

## Поиск

`GET /api/search?q=тарифы&company=arsenal&top_k=8` возвращает `{"items": [...]}`.
Элементы имеют тот же формат, что `sources` в ответе на вопрос. Поиск показывает
совпадения из FTS до применения порога отказа.

## Документы

`GET /api/documents?company=arsenal&doc_type=contract&q=договор&limit=50&offset=0`

```json
{
  "items": [
    {
      "id": "demo-contract-arsenal",
      "title": "Демо: договор Арсенала",
      "doc_type": "contract",
      "visibility": ["arsenal"],
      "pages": 3,
      "ocr_used": false,
      "status": "indexed",
      "doc_date": null,
      "counterparty": null,
      "chunks": 1
    }
  ],
  "total": 1
}
```

- `GET /api/documents/{id}` возвращает карточку и `sections: [{title, page}]`.
- `POST /api/documents` принимает `file` и опциональное поле `visibility` со списком
  ID через запятую. По умолчанию используется `shared`. Поддерживаются PDF с текстовым
  слоем, Markdown и TXT, размер до 10 МиБ. Ответ HTTP 202 содержит
  `{"doc_id":"…","status":"indexing"}`. Карточка показывает `indexing`, затем
  `indexed` или `error`. Для сканов требуется внешний OCR и импорт.
- `DELETE /api/documents/{id}` возвращает HTTP 204. Документ и его фрагменты удаляются из индекса.
- `POST /api/reindex` возвращает HTTP 202 и `{"task_id":"…","status":"started"}`.
  `GET /api/reindex/{task_id}` показывает статус последней задачи в текущем процессе:
  `started`, `completed` или `error`. Переиндексация использует сохранённые фрагменты.

## Ошибки

```json
{"error": {"code": "INDEX_NOT_READY", "message": "Загрузите индекс базы знаний или запустите демо.", "details": null}}
```

| HTTP | Код | Причина |
|---|---|---|
| 400 | `BAD_REQUEST` | Пустой или слишком длинный вопрос, повреждённый JSON, неподдерживаемый файл |
| 404 | `NOT_FOUND` | Ресурс отсутствует |
| 409 | `REINDEX_IN_PROGRESS` | Переиндексация уже выполняется |
| 422 | `VALIDATION_ERROR` | Поля или типы запроса не соответствуют схеме |
| 503 | `INDEX_NOT_READY` | Индекс пуст |
| 500 | `INTERNAL` | Внутренняя ошибка сервиса |

SSE, статистика и обратная связь остаются в планах. Встроенный Swagger показывает
доступные операции по адресу `/docs`.
