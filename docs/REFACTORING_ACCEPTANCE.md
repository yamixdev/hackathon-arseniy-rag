# Матрица приёмки 55 архитектурных решений

Актуализировано 25 декабря 2026 года по коммиту
`17ddc36523fb18f0c58507dca037621fa57e7b0d6f9677538d26968b76fbe5c8`,
ветка `refactoring-structure`. Код приложения в рамках аудита не менялся.

**Итог: 46 решений соответствуют согласованному объёму, 6 соответствуют частично,
3 имеют ограничения подтверждения. Безусловная приёмка всех 55 решений пока
не подтверждена.** Подробности и приоритеты: [итоговый аудит](FINAL_ARCHITECTURE_AUDIT.md).

Эта редакция заменяет матрицу от 17 декабря по прежнему снимку. Исторический
документ доступен в Git. Старые утверждения о 132 тестах, 218 чанках и
PreserveOrder как активном переранжировании к текущей версии не применяются.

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
| Q3 | Совместимость | Ч | Маршруты, CLI, Compose и JSONL сохранены; HTTP smoke прошёл. При допустимом top_k=1 новое расширение контекста возвращает ложный отказ: A01. | app/application/retrieval.py; app/presentation/schemas/ask.py | A01: HTTP-контрпример; scripts.smoke |
| Q4 | Исправить дефекты исходных аудитов | С | Исправления прежних F01–F12 сохранены и защищены контрактными тестами. Новые A01–A05 не объявлены устранёнными. | app/application/; app/infrastructure/ | contract/test_regressions.py; contract/test_snapshots.py; contract/test_checkpoint_failures.py; contract/test_server_logging.py |
| Q5 | Модель пользователя и прав | С | AccessGrant отделён от SearchScope; поиск сужает права. В Bootstrap используется trusted-local. Аутентификация и полная авторизация всех HTTP-операций были отложены. | app/domain/access.py; app/bootstrap/factory.py | unit/test_policy.py |
| Q6 | Независимые корпуса | С | Ключ документа включает corpus_id. Зеркальный источник связан с корпусом, абсолютный путь служит диагностикой. | app/infrastructure/persistence/sqlite/revisions.py; documents.py | contract/test_revisions.py; contract/test_snapshots.py |
| Q7 | Документ и редакция | С | Документ и редакция разделены, chunks привязаны к revisions, повтор не дублирует содержимое. | app/infrastructure/persistence/sqlite/schema.sql; revisions.py | contract/test_revisions.py; contract/test_jobs.py |
| Q8 | Исторический поиск | Ч | SQL выбирает редакцию по as_of; период полуоткрытый. При промахе AnswerQuestion проверяет готовность по текущей дате вместо as_of: A02. | app/application/answering.py; app/infrastructure/persistence/sqlite/knowledge.py | contract/test_revisions.py; A02: временная БД |
| Q9 | Оригиналы, извлечённый текст и фрагменты | С | Оригиналы, parser-neutral ExtractedDocument, blocks.json и поисковые окна разделены. Извлечение загрузок сохраняется отдельно. | app/domain/content.py; app/infrastructure/cache/uploads.py | unit/test_parsing_contract.py |
| Q10 | Владелец и видимость | С | owner не выводится из порядка visibility. HTTP и подготовленный индекс принимают его независимо. | app/infrastructure/index_models.py; app/application/jobs.py | contract/test_revisions.py; integration/test_startup.py |
| Q11 | Мягкое удаление, восстановление, очистка | С | Мягкое удаление, возврат отсутствующего файла и ручное удаление различаются. Offline purge очищает управляемые оригиналы и производные данные с проверкой общих ссылок. | app/infrastructure/persistence/sqlite/documents.py; app/infrastructure/storage/snapshots.py | contract/test_snapshots.py; contract/test_jobs.py |
| Q12 | Дедупликация SHA-256 | С | ParsingCache использует хеш байтов, формат, версии и параметры. Переименование не запускает совместимое извлечение повторно. | app/infrastructure/cache/parsing.py; uploads.py | unit/test_parsing_contract.py; integration/test_startup.py |
| Q13 | Точные координаты | Ч | Страницы, refs, PDF-области, XLSX-диапазоны сохраняются; заголовки имеют собственные источники. Эвристика может ошибочно связать геометрически разные таблицы: A03. | app/infrastructure/parsing/index_export.py; structure.py | contract/test_structure_import.py; A03: две разные таблицы |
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
| Q28 | Сборка контекста | Ч | Есть версии, родительские блоки, продолжения таблиц, взаимодополнение и бюджет. Отбрасывание группы при малом top_k теряет основной источник: A01; происхождение заголовков зависит от A03. | app/application/retrieval.py | contract/test_structural_context.py; A01/A03 |
| Q29 | Отдельная проверка ответа | С | render отделён от генерации и проверяет допустимые ссылки/used. Он не подтверждает смысл и не распознаёт текстовый отказ при missing=false. Это граница согласованного начального валидатора. | app/application/validation.py; metrics.py | unit/test_answer.py; test_answers.py |
| Q30 | Собственная оркестрация | С | Оркестрация написана на Python через небольшие компоненты без обязательного фреймворка RAG. | app/application/; pyproject.toml | architecture/test_layers.py |
| Q31 | Специализированные репозитории | С | Репозитории и query adapters специализированы. Application использует узкие reader, lifecycle, publication и checkpoint contracts. | app/application/catalog.py; documents.py; evaluation.py; app/infrastructure/persistence/sqlite/ | test_documents.py; contract/test_checkpoint_failures.py |
| Q32 | Unit of Work | С | publish_batch задаёт границу Unit of Work. SQLite фиксирует всю партию и ссылку на snapshot вместе. | app/application/documents.py; app/infrastructure/persistence/sqlite/documents.py | contract/test_snapshots.py |
| Q33 | Строгая публикация | С | Публикация строгая. Подготовленные файлы неизменяемы, старая версия восстанавливается по SQL-pointer. Неиспользуемые оригиналы собираются после отказа. | app/application/ingestion.py; app/infrastructure/parsing/folder.py | unit/test_import_pipeline.py; contract/test_snapshots.py |
| Q34 | Файловое хранилище | С | Originals и Snapshots отделяют файлы от SQL. Прикладной сценарий работает через CorpusSource и идентификатор снимка. | app/infrastructure/storage/; app/application/ingestion.py | contract/test_snapshots.py |
| Q35 | Разделение чтения и записи | С | Catalog query adapter и Documents не связаны наследованием. HTTP использует сценарии, старые CLI-методы делегируют чтение. | app/infrastructure/persistence/sqlite/catalog.py; documents.py; app/application/catalog.py | test_documents.py |
| Q36 | Асинхронный ввод-вывод | Ч | AsyncClient, to_thread для поиска/SQLite, отдельный PDF-процесс. В POSIX timeout завершает только непосредственный процесс, а не дерево: A04. | app/infrastructure/ai/llm.py; app/infrastructure/jobs/process.py | integration/test_process_lifetime.py; A04: POSIX-ветвь по коду |
| Q37 | Единое состояние заданий | С | Общий JobState, сохраняемые попытки и времена. Есть терминальная отмена, поздние результаты не возвращают отменённую работу в succeeded. | app/domain/jobs.py; app/application/evaluation.py; app/infrastructure/persistence/sqlite/tasks.py | contract/test_checkpoint_failures.py |
| Q38 | Очередь и исполнение | С | Сохранение входа предшествует 202. JobStore отделён от обработчиков, supervisor повторяет финализацию и подбирает оставшиеся без владельца задания. | app/application/jobs.py; app/bootstrap/factory.py | contract/test_jobs.py; contract/test_checkpoint_failures.py |
| Q39 | Идемпотентность повторов | С | Повтор принятого ID после commit не создаёт редакции или chunks. Повторный клиентский POST создаёт новый логический документ по действующему контракту. | app/infrastructure/persistence/sqlite/revisions.py; documents.py | contract/test_jobs.py |
| Q40 | Кеширование как компонент | С | Кеш ответов, Docling-разбора и извлечения загрузок выделен в infrastructure/cache. Несовместимое или изменённое содержимое не переиспользуется. | app/infrastructure/cache/ | unit/test_policy.py; unit/test_parsing_contract.py |
| Q41 | Стандарт кода | С | Python 3.12, uv, UTF-8, LF, Ruff Format, сортировка импортов и предел строки 100 закреплены. | pyproject.toml; .gitattributes; uv.lock | Ruff/format |
| Q42 | Строгая типизация | С | ty проверяет app, scripts и tests. Устранены несовместимые test doubles, уточнены Answerer и IndexStats. | pyproject.toml; app/application/ports.py | ty |
| Q43 | Документация кода | Ч | Модули и публичные методы покрыты docstrings и Ruff. Более широкое правило плана «у функций» выполнено не полностью: 58 callable definitions без docstrings, включая 27 __init__; A05. | app/application/retrieval.py; app/infrastructure/parsing/structure.py | AST-перечень в verification |
| Q44 | Ориентиры сложности | С | Обязательные C901≤10, ветвления≤12 и строка≤100 проходят. Ориентиры размера допускают мотивированные исключения; актуальный перечень и обоснование ниже. | pyproject.toml | Ruff; AST-перечень в verification |
| Q45 | TDD и характеризующие тесты | П | Наблюдавшиеся новые дефекты воспроизводились до исправлений, регрессии сохранены. Конечный Git-снимок не доказывает red→green каждого исторического шага. | tests/contract/; git history | Процессное подтверждение ограничено |
| Q46 | Уровни тестирования | С | Есть unit, integration, contract, architecture, реальные процессы/HTTP и JS. 163 Python-теста и 2 JS-теста прошли; отдельно выполнен HTTP smoke. | tests/ | 163 Python + 2 JS; scripts.smoke |
| Q47 | Покрытие с ветвями | С | app 91,53%, Domain 100%, Application 94,11%, Infrastructure 88,95%, Presentation 92,42%; все пороги CI пройдены. | pyproject.toml; .github/workflows/ci.yml | coverage run/report |
| Q48 | Структурированные события | С | JSON-события с request_id/job_id, длительностями и кодами; штатный access log без query string. Оценочные полные трассы являются явным локальным артефактом, не штатным логом. | app/infrastructure/observability/events.py; scripts/start.py | contract/test_server_logging.py; contract/test_corpus_runner.py |
| Q49 | Обязательные проверки CI | П | Workflow содержит lint/types/layers/coverage/Docker smoke и отдельную реальную модель. Локальные проверки и HTTP smoke прошли; Docker недоступен, удалённая матрица ОС в аудите не запускалась. | .github/workflows/ci.yml | verification; свежий Docker не выполнен |
| Q50 | Логические коммиты | С | Conventional Commits в refactoring-structure, docs/adr и глоссарий игнорируются. Этот аудит не публикует изменения. | .gitignore; git history | git log; git check-ignore |
| Q51 | Чистая схема без переноса | С | Чистая БД создаётся отдельно; неподдерживаемая старая схема отвергается без удаления файла. chunk_context добавляется совместимо в версию 2; старые записи не переписываются автоматически. | app/infrastructure/persistence/sqlite/database.py; schema.sql | contract/test_revisions.py |
| Q52 | Идентичность документа | С | Явный ID сохраняется в корпусе. Изменённые байты дают редакцию. Переименование без явной связи даёт новый источник, результат разбора можно переиспользовать. | app/infrastructure/parsing/inventory.py; folder.py; app/infrastructure/persistence/sqlite/revisions.py | integration/test_startup.py |
| Q53 | Расширение API | С | corpus_id/as_of необязательны, repeat сохраняет их; restore отдельно, незащищённого HTTP purge нет. Семантика исторического miss ограничена A02, синтаксис API сохранён. | app/presentation/api/; app/application/evaluation.py | contract/test_revisions.py; contract/test_jobs.py |
| Q54 | Три спорных контракта | С | Регистр вопроса сохраняется в кеше, одиночные заголовки Markdown индексируются, одинаковые ID независимых корпусов не сталкиваются. | app/application/answering.py; app/infrastructure/parsing/uploads.py | contract/test_regressions.py; contract/test_revisions.py |
| Q55 | Порядок работ и контроль этапов | П | Исторические этапы 0–6 имеют приёмку и коммиты. В текущем снимке обнаружены A01–A05 и не пройден свежий Docker smoke; безоговорочное завершение плана не подтверждено. | Локальный план; текущая матрица; итоговый аудит | Проверки этого аудита и ограничения ниже |

