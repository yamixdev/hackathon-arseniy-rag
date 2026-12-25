# Арсенал RAG

Чат по документам. Задайте вопрос на русском и откройте источник под ответом.
Можно искать по всей базе или выбрать компанию.

## Запуск с Qwen

1. Распакуйте PDF, DOCX и XLSX в [docs_source/](docs_source/README.md). Общие
   документы можно класть прямо туда. Частные разложите по папкам `mielta/`,
   `smartagro/` и `agrodinamika/`.
2. Сохраните [`.env.ollama.example`](.env.ollama.example) как `.env` в корне проекта.
3. Запустите Docker и выполните из корня проекта одну команду.

```bash
docker compose up --build
```

Откройте [чат](http://127.0.0.1:8000/). При первом запуске Docker скачает Qwen
`qwen2.5:3b-instruct` и зависимости для разбора документов. Чат станет доступен
после индексации. Сканам нужен OCR, поэтому первый запуск с ними занимает дольше.
Модель и индекс сохраняются в Docker-томах.

Добавили или убрали файлы? Выполните `docker compose restart rag`.
Неизменившиеся документы повторно разбираться не будут. При ошибке смотрите `docker compose logs rag` и отчёт `/app/data/ingestion/converted/report.json`.
Подробности запуска и восстановления описаны в [руководстве](docs/ARCHITECTURE.md).

## Как прогнать вопросы

Откройте «Автопроверка», загрузите файл вопросов в JSONL или XLSX и нажмите
«Начать прогон». В XLSX нужны колонки `№` и `Вопрос`, в JSONL поля `id` и `question`.
Результаты скачиваются в JSONL. Вопросы идут по порядку, без эталонных ответов
в запросе к модели. Прогон можно повторить с тем же файлом.

Для пробы возьмите [вопросы по корпусу](examples/corpus-questions.jsonl).
Для конкурсного прогона используйте файл организаторов.

[Размеченный набор из 40 вопросов](examples/evaluation/corpus-v1/README.md)
содержит ожидаемые ответы, обязательные факты, точные страницы и цитаты из пяти
текущих PDF. Для прогона загружайте только
[`questions.jsonl`](examples/evaluation/corpus-v1/questions.jsonl), затем
сверяйте результат с [эталонами](examples/evaluation/corpus-v1/reference.md).

[Отчет о двух прогонах текущей LLM](docs/evaluation/corpus-v1/REPORT.md)
содержит исходную оценку, исправления, повторные результаты и оставшиеся ошибки.

[Следующий этап проверки](docs/evaluation/context-v2/REPORT.md) включает контекст
разделов и таблиц, итоговый прогон 40 вопросов и проверку
[24 отложенных перефразировок](examples/evaluation/paraphrases-v1/README.md).

## DeepSeek или свой сервер модели

Если используете API организаторов, возьмите [`.env.example`](.env.example)
вместо шаблона Ollama. Для документов выставьте `RAG_DOCUMENTS_DIR=./docs_source`,
`RAG_DEMO=0` и `RAG_DB_FILE=knowledge-v2.db`. Затем заполните адрес, модель и ключ.
Для публичного DeepSeek настройки выглядят так:

```dotenv
LLM_MODE=real
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-flash
LLM_API_KEY=
```

Запуск тот же, `docker compose up --build`. Если Ollama уже работает на хосте,
используйте `LLM_BASE_URL=http://host.docker.internal:11434/v1`,
`LLM_MODEL=qwen2.5:3b-instruct` и `LLM_API_KEY=ollama` в обычном `.env`.
Для запуска без Docker адрес локальной Ollama `http://127.0.0.1:11434/v1`.

## Демо без документов

Скопируйте `.env.example` в `.env` с исходными значениями и запустите
`docker compose up --build`. Сервис загрузит четыре вымышленных документа
в отдельную базу `contest-demo-v2.db`. Для этого режима есть
[демо-вопросы](examples/demo-questions.jsonl).

[Swagger](http://127.0.0.1:8000/docs) доступен после запуска.

## Проверки

```bash
uv sync --locked --group parsing
uv run --locked --group parsing pytest -q
```
