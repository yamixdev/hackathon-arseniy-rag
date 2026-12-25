# Матрица приёмки 55 архитектурных решений

Актуализировано 25 декабря 2026 года после A01–A05 и D01–D03, ветка
`refactoring-structure`. Проверенный снимок приложения зафиксирован хешами
в [documents-decoupling-verification.json](audits/documents-decoupling-verification.json).

**Итог: 52 решения соответствуют согласованному объёму, 0 соответствуют частично,
3 имеют ограничения подтверждения. Все пять находок A01–A05 исправлены.**
[Исправления и свежая проверка](FINAL_ARCHITECTURE_AUDIT_FIXES.md).

[Исходный итоговый аудит](FINAL_ARCHITECTURE_AUDIT.md) сохранён как исторический
снимок до исправлений. Его прежние статусы и контрпримеры не являются состоянием
текущего кода. Недоступные внешние проверки не объявлены пройденными.

## Статусы и границы

- **С**: соответствует. Проверена реализация и относящиеся к ней тесты в согласованном объёме. Это не гарантия всех возможных входных данных.
- **Ч**: частично. Есть воспроизведённый дефект либо прямое расхождение кода с требованием. Находки A01–A05 описаны в аудите.
- **П**: ограничено подтверждение. Требование реализовано или процесс описан, но внешняя либо историческая проверка подтверждена не полностью. Это не равнозначно доказанному дефекту реализации.

Аутентификация, PostgreSQL, векторный и гибридный поиск, модель переранжирования,
S3, Redis и обязательная смысловая проверка каждого утверждения были отложены.
Их отсутствие не снижает статус согласованных решений. Доверенный локальный
режим не считается реализацией многопользовательской защиты HTTP.

Пути реализации относительны корню проекта, тестовые пути в последней колонке
относительны `tests/`. Для Ч/П первично конкретное ограничение, а не прохождение
существующих тестов. Развёрнутые ссылки и воспроизведения приведены в аудите.

## Матрица

