# Documents: связи, ответственность и границы адаптеров

> Исторический разбор до исправлений D01–D03. Все три находки закрыты:
> [реализация и регрессионные проверки](DOCUMENTS_DECOUPLING.md).
> Ниже сохранены исходные доказательства и рекомендации.

## Вывод

В `Documents` есть избыточная связанность и локальное нарушение SRP:
SQL-адаптер одновременно управляет файловой очисткой оригиналов, снимков
и кешей. Второй существенный участок: UploadHandler получает настройки кеша
через внутренний объект `documents.db.path`. Эти места стоит разделить.

Само участие Documents в импорте и обработке загрузки оправдано общей
ответственностью записи документов. Поисковые запросы выполняет отдельный
Knowledge. Атомарная запись документа и задания загрузки также оправдана;
разделять её на независимые транзакции нельзя.

Это целевой разбор текущего кода, а не новый полный аудит 55 решений.
Прежние A01–A05 здесь не переоткрываются. Новые рекомендации относятся
к дальнейшему уточнению границ компонентов. Код приложения не изменён.

## Метод и границы

Использован существующий `graphify-out/graph.json`, затем проверены исходники
SQLite-адаптеров, прикладных сценариев, FolderSource/FolderPublisher,
UploadHandler, bootstrap и файловых хранилищ. Расширение запроса взято
из словаря графа: documents, import, publish, search, jobs, catalog,
publication, purge. Обход BFS, узел Documents, глубина 1.

Динамические связи уточнены по коду сборки. Граф сам по себе не доказывает
нарушение SRP: он объединяет вызовы, импорты, методы и выведенные связи.
Например, обход со словом import автоматически выбрал контекст import
и показал только 19 соседей-импортёров; для полного подсчёта прочитаны
все рёбра узла. INFERRED-связи не приняты за подтверждённые вызовы.

## Что означают 82 связи

| Соседи узла Documents | Число |
| --- | ---: |
| Тесты | 39 |
| Собственный модуль, методы и описание | 16 |
| Другие узлы app | 21 |
| Узлы scripts | 6 |
| Всего | 82 |

Это число соседних узлов, не число независимых подсистем или клиентов.
Из рёбер 70 помечены EXTRACTED, 12 INFERRED. По типам: calls 34,
imports 19, uses 12, method 14, references/contains/rationale_for по одному.
Непосредственные импорты класса в рабочем app находятся в трёх файлах:
factory.py, parsing/folder.py и jobs/parser.py. Ещё три импортёра являются CLI.
Application не импортирует конкретный SQLite Documents.

Невзвешенная степень 82 не является достаточным основанием объявить класс
«god object». Вывод ниже основан на независимых причинах изменения кода.

## Трассировка сценариев

### Импорт и публикация

