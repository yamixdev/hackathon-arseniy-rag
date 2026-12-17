from fastapi.testclient import TestClient

from app.bootstrap.config import Settings
from app.main import create_app


def test_upload_search_reindex_and_delete(tmp_path):
    settings = Settings(db_path=tmp_path / "kb.db")
    with TestClient(create_app(settings)) as client:
        upload = client.post(
            "/api/documents",
            files={
                "file": ("sample.md", "# Настройка\nКалибровка датчика включает проверку питания.")
            },
            data={"visibility": "mielta"},
        )
        assert upload.status_code == 202
        doc_id = upload.json()["doc_id"]
        doc = client.get(f"/api/documents/{doc_id}").json()
        assert doc["status"] == "indexed"
        assert doc["sections"] == [{"title": "Настройка", "page": None}]
        assert client.get("/api/documents?company=smartagro").json() == {"items": [], "total": 0}
        assert client.get("/api/documents?q=sample").json()["total"] == 1

        data = {"question": "Как провести калибровку датчика?", "company": "mielta"}
        answer = client.post("/api/ask", json=data).json()
        assert answer["status"] == "ok"
        assert answer["sources"][0]["doc_id"] == doc_id
        assert answer["sources"][0]["page"] is None

        task = client.post("/api/reindex")
        assert task.status_code == 202
        status = client.get(f"/api/reindex/{task.json()['task_id']}").json()
        assert status["status"] == "completed"
        assert client.post("/api/ask", json=data).json()["status"] == "ok"

        assert client.delete(f"/api/documents/{doc_id}").status_code == 204
        assert client.get(f"/api/documents/{doc_id}").status_code == 404
        assert client.post("/api/ask", json=data).status_code == 503


def test_upload_rejects_unrecognized_company_and_bad_encoding(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "kb.db"))) as client:
        unrecognized = client.post(
            "/api/documents",
            files={"file": ("notes.txt", "Text")},
            data={"visibility": "typo"},
        )
        assert unrecognized.status_code == 400
        binary = client.post("/api/documents", files={"file": ("notes.txt", b"\xff")})
        assert binary.status_code == 400
        assert client.get("/api/documents").json()["total"] == 0


def test_pdf_upload_uses_physical_page_number(tmp_path):
    from io import BytesIO

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    pdf = PdfWriter()
    pdf.add_blank_page(200, 200)
    page = pdf.add_blank_page(200, 200)
    name = NameObject
    page[name("/Resources")] = DictionaryObject(
        {
            name("/Font"): DictionaryObject(
                {
                    name("/F1"): DictionaryObject(
                        {
                            name("/Type"): name("/Font"),
                            name("/Subtype"): name("/Type1"),
                            name("/BaseFont"): name("/Helvetica"),
                        }
                    )
                }
            )
        }
    )
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 10 100 Td (Calibrate the pressure sensor.) Tj ET")
    page[name("/Contents")] = content
    output = BytesIO()
    pdf.write(output)

    with TestClient(create_app(Settings(db_path=tmp_path / "kb.db"))) as client:
        upload = client.post(
            "/api/documents", files={"file": ("sample.pdf", output.getvalue(), "application/pdf")}
        )
        assert upload.status_code == 202
        doc = client.get("/api/documents/" + upload.json()["doc_id"]).json()
        assert doc["status"] == "indexed"
        assert doc["pages"] == 2

        answer = client.post("/api/ask", json={"question": "Calibrate pressure sensor"}).json()
        assert answer["status"] == "ok"
        assert answer["sources"][0]["page"] == 2
        assert answer["sources"][0]["section"] is None