| ID | Предмет | Статус | Текущая реализация и оговорка | Реализация | Подтверждение |
| --- | --- | :---: | --- | --- | --- |
| Q1 | Модульный монолит | С | Модульный монолит с независимым ядром, тремя сценариями и ручной сборкой. | app/bootstrap/factory.py | architecture/test_layers.py |
| Q2 | Сохранить технологии | С | FastAPI, SQLite FTS5, Docling, RapidOCR и HTTPX сохранены. | pyproject.toml; app/infrastructure/ | integration/test_startup.py |
| Q3 | Совместимость | С | Маршруты, CLI, Compose и JSONL сохранены. A01 закрыта: top_k=1 сохраняет основной источник, необязательный контекст занимает оставшийся бюджет. | app/application/retrieval.py; app/presentation/schemas/ask.py | contract/test_regressions.py; contract/test_structure_import.py; HTTP smoke |
| Q4 | Исправить дефекты исходных аудитов | С | Исправления прежних F01–F12 и A01–A05 сохранены. D01–D03 закрыты отдельным разделением обязанностей с регрессиями. | app/application/; app/infrastructure/ | contract/test_regressions.py; contract/test_snapshots.py; contract/test_checkpoint_failures.py; contract/test_server_logging.py |
| Q5 | Модель пользователя и прав | С | AccessGrant отделён от SearchScope; поиск сужает права. В Bootstrap используется trusted-local. Аутентификация и полная авторизация всех HTTP-операций были отложены. | app/domain/access.py; app/bootstrap/factory.py | unit/test_policy.py |
| Q6 | Независимые корпуса | С | Ключ документа включает corpus_id. Зеркальный источник связан с корпусом, абсолютный путь служит диагностикой. | app/infrastructure/persistence/sqlite/revisions.py; documents.py | contract/test_revisions.py; contract/test_snapshots.py |
| Q7 | Документ и редакция | С | Документ и редакция разделены, chunks привязаны к revisions, повтор не дублирует содержимое. | app/infrastructure/persistence/sqlite/schema.sql; revisions.py | contract/test_revisions.py; contract/test_jobs.py |
| Q8 | Исторический поиск | С | A02 закрыта: поиск и проверка готовности используют один as_of. Исторический промах даёт no_answer, отсутствие действующего индекса по выбранной дате даёт IndexNotReady. | app/application/answering.py; app/infrastructure/persistence/sqlite/knowledge.py | contract/test_revisions.py |
| Q9 | Оригиналы, извлечённый текст и фрагменты | С | Оригиналы, parser-neutral ExtractedDocument, blocks.json и поисковые окна разделены. Извлечение загрузок сохраняется отдельно. | app/domain/content.py; app/infrastructure/cache/uploads.py | unit/test_parsing_contract.py |
| Q10 | Владелец и видимость | С | owner не выводится из порядка visibility. HTTP и подготовленный индекс принимают его независимо. | app/infrastructure/index_models.py; app/application/jobs.py | contract/test_revisions.py; integration/test_startup.py |
| Q11 | Мягкое удаление, восстановление, очистка | С | Мягкое удаление, возврат и offline purge разделены. PurgeDocument фиксирует SQL-удаление и durable-очереди, ArtifactCollector отдельно очищает файлы с повторами без SQL-транзакции вокруг I/O. | app/application/maintenance.py; app/infrastructure/persistence/sqlite/documents.py; app/infrastructure/storage/artifacts.py | contract/test_artifact_collection.py; contract/test_jobs.py; contract/test_snapshots.py |
| Q12 | Дедупликация SHA-256 | С | ParsingCache использует хеш байтов, формат, версии и параметры. Переименование не запускает совместимое извлечение повторно. | app/infrastructure/cache/parsing.py; uploads.py | unit/test_parsing_contract.py; integration/test_startup.py |
| Q13 | Точные координаты | С | Страницы, refs, PDF-области и XLSX-диапазоны сохраняются. A03 закрыта: продолжения требуют близких горизонтальных границ и не связываются через новую подпись или полный заголовок. Эвристика не является семантическим доказательством тождества. | app/infrastructure/parsing/index_export.py; structure.py | contract/test_structure_import.py; проверка пяти PDF |
| Q14 | Clean и Hexagonal Architecture | С | Core не импортирует адаптеры. HTTP получает типизированные application services через Depends. | scripts/check_layers.py; app/presentation/dependencies.py | architecture/test_layers.py |
| Q15 | Независимый Domain | С | Domain использует стандартную библиотеку и проверяет свои инварианты через DomainError. | app/domain/ | unit/test_policy.py; architecture/test_layers.py |
| Q16 | Protocol на границах | С | Узкие Protocol и передаваемые функции сохранены. ArtifactCollector использует GarbageStore/ArtifactFiles, UploadHandler получает публикацию и ExtractionCache, FolderSource получает FolderState. | app/application/ports.py; maintenance.py; ingestion.py; app/infrastructure/jobs/parser.py | unit/test_parsing_contract.py; contract/test_artifact_collection.py |
| Q17 | Внедрение зависимостей | С | Все зависимости собраны в bootstrap. Обработчик загрузки не читает documents.db.path; FolderSource не создаёт SQLite-репозитории. HTTP получает типизированные операции. | app/bootstrap/factory.py; app/bootstrap/ingestion.py; app/bootstrap/maintenance.py | unit/test_parsing_contract.py; architecture/test_layers.py |
| Q18 | Сценарии Application | С | ImportCorpus, AnswerQuestion, Evaluations, Catalog, Search и Jobs задают операции. Оркестрация импорта перенесена из bootstrap. | app/application/ | unit/test_import_pipeline.py; unit/test_answer.py; contract/test_jobs.py |
| Q19 | Разделение моделей | С | Транспортные схемы, команды, результаты, extracted content и provider response разделены по обязанностям. | app/application/models.py; app/domain/content.py; app/presentation/schemas/; app/infrastructure/index_models.py | ty; test_api.py |
| Q20 | Иерархия ошибок | С | DomainError, ApplicationError и InfrastructureError отделены. SQL-ошибки преобразуются, публичный ответ не раскрывает SQL. | app/domain/errors.py; app/application/errors.py; app/presentation/errors.py | test_api.py; unit/test_policy.py |
| Q21 | Контроль архитектуры | С | Архитектурный guard проверяет импорты и циклы без локальных ADR. Есть контрпримеры и тесты заменяемых портов. | scripts/check_layers.py | architecture/test_layers.py |
| Q22 | Три независимых конвейера | С | Импорт, ответ и оценка имеют самостоятельные сценарии. Оценка вызывает тот же механизм ответа. | app/application/ingestion.py; answering.py; evaluation.py; scripts/evaluate_corpus.py | contract/test_corpus_runner.py; test_submission.py |
| Q23 | Стратегии парсеров | С | ParserRegistry задаёт обработчик и требование изоляции. UploadPolicy конфигурируется в composition root. | app/infrastructure/parsing/uploads.py; app/bootstrap/factory.py | unit/test_parsing_contract.py |
| Q24 | Разбиение отдельно от парсинга | С | chunk_content работает с ExtractedDocument; экспорт Docling использует сохранённые блоки. Новая структурная нарезка не требует повторного OCR, но для PDF-типографики нужен исходный файл. | app/infrastructure/parsing/uploads.py; index_export.py; structure.py | integration/test_parsing.py; contract/test_structure_import.py |
| Q25 | Несколько стратегий поиска | С | Поиск зависит от Retriever. FTS5 остаётся первой реализацией, IndexStats фиксирует контракт готовности. | app/application/ports.py; app/infrastructure/persistence/sqlite/knowledge.py | unit/test_answer.py |
| Q26 | Самостоятельное переранжирование | С | Активен LexicalReranker без внешней модели, внедряется через Reranker. PreserveOrder сохранён как базовая реализация; прежнее описание активного порядка устарело. | app/application/retrieval.py; app/bootstrap/factory.py | contract/test_evaluation_recall.py |
| Q27 | Единый EvidenceSet | С | Один неизменяемый плоский набор после сокращения передаётся генератору, валидатору и ключу кеша. Скрытый вложенный контекст в итоговом наборе удаляется. | app/domain/evidence.py; app/application/answering.py; retrieval.py | contract/test_structural_context.py |
| Q28 | Сборка контекста | С | A01/A03 закрыты. Основной фрагмент не теряется при малом/частично занятом бюджете; версии, права, редакции, ограничение TOP_K и явные источники контекста сохранены. | app/application/retrieval.py | contract/test_structural_context.py; contract/test_structure_import.py; contract/test_evidence_policy.py |
| Q29 | Отдельная проверка ответа | С | render отделён от генерации и проверяет допустимые ссылки/used. Он не подтверждает смысл и не распознаёт текстовый отказ при missing=false. Это граница согласованного начального валидатора. | app/application/validation.py; metrics.py | unit/test_answer.py; test_answers.py |
| Q30 | Собственная оркестрация | С | Оркестрация написана на Python через небольшие компоненты без обязательного фреймворка RAG. | app/application/; pyproject.toml | architecture/test_layers.py |
| Q31 | Специализированные репозитории | С | SQL-команды документов, публикация корпуса, каталог, FTS maintenance и очереди очистки специализированы. Совместимые read/publication-обёртки Documents только делегируют. | app/infrastructure/persistence/sqlite/; app/application/maintenance.py | contract/test_publication_transactions.py; contract/test_artifact_collection.py |
| Q32 | Unit of Work | С | publish_batch использует SQLitePublication на одном соединении. SQLiteCorpusPublication фиксирует всю партию и snapshot pointer вместе; отказ второго документа откатывает первый. | app/application/documents.py; app/infrastructure/persistence/sqlite/publication.py | contract/test_publication_transactions.py; contract/test_snapshots.py |
| Q33 | Строгая публикация | С | Строгая публикация сохранена. Файлы подготовлены до commit, исходная ошибка не подменяется ошибкой очистки. Восстановление файлов использует прежний SQL-pointer. | app/application/ingestion.py; app/infrastructure/parsing/folder.py; app/infrastructure/persistence/sqlite/publication.py | contract/test_snapshots.py; unit/test_parsing_contract.py |
| Q34 | Файловое хранилище | С | Физическая очистка выделена в LocalArtifactFiles, её координирует ArtifactCollector через узкие порты. SQL хранит ссылки/очереди. Сохранён offline-контракт остановленных writers. | app/application/maintenance.py; app/infrastructure/storage/; app/infrastructure/persistence/sqlite/garbage.py | contract/test_artifact_collection.py; contract/test_snapshots.py |
| Q35 | Разделение чтения и записи | С | Catalog query adapter и Documents не связаны наследованием. HTTP использует сценарии, старые CLI-методы делегируют чтение. | app/infrastructure/persistence/sqlite/catalog.py; documents.py; app/application/catalog.py | test_documents.py |
| Q36 | Асинхронный ввод-вывод | С | A04 закрыта: POSIX-работник запускается в новой сессии, при timeout завершается его группа. Windows использует taskkill /T с ограниченным ожиданием и прямым fallback. Очистка каналов имеет отдельный лимит. | app/infrastructure/ai/llm.py; app/infrastructure/jobs/process.py | integration/test_process_lifetime.py: Windows и Linux WSL |
| Q37 | Единое состояние заданий | С | Общий JobState, сохраняемые попытки и времена. Есть терминальная отмена, поздние результаты не возвращают отменённую работу в succeeded. | app/domain/jobs.py; app/application/evaluation.py; app/infrastructure/persistence/sqlite/tasks.py | contract/test_checkpoint_failures.py |
| Q38 | Очередь и исполнение | С | Документ indexing и pending-job сохраняются одной транзакцией до 202; отказ вставки задания не оставляет документа. Supervisor и восстановление отделены от обработчиков. | app/application/jobs.py; app/infrastructure/persistence/sqlite/documents.py; app/bootstrap/factory.py | contract/test_publication_transactions.py; contract/test_checkpoint_failures.py; contract/test_jobs.py |
| Q39 | Идемпотентность повторов | С | Повтор принятого ID после commit не создаёт редакции или chunks. Повторный клиентский POST создаёт новый логический документ по действующему контракту. | app/infrastructure/persistence/sqlite/revisions.py; documents.py | contract/test_jobs.py |
| Q40 | Кеширование как компонент | С | Кеши ответов, парсинга и извлечения выделены. Кеш UploadHandler внедряется независимо от репозитория и может находиться в другом каталоге. | app/infrastructure/cache/; app/infrastructure/jobs/parser.py; app/bootstrap/factory.py | unit/test_parsing_contract.py; contract/test_jobs.py |
| Q41 | Стандарт кода | С | Python 3.12, uv, UTF-8, LF, Ruff Format, сортировка импортов и предел строки 100 закреплены. | pyproject.toml; .gitattributes; uv.lock | Ruff/format |
| Q42 | Строгая типизация | С | ty проверяет app, scripts и tests. Устранены несовместимые test doubles, уточнены Answerer и IndexStats. | pyproject.toml; app/application/ports.py | ty |
| Q43 | Документация кода | С | A05 закрыта: все определения функций/методов приложения, включая private helpers, конструкторы и вложенные callbacks, имеют docstrings. AST-проверка закреплена в архитектурных тестах. | app/application/retrieval.py; app/infrastructure/parsing/structure.py | architecture/test_layers.py; AST-инвентаризация: 0 пропусков |
| Q44 | Ориентиры сложности | С | C901≤10, ветвления≤12 и строка≤100 проходят. Девять длинных функций имеют мотивированные исключения ниже; модулей app длиннее 400 строк больше нет. | pyproject.toml | Ruff; AST-перечень в documents-decoupling-verification.json |
| Q45 | TDD и характеризующие тесты | П | Наблюдавшиеся новые дефекты воспроизводились до исправлений, регрессии сохранены. Конечный Git-снимок не доказывает red→green каждого исторического шага. | tests/contract/; git history | Процессное подтверждение ограничено |
| Q46 | Уровни тестирования | С | Есть unit, integration, contract, architecture, реальные процессы/HTTP и JS. 187 Python-тестов и 2 JS-теста прошли; HTTP smoke выполнен отдельным процессом на временной демо-БД. | tests/ | 187 Python + 2 JS; scripts.smoke |
| Q47 | Покрытие с ветвями | С | app 91,98%, Domain 100%, Application 94,37%, Infrastructure 89,52%, Presentation 92,42%; все пороги CI пройдены. | pyproject.toml; .github/workflows/ci.yml | coverage run/report; documents-decoupling-verification.json |
| Q48 | Структурированные события | С | JSON-события с request_id/job_id, длительностями и кодами; штатный access log без query string. Оценочные полные трассы являются явным локальным артефактом, не штатным логом. | app/infrastructure/observability/events.py; scripts/start.py | contract/test_server_logging.py; contract/test_corpus_runner.py |
| Q49 | Обязательные проверки CI | П | Workflow содержит обязательные проверки. Свежие Windows-серия, локальный HTTP smoke и JS прошли. Linux WSL process-тесты подтверждены прежним этапом; свежие Docker и удалённая матрица ОС не выполнялись. | .github/workflows/ci.yml | verification D01–D03; .github/workflows/ci.yml |
| Q50 | Логические коммиты | С | Conventional Commits в refactoring-structure, docs/adr и глоссарий игнорируются. Этот аудит не публикует изменения. | .gitignore; git history | git log; git check-ignore |
| Q51 | Чистая схема без переноса | С | Чистая БД создаётся отдельно; неподдерживаемая старая схема отвергается без удаления файла. chunk_context добавляется совместимо в версию 2; старые записи не переписываются автоматически. | app/infrastructure/persistence/sqlite/database.py; schema.sql | contract/test_revisions.py |
| Q52 | Идентичность документа | С | Явный ID сохраняется в корпусе. Изменённые байты дают редакцию. Переименование без явной связи даёт новый источник, результат разбора можно переиспользовать. | app/infrastructure/parsing/inventory.py; folder.py; app/infrastructure/persistence/sqlite/revisions.py | integration/test_startup.py |
| Q53 | Расширение API | С | corpus_id/as_of необязательны, repeat сохраняет их; restore отдельно, незащищённого HTTP purge нет. A02 исправлена; синтаксис HTTP/CLI сохранён. | app/presentation/api/; app/application/evaluation.py; scripts/purge_document.py | contract/test_revisions.py; contract/test_jobs.py |
| Q54 | Три спорных контракта | С | Регистр вопроса сохраняется в кеше, одиночные заголовки Markdown индексируются, одинаковые ID независимых корпусов не сталкиваются. | app/application/answering.py; app/infrastructure/parsing/uploads.py | contract/test_regressions.py; contract/test_revisions.py |
| Q55 | Порядок работ и контроль этапов | П | A01–A05 и D01–D03 закрыты с регрессиями и документацией. Работа сохраняется логическими коммитами без push. Исторический red→green каждого старого этапа и полная внешняя приёмка ограничены Q45/Q49. | Локальный план; текущая матрица; итоговый аудит | Отчёты A01–A05/D01–D03 и текущие проверки |

