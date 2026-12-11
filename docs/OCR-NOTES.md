# OCR русских сканов — итог разведки (Windows)

Дата: 2026-12-11. Python 3.12 (`%TEMP%\rag-probe-venv`), pymupdf. Корпус: `C:\Users\admin\Desktop\команда 1\RAG\` — **32 PDF** (`SCAN_*.pdf` + `Дог_*.pdf`), **283 страницы**, 200–400 dpi.

## Выбранный вариант: встроенный OCR Windows — `Windows.Media.Ocr` через pip-пакет `winsdk`

**Почему:** русский OCR-пакет уже стоит в системе (`OcrEngine.available_recognizer_languages` → `en-US`, **`ru`**), модель лежит в `C:\Windows\OCR\ru-ru\MsOcrRes.orp` (242 КБ).
Не нужны бинарники, админские права, UAC и сеть. Скорость — **0.53 с/страница**, качество печатного русского хорошее (см. сэмпл).

## Установка (без администратора)

```powershell
$py = "$env:TEMP\rag-probe-venv\Scripts\python.exe"
& $py -m ensurepip --upgrade     # в uv-venv pip отсутствует по умолчанию
& $py -m pip install winsdk pymupdf
```
Ставится `winsdk-1.0.0b10-cp312-cp312-win_amd64.whl` (12 МБ), UAC-запросов не было. Критерий успеха — `['en-US', 'ru']` в `OcrEngine.available_recognizer_languages`.

## Рабочий сниппет

```python
import asyncio, threading
import pymupdf
from winsdk.windows.media.ocr import OcrEngine
from winsdk.windows.globalization import Language
from winsdk.windows.graphics.imaging import BitmapDecoder
from winsdk.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

_local = threading.local()
def _engine():
    """OcrEngine НЕ потокобезопасен -> свой экземпляр на каждый поток."""
    e = getattr(_local, "engine", None)
    if e is None:
        e = OcrEngine.try_create_from_language(Language("ru"))
        if e is None:
            raise RuntimeError("Нет ru-пакета OCR: Параметры > Язык и регион > Русский > Доп. компоненты")
        _local.engine = e
    return e

async def _png_to_bitmap(png: bytes):
    s = InMemoryRandomAccessStream()
    w = DataWriter(s.get_output_stream_at(0)); w.write_bytes(png)
    await w.store_async(); await w.flush_async(); w.detach_stream(); s.seek(0)
    return await (await BitmapDecoder.create_async(s)).get_software_bitmap_async()

async def _ocr_png(png: bytes) -> str:
    bmp = await _png_to_bitmap(png)
    res = await _engine().recognize_async(bmp)
    return "\n".join(line.text for line in res.lines)

def ocr_page(pdf_path: str, page_no: int = 0, dpi: int = 200) -> str:
    """OCR одной страницы скана. page_no — с нуля."""
    doc = pymupdf.open(pdf_path)
    try:
        png = doc[page_no].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY).tobytes("png")
    finally:
        doc.close()
    return asyncio.run(_ocr_png(png))
```
Параллельно: `ThreadPoolExecutor(max_workers=4).map(lambda a: ocr_page(*a), jobs)` — безопасно (движок на поток).

## Замеры (200 dpi, grayscale, render + bitmap + OCR)

| Что | Время |
|---|---|
| Создание движка (`try_create_from_language`) / первый вызов (cold start) | **29 мс** / **722 мс** |
| Среднее на страницу, 1 поток (8 стр.) | **531 мс** (warm, стр. 1: ~525–535 мс) |
| Среднее на страницу, 4 потока | **290 мс** |
| Итого 283 страницы | **~2.5 мин** в 1 поток, **~1.4 мин** в 4 потока |

300 dpi проверено — **хуже**: 474 мс против 302 мс на OCR и текст чуть грязнее («тленуемое» вместо «именуемое»).
Grayscale даёт побайтово тот же текст, что RGB, но рендер дешевле (213 мс против ~360 мс).

## Качество: страница 1 `Дог_202408090000_129359ПО_004.pdf`

```
S К ЗЕМ Я Р В ЕР Н У Т Договор поставки М2129З59ПО
392030 Г. ТАМБОВ
09 августа 2024 г.
УЛЛ7РOЖАЕНАЯ.2Л
г. Тамбов
Общество с ограниченной ответственностью “ТН-ГРУПП” (Генеральный директор Урюпин Сергей
Сергеевич, действующий на основании Устава), именуемое в дальнейшем ”Поставщик”, с одной стороны, и
ИНДИВИДУАЛЬНЫЙ ПРЕДПРИНИМАТЕЛЬ ТУЛЬСКИЙ ВАЛЕРИЙ ВЛАДИМИРОВИЧ, именуемое в
дальнейшем ”Покупатель”, с другой стороны, совместно именуемые ”Стороны”, заклочили настоящий договор
о нижеследующем:
1. ПРЕДМЕТ ДОГОВОРА
1.1 По настоящему Договору Поставщик обязуется осуществить поставку оборудования, а Покупатель обязуется
принять и оплатить указанное оборудование.
Перечень, количество, стоимость оборудования, сроки и порядок поставок, сроки осуществления платежей
указываются в оформляемых сторонами Приложениях N21 (Спецификациях), являющихся неотъемлемой частью
```
Первые 4 строки — текст печати/штампа поверх шапки; его портит любой OCR. На другой странице (`SCAN_...128896МО`)
текст почти без ошибок: «заключили», «Муниципальное казенное учреждение…» — верно. Вывод: **для RAG годится**;
`№` часто становится `N2`/`М1`, редкие опечатки («заклочили») на embeddings/BM25 влияют слабо.

## Офлайн

**Да, полностью офлайн.** `winsdk` — локальная WinRT-обёртка, OCR-модель системная (`C:\Windows\OCR\ru-ru\MsOcrRes.orp`), сеть при распознавании не используется, первого скачивания модели нет.
Состояние пакета без админа не проверить: `Get-WindowsCapability -Online` → «The requested operation requires elevation».

## Запасной план (если ru-пакета на другой машине нет)

1. **Tesseract portable** (не тестировался — не понадобился): `winget install --scope user UB-Mannheim.TesseractOCR` (вероятно, потребует UAC; в неинтерактивной сессии может упасть) либо zip с GitHub UB-Mannheim + `rus.traineddata` из `tessdata_fast`;
   затем `pytesseract` с `lang="rus"`, `--psm 6`. Ожидаемо ~1–2 с/страницу, в 2–4 раза медленнее.
2. **RapidOCR + кириллица**: `cyrillic_PP-OCRv3_rec` onnx + dict, прописать `Rec.model_path` и `Rec.rec_keys_path`.
   Дефолтная 1.4.4 — только zh/en, поэтому и давала латинскую абракадабру.

## Подводные камни

- **В uv-venv нет pip** → `python -m ensurepip --upgrade`, иначе `No module named pip`.
- **Один `OcrEngine` на несколько потоков падает**: `OSError: [WinError -2147467260] Операция прервана`. Лечится
  thread-local движком (в сниппете учтено).
- `winsdk` помечен deprecated (замена — `winrt-runtime` + `winrt-Windows.Media.Ocr` и др.), но `1.0.0b10` имеет
  готовый cp312-wheel и работает; API идентичен.
- Нужен тег `"ru"`, не `"ru-RU"`. 300 dpi не помогает, а вредит — брать 200 dpi + grayscale.
- `recognize_async` возвращает плоский список строк без абзацев; порядок чтения в одноколоночных договорах
  корректный, таблицы «схлопываются» в строки без границ ячеек. `OcrEngine.max_image_dimension` = 10000 px.
