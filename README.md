# Арсенал RAG

Сервис отвечает на вопросы по корпоративным документам. В ответе можно проверить,
из какого документа, раздела и страницы взят каждый цитируемый фрагмент. Если данных
мало, сервис возвращает отказ или просит уточнить вопрос.

## Запуск в Docker

```bash
docker compose up --build
```

Откройте [Swagger UI](http://127.0.0.1:8000/docs) и вызовите `POST /api/ask`:

```json
{"question": "Какие тарифы на абонентское обслуживание?"}
```

При первом запуске Compose загружает четыре синтетических документа в SQLite.
API демо работает без ключа и обращений к модели. Порт 8000 доступен с этого компьютера.
Индекс хранится в томе `rag-data`. Порт можно задать переменной `RAG_PORT`.

## Запуск без Docker

Нужны [uv](https://docs.astral.sh/uv/getting-started/installation/) и Python 3.12.
Команды выполняются из корня проекта.

```bash
uv python install 3.12
uv sync --locked
uv run --locked python -m scripts.load_index --demo
uv run --locked uvicorn app.main:app --port 8000
```

Бэкенд раздаёт `web/dist`, если в каталоге лежит `index.html`. В текущем репозитории
для работы с API доступен Swagger на `/docs`. Для раздачи готового фронтенда из контейнера положите сборку в `web/dist` до запуска Compose.

## Свои документы и модель

- В Swagger загрузите PDF с текстовым слоем, Markdown или TXT через `POST /api/documents`.
  Укажите `visibility` одним или несколькими ID компаний через запятую. Значение `shared`
  открывает документ для поиска по каждой компании. Допустимые ID возвращает `GET /api/companies`.
- Подготовленный корпус, включая результаты OCR, загрузите командой
  `uv run --locked python -m scripts.load_index --file путь/к/index.json`.
  Формат входного файла описан в [документации базы знаний](docs/KNOWLEDGE-BASE.md).
- Для отдельной базы в Docker задайте `RAG_DEMO=0` и `RAG_DB_FILE=kb.db` в `.env`.
  Локально путь к SQLite задаёт `DB_PATH`.
- Для генерации скопируйте `.env.example` в `.env` и выставьте `LLM_MODE=real`,
  `LLM_BASE_URL`, `LLM_MODEL` и `LLM_API_KEY`. Провайдер получает вопрос и отобранные
  фрагменты. В режиме `mock` ответ собирается из выдержек. При ошибке модели сервис
  возвращает выдержки со ссылками на источники.

Фильтр компании действует на поиск. Доступ к API и операциям с документами рассчитан
на локальное демо без авторизации.

## Проверки

```bash
uv run --locked ruff check app scripts tests
uv run --locked ruff format --check app scripts tests
uv run --locked pytest -q
uv run --locked python -m scripts.smoke
```

Последняя команда обращается к запущенному серверу с демо-индексом. GitHub Actions
проверяет Python 3.12 на Windows и Linux и прогоняет эти HTTP-сценарии в Docker.

## Документация

- [Контракт API](docs/API-CONTRACT.md)
- [Формат индекса и интеграция OCR](docs/KNOWLEDGE-BASE.md)
- [Архитектура и сценарии приёмки](docs/PLAN.md)
- [Распределение задач и чек-лист сдачи](docs/TASKS.md)
- [Инвентаризация корпуса](docs/CORPUS.md)