## Исключения Q44 и состояние SOLID

Обязательные ограничения сложности, ветвлений и длины строки проходят.
Девять функций длиннее 50 физических строк имеют следующие причины сохранения:
create_app (129) и lifespan (91) связывают состав зависимостей и ресурсный lifecycle;
CorpusConverter.convert (86) и document_blocks (53) выполняют последовательную
сериализацию и обход документа; SQLitePublication._upsert (65) преимущественно
содержит SQL. chunks_from_blocks (61) связывает flush, локаторы и таблицы;
export_document (58) проверяет артефакты и отображает их в индекс;
_complementary_order (63) реализует одну стратегию отбора контекста;
AnswerQuestion.answer (55) сохраняет последовательность прикладного сценария.
Дополнительные строки частично связаны с docstrings и явной передачей as_of.
Documents сокращён с 405 до 222 строк; модулей app длиннее 400 строк нет.
SQLitePublication._upsert находится в отдельном sqlite/publication.py.
Это исключения ориентиров размера, не исключения правил сложности или импортов.

Направление зависимостей и порты сохранены. A01–A04 исправлены через существующие
границы, A05 не меняет исполняемую логику. Будущее развитие стратегий отбора
стоит сопровождать дальнейшим разделением политик; это рекомендация, не открытая
находка исходного аудита. D01–D03 закрыты отдельным этапом:
[разделение обязанностей и регрессии](DOCUMENTS_DECOUPLING.md).