## Исключения Q44 и состояние SOLID

Из восьми функций длиннее 50 физических строк две относятся к сборке приложения:
create_app (126) и lifespan (88). Состав зависимостей и ресурсный lifecycle
остаются одной точкой Bootstrap. CorpusConverter.convert (86) и document_blocks
(53) реализуют последовательную сериализацию/обход одного преобразования.
SQLitePublication._upsert (64) содержит преимущественно SQL и параметры.

Новые исключения: chunks_from_blocks (61) связывает flush, локаторы и таблицы;
export_document (58) последовательно проверяет доверие к артефактам и отображает
их в индекс; _complementary_order (59) реализует одну стратегию выбора контекста.
Это объяснение исключений ориентиров размера, не утверждение об идеальной
простоте. Последний компонент целесообразно разделить при следующем изменении
стратегии, сохранив поведенческие тесты. Единственный модуль длиннее 400 строк:
`app/infrastructure/persistence/sqlite/documents.py`, 401 строка с развёрнутым SQL.

Направление зависимостей и заменяемые порты соблюдены. Конкретные дефекты
контекста и исторической диагностики перечислены в аудите; прохождение
типизатора не устраняет их. Независимость Domain, ручная DI и отдельные
операции чтения/записи подтверждены текущими проверками.

## Свежие проверки

