# Матрица приёмки 55 архитектурных решений

Актуализировано 25 декабря 2026 года по коммиту
`1b3881c71a71f4f542c26bf715338bedea14db6f1c59fe0d869e338101015be4`,
ветка `refactoring-structure`. Матрица обновлена после исправления находок A01–A05.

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
| Q4 | Исправить дефекты исходных аудитов | С | Исправления прежних F01–F12 сохранены и защищены контрактными тестами. Новые A01–A05 не объявлены устранёнными. | app/application/; app/infrastructure/ | contract/test_regressions.py; contract/test_snapshots.py; contract/test_checkpoint_failures.py; contract/test_server_logging.py |
| Q5 | Модель пользователя и прав | С | AccessGrant отделён от SearchScope; поиск сужает права. В Bootstrap используется trusted-local. Аутентификация и полная авторизация всех HTTP-операций были отложены. | app/domain/access.py; app/bootstrap/factory.py | unit/test_policy.py |
| Q6 | Независимые корпуса | С | Ключ документа включает corpus_id. Зеркальный источник связан с корпусом, абсолютный путь служит диагностикой. | app/infrastructure/persistence/sqlite/revisions.py; documents.py | contract/test_revisions.py; contract/test_snapshots.py |
| Q7 | Документ и редакция | С | Документ и редакция разделены, chunks привязаны к revisions, повтор не дублирует содержимое. | app/infrastructure/persistence/sqlite/schema.sql; revisions.py | contract/test_revisions.py; contract/test_jobs.py |
| Q8 | Исторический поиск | С | A02 закрыта: поиск и проверка готовности используют один as_of. Исторический промах даёт no_answer, отсутствие действующего индекса по выбранной дате даёт IndexNotReady. | app/application/answering.py; app/infrastructure/persistence/sqlite/knowledge.py | contract/test_revisions.py |
| Q9 | Оригиналы, извлечённый текст и фрагменты | С | Оригиналы, parser-neutral ExtractedDocument, blocks.json и поисковые окна разделены. Извлечение загрузок сохраняется отдельно. | app/domain/content.py; app/infrastructure/cache/uploads.py | unit/test_parsing_contract.py |
| Q10 | Владелец и видимость | С | owner не выводится из порядка visibility. HTTP и подготовленный индекс принимают его независимо. | app/infrastructure/index_models.py; app/application/jobs.py | contract/test_revisions.py; integration/test_startup.py |
| Q11 | Мягкое удаление, восстановление, очистка | С | Мягкое удаление, возврат отсутствующего файла и ручное удаление различаются. Offline purge очищает управляемые оригиналы и производные данные с проверкой общих ссылок. | app/infrastructure/persistence/sqlite/documents.py; app/infrastructure/storage/snapshots.py | contract/test_snapshots.py; contract/test_jobs.py |
| Q12 | Дедупликация SHA-256 | С | ParsingCache использует хеш байтов, формат, версии и параметры. Переименование не запускает совместимое извлечение повторно. | app/infrastructure/cache/parsing.py; uploads.py | unit/test_parsing_contract.py; integration/test_startup.py |
| Q13 | Точные координаты | С | Страницы, refs, PDF-области и XLSX-диапазоны сохраняются. A03 закрыта: продолжения требуют близких горизонтальных границ и не связываются через новую подпись или полный заголовок. Эвристика не является семантическим доказательством тождества. | app/infrastructure/parsing/index_export.py; structure.py | contract/test_structure_import.py; проверка пяти PDF |
| Q14 | Clean и Hexagonal Architecture | С | Core не импортирует адаптеры. HTTP получает типизированные application services через Depends. | scripts/check_layers.py; app/presentation/dependencies.py | architecture/test_layers.py |
| Q15 | Независимый Domain | С | Domain использует стандартную библиотеку и проверяет свои инварианты через DomainError. | app/domain/ | unit/test_policy.py; architecture/test_layers.py |
| Q16 | Protocol на границах | С | Retriever, Generator, Reranker, AnswerCache, Publication, CorpusSource, CorpusPublisher и Answerer оформлены через Protocol. | app/application/ports.py; documents.py; ingestion.py; jobs.py; evaluation.py | ty; unit/contract tests |
| Q17 | Внедрение зависимостей | С | Bootstrap создаёт конкретные реализации и передаёт их сценариям. Интерфейс HTTP не содержит объектов SQLite или HTTPX. | app/bootstrap/factory.py; app/presentation/dependencies.py | architecture/test_layers.py; test_api.py |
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
| Q31 | Специализированные репозитории | С | Репозитории и query adapters специализированы. Application использует узкие reader, lifecycle, publication и checkpoint contracts. | app/application/catalog.py; documents.py; evaluation.py; app/infrastructure/persistence/sqlite/ | test_documents.py; contract/test_checkpoint_failures.py |
| Q32 | Unit of Work | С | publish_batch задаёт границу Unit of Work. SQLite фиксирует всю партию и ссылку на snapshot вместе. | app/application/documents.py; app/infrastructure/persistence/sqlite/documents.py | contract/test_snapshots.py |
| Q33 | Строгая публикация | С | Публикация строгая. Подготовленные файлы неизменяемы, старая версия восстанавливается по SQL-pointer. Неиспользуемые оригиналы собираются после отказа. | app/application/ingestion.py; app/infrastructure/parsing/folder.py | unit/test_import_pipeline.py; contract/test_snapshots.py |
| Q34 | Файловое хранилище | С | Originals и Snapshots отделяют файлы от SQL. Прикладной сценарий работает через CorpusSource и идентификатор снимка. | app/infrastructure/storage/; app/application/ingestion.py | contract/test_snapshots.py |
| Q35 | Разделение чтения и записи | С | Catalog query adapter и Documents не связаны наследованием. HTTP использует сценарии, старые CLI-методы делегируют чтение. | app/infrastructure/persistence/sqlite/catalog.py; documents.py; app/application/catalog.py | test_documents.py |
| Q36 | Асинхронный ввод-вывод | С | A04 закрыта: POSIX-работник запускается в новой сессии, при timeout завершается его группа. Windows использует taskkill /T с ограниченным ожиданием и прямым fallback. Очистка каналов имеет отдельный лимит. | app/infrastructure/ai/llm.py; app/infrastructure/jobs/process.py | integration/test_process_lifetime.py: Windows и Linux WSL |
| Q37 | Единое состояние заданий | С | Общий JobState, сохраняемые попытки и времена. Есть терминальная отмена, поздние результаты не возвращают отменённую работу в succeeded. | app/domain/jobs.py; app/application/evaluation.py; app/infrastructure/persistence/sqlite/tasks.py | contract/test_checkpoint_failures.py |
| Q38 | Очередь и исполнение | С | Сохранение входа предшествует 202. JobStore отделён от обработчиков, supervisor повторяет финализацию и подбирает оставшиеся без владельца задания. | app/application/jobs.py; app/bootstrap/factory.py | contract/test_jobs.py; contract/test_checkpoint_failures.py |
| Q39 | Идемпотентность повторов | С | Повтор принятого ID после commit не создаёт редакции или chunks. Повторный клиентский POST создаёт новый логический документ по действующему контракту. | app/infrastructure/persistence/sqlite/revisions.py; documents.py | contract/test_jobs.py |
| Q40 | Кеширование как компонент | С | Кеш ответов, Docling-разбора и извлечения загрузок выделен в infrastructure/cache. Несовместимое или изменённое содержимое не переиспользуется. | app/infrastructure/cache/ | unit/test_policy.py; unit/test_parsing_contract.py |
| Q41 | Стандарт кода | С | Python 3.12, uv, UTF-8, LF, Ruff Format, сортировка импортов и предел строки 100 закреплены. | pyproject.toml; .gitattributes; uv.lock | Ruff/format |
| Q42 | Строгая типизация | С | ty проверяет app, scripts и tests. Устранены несовместимые test doubles, уточнены Answerer и IndexStats. | pyproject.toml; app/application/ports.py | ty |
| Q43 | Документация кода | С | A05 закрыта: все определения функций/методов приложения, включая private helpers, конструкторы и вложенные callbacks, имеют docstrings. AST-проверка закреплена в архитектурных тестах. | app/application/retrieval.py; app/infrastructure/parsing/structure.py | architecture/test_layers.py; AST-инвентаризация: 0 пропусков |
| Q44 | Ориентиры сложности | С | Обязательные C901≤10, ветвления≤12 и строка≤100 проходят. Ориентиры размера допускают мотивированные исключения; актуальный перечень и обоснование ниже. | pyproject.toml | Ruff; AST-перечень в verification |
| Q45 | TDD и характеризующие тесты | П | Наблюдавшиеся новые дефекты воспроизводились до исправлений, регрессии сохранены. Конечный Git-снимок не доказывает red→green каждого исторического шага. | tests/contract/; git history | Процессное подтверждение ограничено |
| Q46 | Уровни тестирования | С | Есть unit, integration, contract, architecture, реальные процессы/HTTP и JS. 176 Python-тестов и 2 JS-теста прошли; отдельно выполнен HTTP smoke. | tests/ | 176 Python + 2 JS; scripts.smoke |
| Q47 | Покрытие с ветвями | С | app 91,61%, Domain 100%, Application 94,27%, Infrastructure 89,09%, Presentation 92,42%; все пороги CI пройдены, общее покрытие выше 91,53% до исправлений. | pyproject.toml; .github/workflows/ci.yml | coverage run/report |
| Q48 | Структурированные события | С | JSON-события с request_id/job_id, длительностями и кодами; штатный access log без query string. Оценочные полные трассы являются явным локальным артефактом, не штатным логом. | app/infrastructure/observability/events.py; scripts/start.py | contract/test_server_logging.py; contract/test_corpus_runner.py |
| Q49 | Обязательные проверки CI | П | Workflow содержит все обязательные проверки. Windows-серия, локальный HTTP smoke и отдельные process-тесты Linux WSL прошли. Свежий Docker smoke и удалённая матрица ОС пока не выполнены. | .github/workflows/ci.yml | verification исправлений; .github/workflows/ci.yml |
| Q50 | Логические коммиты | С | Conventional Commits в refactoring-structure, docs/adr и глоссарий игнорируются. Этот аудит не публикует изменения. | .gitignore; git history | git log; git check-ignore |
| Q51 | Чистая схема без переноса | С | Чистая БД создаётся отдельно; неподдерживаемая старая схема отвергается без удаления файла. chunk_context добавляется совместимо в версию 2; старые записи не переписываются автоматически. | app/infrastructure/persistence/sqlite/database.py; schema.sql | contract/test_revisions.py |
| Q52 | Идентичность документа | С | Явный ID сохраняется в корпусе. Изменённые байты дают редакцию. Переименование без явной связи даёт новый источник, результат разбора можно переиспользовать. | app/infrastructure/parsing/inventory.py; folder.py; app/infrastructure/persistence/sqlite/revisions.py | integration/test_startup.py |
| Q53 | Расширение API | С | corpus_id/as_of необязательны, repeat сохраняет их; restore отдельно, незащищённого HTTP purge нет. Семантика исторического miss ограничена A02, синтаксис API сохранён. | app/presentation/api/; app/application/evaluation.py | contract/test_revisions.py; contract/test_jobs.py |
| Q54 | Три спорных контракта | С | Регистр вопроса сохраняется в кеше, одиночные заголовки Markdown индексируются, одинаковые ID независимых корпусов не сталкиваются. | app/application/answering.py; app/infrastructure/parsing/uploads.py | contract/test_regressions.py; contract/test_revisions.py |
| Q55 | Порядок работ и контроль этапов | П | Все пять находок итогового аудита закрыты с регрессиями, код и документация сохранены логическими коммитами без push. Исторический red→green каждого старого этапа и полная внешняя приёмка ограничены Q45/Q49. | Локальный план; текущая матрица; итоговый аудит | Отчёт исправлений и текущие проверки |