## Свежие проверки после исправлений

| Проверка | Результат |
| --- | --- |
| Ruff, форматирование, ty, scripts.check_layers | Пройдены |
| Python tests, Windows | 187 passed, 64,28 с, без пропусков |
| JavaScript tests | 2 passed |
| Linux WSL: process lifetime, прежний этап | 4 passed, 1 skipped: специфичный Windows taskkill |
| Coverage app / Domain / Application / Infrastructure / Presentation | 91,98 / 100,00 / 94,37 / 89,52 / 92,42% |
| Локальный HTTP smoke | Пройден на временной демо-БД, включая выгрузку 51 вопроса |
| Пять исходных PDF, прежний этап | Хеши проверены, 190 чанков, нужные связи заголовков 19→20 и 25→26 сохранены |
| Docstrings определений функций/методов app | 0 пропусков |
| Docker smoke / удалённый CI | Не выполнялись: Docker Engine недоступен, ветка не публиковалась |
| Реальная LLM / повторный OCR | Не запускались; новые показатели качества ответов не заявляются |

Числа качества 38/40 и 16/24 относятся к
[прежнему оценочному отчёту](evaluation/context-v2/REPORT.md), а не к новому
прогону после этих исправлений.

Машиночитаемые подтверждения:
[проверка D01–D03](audits/documents-decoupling-verification.json),
[проверка A01–A05 предыдущего этапа](audits/final-architecture-fixes-verification.json),
[историческая проверка аудита](audits/final-architecture-verification.json),
[исторические контрпримеры](audits/final-architecture-reproductions.json).
Рабочая БД, исходные PDF и .env не изменены. Ограничения Q45/Q49/Q55 сохранены
явно; итог 55/55 без оговорок не заявляется.
