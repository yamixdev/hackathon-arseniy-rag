# OCR русских сканов в Windows

Проверено 11 декабря 2026 года на Windows с Python 3.12 и PyMuPDF. Набор для замера: 32 PDF по маскам SCAN_*.pdf и Дог_*.pdf, 283 страницы.

## Выбранный вариант: встроенный OCR Windows, `Windows.Media.Ocr` через pip-пакет `winsdk`

**Почему:** русский OCR-пакет уже стоит в системе (`OcrEngine.available_recognizer_languages` → `en-US`, **`ru`**), модель лежит в `C:\Windows\OCR\ru-ru\MsOcrRes.orp` (242 КБ).
Не нужны бинарники, админские права, UAC и сеть. Скорость: **0.53 с/страница**, качество печатного русского хорошее (см. сэмпл).

## Установка (без администратора)

```powershell
$py = "$env:TEMP\rag-probe-venv\Scripts\python.exe"
& $py -m ensurepip --upgrade     # в uv-venv pip отсутствует по умолчанию
& $py -m pip install winsdk pymupdf
```
Ставится `winsdk-1.0.0b10-cp312-cp312-win_amd64.whl` (12 МБ), UAC-запросов не было. Критерий успеха: `['en-US', 'ru']` в `OcrEngine.available_recognizer_languages`.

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
            raise RuntimeError(
                "Нет ru-пакета OCR: Параметры > Язык и регион > Русский > Доп. компоненты"
            )
        _local.engine = e
    return e


async def _png_to_bitmap(png: bytes):
    s = InMemoryRandomAccessStream()
    w = DataWriter(s.get_output_stream_at(0))
    w.write_bytes(png)
    await w.store_async()
    await w.flush_async()
    w.detach_stream()
    s.seek(0)
    return await (await BitmapDecoder.create_async(s)).get_software_bitmap_async()


async def _ocr_png(png: bytes) -> str:
    bmp = await _png_to_bitmap(png)
    res = await _engine().recognize_async(bmp)
    return "\n".join(line.text for line in res.lines)


def ocr_page(pdf_path: str, page_no: int = 0, dpi: int = 200) -> str:
    """OCR одной страницы скана. page_no: с нуля."""
    doc = pymupdf.open(pdf_path)
    try:
        png = doc[page_no].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY).tobytes("png")
    finally:
        doc.close()
    return asyncio.run(_ocr_png(png))
```
Параллельно: `ThreadPoolExecutor(max_workers=4).map(lambda a: ocr_page(*a), jobs)`: безопасно (движок на поток).

## Замеры (200 dpi, grayscale, render + bitmap + OCR)

| Что | Время |
|---|---|
| Создание движка (`try_create_from_language`) / первый вызов (cold start) | **29 мс** / **722 мс** |
| Среднее на страницу, 1 поток (8 стр.) | **531 мс** (warm, стр. 1: ~525–535 мс) |
| Среднее на страницу, 4 потока | **290 мс** |
| Итого 283 страницы | **~2.5 мин** в 1 поток, **~1.4 мин** в 4 потока |

300 dpi проверено: **хуже**: 474 мс против 302 мс на OCR и текст чуть грязнее («тленуемое» вместо «именуемое»).
Grayscale даёт побайтово тот же текст, что RGB, но рендер дешевле (213 мс против ~360 мс).

## Оценка качества

В одноколоночных договорах распознавание обычно сохраняет порядок строк.
Печати поверх заголовков, знак номера и таблицы дают больше ошибок.
Проверьте реквизиты и номера договоров по оригинальной странице перед демо.

Из 32 PDF, попавших в Windows-замер, один договор на 10 страниц уже имел
текстовый слой. Для индекса 31 оставшийся файл занимает 273 страницы.

## Офлайн

**Да, полностью офлайн.** `winsdk`: локальная WinRT-обёртка, OCR-модель системная (`C:\Windows\OCR\ru-ru\MsOcrRes.orp`), сеть при распознавании не используется, первого скачивания модели нет.
Состояние пакета без админа не проверить: `Get-WindowsCapability -Online` → «The requested operation requires elevation».

## Запасной план (если ru-пакета на другой машине нет)

1. **Tesseract portable** (не тестировался: не понадобился): `winget install --scope user UB-Mannheim.TesseractOCR` (вероятно, потребует UAC; в неинтерактивной сессии может упасть) либо zip с GitHub UB-Mannheim + `rus.traineddata` из `tessdata_fast`;
   затем `pytesseract` с `lang="rus"`, `--psm 6`. Ожидаемо ~1–2 с/страницу, в 2–4 раза медленнее.
2. **RapidOCR + кириллица**: `cyrillic_PP-OCRv3_rec` onnx + dict, прописать `Rec.model_path` и `Rec.rec_keys_path`.
   Дефолтная 1.4.4: только zh/en, поэтому и давала латинскую абракадабру.

## Подводные камни

- **В uv-venv нет pip** → `python -m ensurepip --upgrade`, иначе `No module named pip`.
- **Один `OcrEngine` на несколько потоков падает**: `OSError: [WinError -2147467260] Операция прервана`. Лечится
  thread-local движком (в сниппете учтено).
- `winsdk` помечен deprecated (замена: `winrt-runtime` + `winrt-Windows.Media.Ocr` и др.), но `1.0.0b10` имеет
  готовый cp312-wheel и работает; API идентичен.
- Нужен тег `"ru"`, не `"ru-RU"`. 300 dpi не помогает, а вредит: брать 200 dpi + grayscale.
- `recognize_async` возвращает плоский список строк без абзацев; порядок чтения в одноколоночных договорах
  корректный, таблицы «схлопываются» в строки без границ ячеек. `OcrEngine.max_image_dimension` = 10000 px.