| Проверка | Результат |
| --- | --- |
| Ruff, форматирование, ty, scripts.check_layers | Пройдены |
| Python tests | 163 passed, 62,10 с, без пропусков |
| JavaScript tests | 2 passed |
| Coverage app / Domain / Application / Infrastructure / Presentation | 91,53 / 100,00 / 94,11 / 88,95 / 92,42% |
| Локальный HTTP smoke | Пройден на временной демо-БД, включая выгрузку 51 вопроса |
| Новые диагностические контрпримеры | A01–A03 воспроизведены отдельно; рабочий код и тестовый набор не менялись |
| Docker smoke | Не выполнен: Docker Desktop Linux Engine недоступен |
| Удалённый CI, Linux runtime, визуальный UI, нагрузка | Не запускались в аудите |
| Реальная LLM / повторный OCR | Не запускались; предыдущие измерения качества цитируются отдельно |

Числа качества 38/40 и 16/24 относятся к
[последнему оценочному отчёту](evaluation/context-v2/REPORT.md), а не к новому
прогону этого аудита. Они не доказывают выполнение либо нарушение всех
архитектурных принципов.

Машиночитаемые подтверждения:
[проверки и хеши кода](audits/final-architecture-verification.json),
[диагностические результаты](audits/final-architecture-reproductions.json).
Исправления A01–A05 не выполнялись: текущая задача ограничена аудитом и
актуализацией документов. Исходные PDF, рабочая БД и .env не изменены.