## Исключения Q44 и состояние SOLID

Обязательные ограничения сложности, ветвлений и длины строки проходят.
Девять функций длиннее 50 физических строк имеют следующие причины сохранения:
create_app (126) и lifespan (88) связывают состав зависимостей и ресурсный lifecycle;
CorpusConverter.convert (86) и document_blocks (53) выполняют последовательную
сериализацию и обход документа; SQLitePublication._upsert (65) преимущественно
содержит SQL. chunks_from_blocks (61) связывает flush, локаторы и таблицы;
export_document (58) проверяет артефакты и отображает их в индекс;
_complementary_order (63) реализует одну стратегию отбора контекста;
AnswerQuestion.answer (55) сохраняет последовательность прикладного сценария.
Дополнительные строки частично связаны с docstrings и явной передачей as_of.
Единственный модуль длиннее 400 строк: Documents, 405 строк с развёрнутым SQL.
Это исключения ориентиров размера, не исключения правил сложности или импортов.

Направление зависимостей и порты сохранены. A01–A04 исправлены через существующие
границы, A05 не меняет исполняемую логику. Будущее развитие стратегий отбора
стоит сопровождать дальнейшим разделением политик; это рекомендация, не открытая
находка исходного аудита.

## Свежие проверки после исправлений

| Проверка | Результат |
| --- | --- |
| Ruff, форматирование, ty, scripts.check_layers | Пройдены |
| Python tests, Windows | 176 passed, 59,77 с, без пропусков |
| JavaScript tests | 2 passed |
| Linux WSL: process lifetime | 4 passed, 1 skipped: специфичный Windows taskkill |
| Coverage app / Domain / Application / Infrastructure / Presentation | 91,61 / 100,00 / 94,27 / 89,09 / 92,42% |
| Локальный HTTP smoke | Пройден на временной демо-БД, включая выгрузку 51 вопроса |
| Пять исходных PDF | Хеши проверены, 190 чанков, нужные связи заголовков 19→20 и 25→26 сохранены |
| Docstrings определений функций/методов app | 0 пропусков |
| Docker smoke / удалённый CI | Не выполнялись: Docker Engine недоступен, ветка не публиковалась |
| Реальная LLM / повторный OCR | Не запускались; новые показатели качества ответов не заявляются |

Числа качества 38/40 и 16/24 относятся к
[прежнему оценочному отчёту](evaluation/context-v2/REPORT.md), а не к новому
прогону после этих исправлений.

Машиночитаемые подтверждения:
[свежая проверка исправлений](audits/final-architecture-fixes-verification.json),
[историческая проверка аудита](audits/final-architecture-verification.json),
[исторические контрпримеры](audits/final-architecture-reproductions.json).
Рабочая БД, исходные PDF и .env не изменены. Ограничения Q45/Q49/Q55 сохранены
явно; итог 55/55 без оговорок не заявляется.
