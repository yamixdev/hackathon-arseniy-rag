# Арсенал RAG

Веб-приложение отвечает на вопросы по корпоративным документам. В чате можно выбрать
компанию и открыть фрагмент, раздел и страницу, на которых основан ответ. В разделе
«Автопроверка» можно прогнать набор вопросов и выгрузить результаты.

## Запуск в Docker

```bash
docker compose up --build
```

Откройте [приложение](http://127.0.0.1:8000/). Сборка фронтенда и установка Node.js не
требуются. При первом запуске четыре синтетических документа загружаются в базу
`contest-demo.db` в томе `rag-data`. Демо отвечает выдержками без ключа. Порт можно
изменить через `RAG_PORT`. [Swagger](http://127.0.0.1:8000/docs) доступен для проверки API.

## Локальный Qwen через Ollama

Скопируйте [шаблон](.env.ollama.example) в `.env.ollama`. В нём заданы модель,
таймаут, порт и демо-база `contest-demo.db`.

```powershell
Copy-Item .env.ollama.example .env.ollama
docker compose --env-file .env.ollama -f compose.yaml -f compose.ollama.yaml up --build
```

Для своего корпуса в `.env.ollama` установите `RAG_DEMO=0` и `RAG_DB_FILE=kb.db`.
Compose откроет `/app/data/kb.db` в томе `rag-data`. После старта загрузите готовый
индекс в этот контейнер командами из раздела «Конкурсный режим».

Compose запускает Ollama и загружает модель из `OLLAMA_MODEL` (по умолчанию `qwen2.5:3b-instruct`), если её ещё нет в томе
`ollama-models`. Это тот же тег, что в [rag-assistent](https://github.com/TemaDrakoshef/rag-assistent/blob/5afa620/app/config.py).
При первом запуске нужны интернет и место для образа Ollama и модели (модель около 1,9 ГБ).
Доступ к Ollama в этом режиме остаётся внутри сети Compose.

Если Ollama уже запущена на ноутбуке, используйте обычный `compose.yaml` и эти
значения в `.env`. В `LLM_MODEL` укажите имя из `ollama list`.

```dotenv
LLM_MODE=real
LLM_BASE_URL=http://host.docker.internal:11434/v1
LLM_MODEL=qwen2.5:3b-instruct
LLM_API_KEY=ollama
LLM_TIMEOUT_SECONDS=90
```

Без Docker на том же ноутбуке адрес будет `http://127.0.0.1:11434/v1`.

## DeepSeek API

Для публичного DeepSeek API в `.env` укажите следующие значения и запустите
`docker compose up --build`.

```dotenv
LLM_MODE=real
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-flash
LLM_API_KEY=
```

Заполните `LLM_API_KEY` своим ключом. Для конкурса используйте значения, выданные
или одобренные организаторами.

## Конкурсный режим

### Автоматическая конвертация и индексация папки

Перед запуском задайте путь к папке с PDF, DOCX и XLSX. Пример для PowerShell:

```powershell
$env:RAG_DOCUMENTS_DIR = "C:/python/hackathon/hackathon-arseniy-rag/docs_source"
$env:RAG_DOCUMENT_VISIBILITY = "mielta"
$env:RAG_DB_FILE = "kb.db"
docker compose up --build
```

Или укажите эти значения в `.env`. Compose установит зависимости Docling,
подключит исходники только для чтения и выполнит конвертацию и импорт перед запуском
API. На первом запуске PDF загружаются модели; прогресс виден в логах контейнера.
Видимость новых документов по умолчанию `shared`; доступны также `mielta`,
`smartagro`, `agrodinamika` и несколько ID через запятую. Метки из манифеста имеют
приоритет. При заданной папке демо-документы не загружаются.

Markdown, JSON, индекс и модели сохраняются в томе `rag-data`. На повторном
старте готовые документы берутся из кэша. Если обработка неполная или есть ошибки,
API не запускается, существующий индекс сохраняется. Для нашей выборки с пустой
страницей нужен проверенный манифест: подробнее в [инструкции](docs/PARSING.md#docker).

### Модель и подготовленный индекс

Скопируйте `.env.example` в `.env` и задайте `RAG_DEMO=0`, `RAG_DB_FILE=kb.db`,
`LLM_MODE=real`, `LLM_BASE_URL`, `LLM_MODEL` и `LLM_API_KEY` по данным организаторов.
В реальном режиме модель получает вопрос и найденные фрагменты. Используйте
только выданный организаторами адрес. Храните ключ в `.env`.

Распакуйте исходные PDF, DOCX и XLSX в `docs_source/` в корне проекта.
[Инструкция по парсингу](docs/PARSING.md) описывает OCR и экспорт в `data/index.json`.
Заполните видимость в манифесте перед экспортом. Если готовый `data/index.json`
уже есть, сразу загрузите
его в запущенный сервис:

```bash
docker compose cp data/index.json rag:/tmp/index.json
docker compose exec rag python -m scripts.load_index --file /tmp/index.json
```

Для индекса указывайте компании `mielta`, `smartagro`, `agrodinamika` или `shared`.
Если использовался старый демо-индекс, загрузите корпус в отдельную базу с проверенными
метками. У документов со старыми метками принадлежность нужно сверить при подготовке
индекса.

## Автопроверка

Откройте раздел «Автопроверка» и загрузите файл организаторов. Поддерживаются JSONL
с полями `id` и `question`, а также XLSX с колонками `№` и `Вопрос` на первом листе.
Вопросы отправляются по одному, дословно и по порядку. Прогон продолжается после
ошибки отдельного вопроса. По завершении скачайте JSONL с полями `id`,
`question`, `answer`, `sources_found`, `latency_sec` и `error`.
Повторный прогон доступен по кнопке. Последние прогоны хранятся до перезапуска сервиса.

Для командной проверки есть [вопросы к демо](examples/demo-questions.jsonl)
и [примеры по корпусу](examples/corpus-questions.jsonl). Загружайте их через
«Автопроверку» после подготовки соответствующей базы.

## Запуск без Docker

```bash
uv python install 3.12
uv sync --locked
uv run --locked python -m scripts.load_index --demo
uv run --locked uvicorn app.main:app --port 8000
```

Для другого локального индекса задайте `DB_PATH`. Файл `presentation/index.html`
открывается в браузере без запуска сервиса.

## Проверки

```bash
uv run --locked ruff check app scripts tests
uv run --locked ruff format --check app scripts tests
uv run --locked pytest -q
uv run --locked python -m scripts.smoke
```

Smoke-тест запускайте при работающем демо-сервисе. Он проверяет чат через HTTP,
ссылки на источники, фильтр, отказ и экспорт 51 синтетического вопроса.
Точность ответов на конкурсных данных и время официального прогона измеряются
на корпусе и API организаторов.

- [Контракт API](docs/API-CONTRACT.md)
- [Формат индекса и интеграция OCR](docs/KNOWLEDGE-BASE.md)
- [Архитектура и сценарии приёмки](docs/PLAN.md)
- [Задачи команды](docs/TASKS.md)
- [Конвертация PDF, Word и Excel на Docling](docs/PARSING.md)
- [План работы P2](docs/P2-PARSING-PLAN.md)