1. [ImportCorpus.run](../app/application/ingestion.py#L94) вызывает review,
   convert, stage, затем publisher.publish и только после него activate.
2. [FolderPublisher.publish](../app/infrastructure/parsing/folder.py#L148)
   передаёт подготовленные документы и snapshot в Documents.import_documents.
3. [Documents.import_documents](../app/infrastructure/persistence/sqlite/documents.py#L253)
   открывает одну транзакцию, передаёт SQLitePublication в publish_batch
   и в этой же транзакции сохраняет corpus_publications.snapshot_path.
4. [publish_batch](../app/application/documents.py#L38) проверяет непустую
   партию и уникальность ID, вызывает upsert и retire_missing.
5. [SQLitePublication.upsert](../app/infrastructure/persistence/sqlite/documents.py#L312)
   обновляет метаданные и вызывает
   [revisions.publish](../app/infrastructure/persistence/sqlite/revisions.py#L18).
   Последний сохраняет редакцию и фрагменты на переданном соединении.

Здесь связь нужна для единой границы commit. SQLitePublication уже выделен
отдельным классом; 405 строк модуля не равны размеру одного класса Documents.

Дополнительная связанность находится в
[FolderSource.review/recover](../app/infrastructure/parsing/folder.py#L69):
источник подготовки сам создаёт Database/Documents ради сужения прав,
сборки мусора и чтения active_snapshot. Подготовка источника поэтому знает
о конкретном способе публикации и восстановлении SQL-состояния.

### Публикация и поиск

Путь данных:

`Documents / SQLitePublication → revisions.publish → chunks → FTS-триггеры`.

Путь запроса:

`Search / AnswerQuestion → Retriever → Knowledge.search → chunks_fts`.

[Триггеры schema.sql](../app/infrastructure/persistence/sqlite/schema.sql#L74)
обновляют FTS при изменениях chunks.
[Knowledge.search](../app/infrastructure/persistence/sqlite/knowledge.py#L177)
сам читает индекс, применяет область доступа и дату.
[Bootstrap](../app/bootstrap/factory.py#L58) создаёт Knowledge и Documents
отдельно и передаёт Knowledge в Search/AnswerQuestion.

Поиск не вызывает Documents. У них общая модель хранения, а не единая
оркестрация поиска. Исключение по ответственности:
[Documents.rebuild_search](../app/infrastructure/persistence/sqlite/documents.py#L289)
выполняет обслуживание FTS, переданное reindex-обработчику из bootstrap.

### Фоновые загрузки

1. [Jobs.upload](../app/application/jobs.py#L113) валидирует вход, сохраняет
   оригинал и вызывает узкий UploadStore.queue_upload.
2. [Documents.queue_upload](../app/infrastructure/persistence/sqlite/documents.py#L151)
   одной транзакцией создаёт документ со статусом indexing и pending-job.
3. Jobs получает задание через JobStore и вызывает обработчик.
   [UploadHandler](../app/infrastructure/jobs/parser.py#L28) читает оригинал,
   проверяет хеш, извлекает/переиспользует текст, создаёт chunks и вызывает
   Documents.finish_upload.
4. [finish_upload](../app/infrastructure/persistence/sqlite/documents.py#L198)
   публикует редакцию, только пока документ ещё indexing.
5. [SQLiteJobs.finish](../app/infrastructure/persistence/sqlite/tasks.py#L88)
   сверяет результат с состоянием документа и сохраняет итог задания.

Прикладной Jobs использует UploadStore/JobStore и переданные обработчики,
а не SQLite-класс. Однако UploadHandler связан с конкретным Documents
и извлекает через него путь базы для создания собственного кеша.

## Находки и приоритеты

### D01, P2: файловая очистка внутри SQL-адаптера

Источник: [Documents.collect](../app/infrastructure/persistence/sqlite/documents.py#L105).

Метод создаёт Originals, Snapshots и UploadedContentCache, обходит файлы,
вычисляет корень снимков через snapshot.parent.parent, удаляет оригиналы,
правит сохранённые индексы/манифесты и обслуживает SQL-очереди мусора.
Причины изменения здесь независимы: SQL-схема документов, структура каталогов,
формат снимков и политика кеширования. Это подтверждённое смешение обязанностей.

Файловые операции выполняются внутри Database.transaction с BEGIN IMMEDIATE.
Изолированная проверка на временной SQLite-базе перехватывала вызов
Originals.path и пробовала получить write reservation через второе соединение
с timeout=0. Во всех трёх вызовах получено `database is locked`; после collect
новая транзакция успешно открылась. Временный каталог удалён.
Результат сохранён локально в graphify-out/documents-collection-probe.json.

Это подтверждает удержание write reservation во время файловых операций.
Оно не измеряет длительность очистки на рабочем корпусе и не доказывает
потерю данных. Offline-контракт снижает эксплуатационный риск, но не убирает
смешение причин изменения и трудность изолированного тестирования.

Рекомендация: выделить ArtifactCollector, оставить SQL-адаптеру учёт кандидатов,
проверку ссылок и подтверждение очистки. Файловые удаления передавать отдельным
операциям хранилищ. Сохранить повторяемость и очереди garbage/artifact_garbage.
Первый вариант должен сохранить offline-контракт. Для будущей online-очистки
нужно отдельно решить гонку между проверкой ссылок и удалением; простое
вынесение unlink за транзакцию само по себе недостаточно.

### D02, P2: обработчик извлечения зависит от устройства репозитория

Источник: [UploadHandler.__init__/__call__](../app/infrastructure/jobs/parser.py#L23).

Параметр documents типизирован конкретным SQLite Documents. На строке 35
обработчик создаёт UploadedContentCache(self.documents.db.path), хотя для
публикации ему нужна только finish_upload. Это скрытая дополнительная
зависимость от внутреннего устройства чужого адаптера. Замена репозитория
или способа хранения кеша требует изменения обработчика парсинга.

Рекомендация: передавать операцию завершения загрузки либо узкий контракт
публикатора и отдельно готовый кеш. Создавать их в composition root.
Для FolderSource аналогично передавать операции восстановления/чтения snapshot
и сужения прав вместо создания Database/Documents внутри источника.
Это локальная проблема заменяемости адаптеров; направление зависимостей
Domain/Application при этом не нарушено.

### D03, P3: вспомогательные роли увеличивают поверхность Documents

[get/list_documents](../app/infrastructure/persistence/sqlite/documents.py#L25)
делегируют Catalog ради совместимости;
[rebuild_search](../app/infrastructure/persistence/sqlite/documents.py#L289)
занимается обслуживанием индекса. После выделения очистки класс всё ещё
объединяет публикацию корпуса, lifecycle документа, загрузку и FTS maintenance.

Рекомендация: сначала перенести rebuild_search в IndexMaintenance, а read-side
клиентов подключать напрямую к Catalog. Совместимые обёртки можно оставить
тонкими. При росте класса выделить SQL-публикатор корпуса и upload-команды,
сохранив общий UoW. Не требуется создавать отдельный сервис для каждого метода.

## Что следует сохранить

- queue_upload должен атомарно записывать документ и задание. Две записи
  относятся к одному сценарию принятия загрузки.
- Редакции, chunks и pointer опубликованного snapshot должны фиксироваться
  одной транзакцией; дробление классов не должно дробить этот commit.
- Application уже использует узкие Publication, CorpusPublisher, UploadStore,
  DocumentLifecycle, CatalogReader и Retriever. Полная замена этих границ
  не требуется.
- Политики периодов и доступа находятся в Domain; поиск и пакетная оценка
  не перенесены в Documents.

## Проверка обходов Documents

Поиск отличительных операций `INSERT OR IGNORE INTO garbage` и команды
FTS `VALUES ('rebuild')` не обнаружил их дублирования вне Documents.
Участки очистки уже делегируют физические операции Originals/Snapshots;
проблема в месте координации и владении зависимостями.

SQLiteJobs.finish обращается к статусу documents напрямую. Это отдельная
проверка завершения загрузки в SQL-адаптере заданий, а не повторная реализация
публикации. Её связь с upload-state нужно сохранить при разделении компонентов.

Сообщество Documents названо «Документы и каталог SQLite» и не выдаёт
чужой потребляющий сервис за центральный узел. Но часть остальных сообществ
отражает тесты и ссылки в документации; их названия не определяют модульные
границы приложения.

## Проверки и изменения этой задачи

- scripts.check_layers: пройден.
- tests/architecture/test_layers.py: 3 passed.
- Изолированная проверка writer reservation при collect: подтверждена.
- graphify callers Documents: rg agrees; просмотрены фактические места вызова.
- graphify-out/ добавлена в .gitignore, git check-ignore подтверждает правило.
- Полный pytest, LLM-оценка и нагрузочная проверка не запускались.
- Приложение не изменено; работающая база, PDF и .env не затрагивались.

Архитектурный guard проверяет направления импортов и циклы, но не SRP внутри
одного инфраструктурного модуля. Его успешный результат совместим с D01–D03.
Следующий приоритет: D01, затем D02; D03 можно объединить с небольшим
последующим разделением адаптеров.
