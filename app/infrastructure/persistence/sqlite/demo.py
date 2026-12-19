"""Synthetic records for offline demonstrations."""

from app.infrastructure.index_models import IndexedChunk, IndexedDocument

DEMO_DOCUMENTS = [
    IndexedDocument(
        id="demo-service",
        title="Демо: абонентское обслуживание",
        source_path="demo-service",
        doc_type="regulation",
        visibility=["shared"],
        pages=2,
        chunks=[
            IndexedChunk(
                page=2,
                section="Тарифы",
                text="Тариф «Стандарт» для абонентского обслуживания стоит 550 рублей в месяц "
                "и включает техподдержку и SIM-карту. Тариф «Базовый» стоит 250 рублей в месяц.",
            ),
        ],
    ),
    IndexedDocument(
        id="demo-equipment",
        title="Демо: настройка оборудования",
        source_path="demo-equipment",
        doc_type="manual",
        visibility=["shared"],
        pages=4,
        chunks=[
            IndexedChunk(
                page=4,
                section="Калибровка",
                text="Для настройки датчика уровня топлива выключите питание контроллера. "
                "После подключения датчика включите питание и запустите калибровку.",
            ),
        ],
    ),
    IndexedDocument(
        id="demo-contract-mielta",
        title="Демо: договор Миэлты",
        source_path="demo-contract-mielta",
        doc_type="contract",
        visibility=["mielta"],
        pages=3,
        chunks=[
            IndexedChunk(
                page=3,
                section="Срок действия",
                text="Договор обслуживания Миэлты 2024 года действует 12 месяцев.",
            ),
        ],
    ),
    IndexedDocument(
        id="demo-contract-smartagro",
        title="Демо: договор СмартАгро",
        source_path="demo-contract-smartagro",
        doc_type="contract",
        visibility=["smartagro"],
        pages=5,
        chunks=[
            IndexedChunk(
                page=5,
                section="Срок действия",
                text="Договор обслуживания СмартАгро 2025 года действует 24 месяца.",
            ),
        ],
    ),
]
