# Контракт API (заморожен в 14:10)

Единственный источник правды для P1 (бэкенд) и P3 (фронтенд). Пока контракт не менялся — фронт и
бэкенд работают параллельно на моках. Любое изменение — только через P1, с записью в конце файла.

Базовый префикс: `/api`. Формат: JSON, `UTF-8`. Ошибки — единый конверт. Авторизации нет (хакатон).

## 1. `GET /api/health`

```json
{
  "status": "ok",
  "version": "0.1.0",
  "index": { "documents": 58, "chunks": 2411, "indexed_at": "2026-12-11T13:58:00+03:00" },
  "llm": { "configured": true, "model": "gpt-4o-mini", "reachable": true }
}
```

`status`: `ok` | `degraded` (нет ключа или индекса) | `error`. Фронтенд показывает бейдж в шапке.

## 2. `GET /api/companies`

```json
{ "companies": [
  { "id": "arsenal", "name": "Арсенал", "kind": "parent", "documents": 21 },
  { "id": "smartagro", "name": "СмартАгро", "kind": "subsidiary", "documents": 18 },
  { "id": "arsenal-dinamika", "name": "Арсенал Динамика", "kind": "subsidiary", "documents": 19 }
] }
```

## 3. `POST /api/ask` — основной эндпоинт

Запрос:

```json
{
  "question": "Какие тарифы на абонентское обслуживание?",
  "company": "arsenal",
  "top_k": 8,
  "history": [{ "role": "user", "content": "…" }, { "role": "assistant", "content": "…" }]
}
```

- `question` — обязателен, 1–2000 символов.
- `company` — `null`/отсутствует = искать по всем доступным документам (ответ помечает компании).
- `history` — опционально, последние 3 пары; используется только для разрешения местоимений.

Ответ 200:

```json
{
  "request_id": "q_01HX…",
  "status": "ok",
  "answer_md": "Тариф «Стандарт» — 550 ₽/мес, включает размещение на сервере, SIM-карту, техподдержку… [1]",
  "confidence": "high",
  "missing_info": false,
  "sources": [
    {
      "id": 1,
      "chunk_id": 1823,
      "doc_id": "abonentskoe-obsluzhivanie",
      "doc_title": "Абонентское обслуживание",
      "company": "shared",
      "doc_type": "regulation",
      "page": 2,
      "section": "3. Тарифы",
      "snippet": "550 руб./мес — тариф «Стандарт» (основная масса клиентов)…",
      "score": 12.84
    }
  ],
  "latency_ms": 4210
}
```

`status`:

| Значение | Когда | Что показывает UI |
|---|---|---|
| `ok` | ответ найден | ответ + источники |
| `no_answer` | данных нет | «В документах нет информации…» + подсказка, что искать |
| `clarification` | вопрос неоднозначный/короткий | уточняющий вопрос + кнопки-варианты |
| `error` | сбой LLM или индекса | текст ошибки человеческим языком |

`clarification` дополнительно:

```json
{ "status": "clarification", "question": "Уточните, о какой компании речь?",
  "options": [ { "id": "arsenal", "label": "Арсенал" }, { "id": "smartagro", "label": "СмартАгро" } ] }
```

## 4. `POST /api/ask/stream` — SSE (P1-приоритет, не блокирует v0)

`Content-Type: text/event-stream`, события:

```
event: status   data: {"stage":"retrieval"}
event: sources  data: {"sources":[...]}          // источники приходят до текста ответа
event: token    data: {"text":"Тариф "}
event: done     data: {"request_id":"q_…","latency_ms":4100,"status":"ok"}
event: error    data: {"code":"LLM_TIMEOUT","message":"…"}
```

## 5. Документы

`GET /api/documents?company=arsenal&doc_type=contract&q=договор&limit=50&offset=0`

```json
{ "items": [
  { "id": "dog-202411130000-137673s-a-011", "title": "Договор № 137673С-А",
    "doc_type": "contract", "visibility": ["arsenal"], "pages": 11,
    "ocr_used": true, "status": "indexed", "doc_date": "2024-11-13",
    "counterparty": "…", "chunks": 34 }
], "total": 1 }
```

`GET /api/documents/{id}` → то же + `sections: [{title, page}]` (для оглавления в UI).

`POST /api/documents` — `multipart/form-data`, поле `file` (+ опционально `visibility`), ответ 202:

```json
{ "doc_id": "new-upload-1", "status": "indexing" }
```

Статус готовности — через `GET /api/documents/{id}` (`status`: `indexing` → `indexed`).

`DELETE /api/documents/{id}` → 204. `POST /api/reindex` → `{ "task_id": "…", "status": "started" }`.

## 6. Статистика и обратная связь (P2-приоритет)

`GET /api/stats` → `{ "questions_total": 128, "no_answer_rate": 0.13, "avg_latency_ms": 3900,
"top_questions": [{ "question": "…", "count": 7 }] }`

`POST /api/feedback` `{ "request_id": "q_…", "value": 1 }` → 204.

## 7. Ошибки

```json
{ "error": { "code": "LLM_TIMEOUT", "message": "Модель не ответила за 30 секунд", "details": null } }
```

| HTTP | code | Причина |
|---|---|---|
| 400 | `BAD_REQUEST` | пустой вопрос, слишком длинный, битый JSON |
| 404 | `NOT_FOUND` | нет документа |
| 422 | `VALIDATION_ERROR` | схема не сошлась (Pydantic) |
| 503 | `INDEX_NOT_READY` | индекс не построен — подсказать `uv run python -m scripts.ingest` |
| 502 | `LLM_UNAVAILABLE` / `LLM_TIMEOUT` / `LLM_RATE_LIMIT` | проблема с провайдером |
| 500 | `INTERNAL` | всё остальное, без стектрейса наружу |

## 8. Мок для фронтенда (P3)

До готовности бэкенда P3 работает на `web/src/api/mock.ts`: те же схемы, 3 предзаготовленных ответа
(`ok`, `no_answer`, `clarification`) с задержкой 800 мс. Позже меняется одна константа
`USE_MOCK = false` — интерфейс не переписывается.

## 9. Журнал изменений контракта

| Дата | Изменение | Кто |
|---|---|---|
| 14:10 | v1 заморожен | P1 |
