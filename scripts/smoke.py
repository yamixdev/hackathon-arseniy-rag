import argparse
import json
from urllib.request import Request, urlopen


def request(base_url: str, path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    with urlopen(
        Request(base_url.rstrip("/") + path, data=data, headers=headers), timeout=10
    ) as response:
        return json.load(response)


def main() -> None:
    parser = argparse.ArgumentParser(description="Проверка демо через работающий HTTP-сервер.")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    base_url = args.url
    health = request(base_url, "/api/health")
    assert health["index"]["documents"] >= 4
    assert health["index"]["chunks"] >= 4

    questions = [
        ("Какие тарифы на абонентское обслуживание?", None, "demo-service", 2),
        ("Как настроить датчик уровня топлива?", None, "demo-equipment", 4),
        (
            "Каков срок действия договора СмартАгро 2025 года?",
            "smartagro",
            "demo-contract-smartagro",
            5,
        ),
    ]
    for question, company, doc_id, page in questions:
        answer = request(base_url, "/api/ask", {"question": question, "company": company})
        assert answer["status"] == "ok", answer["status"]
        assert any(
            source["doc_id"] == doc_id and source["page"] == page and source["section"]
            for source in answer["sources"]
        )
        assert "[1]" in answer["answer_md"]

    comparison = request(
        base_url,
        "/api/ask",
        {"question": "Сравни сроки действия договоров обслуживания 2024 и 2025 года"},
    )
    assert {source["doc_id"] for source in comparison["sources"]} == {
        "demo-contract-arsenal",
        "demo-contract-smartagro",
    }

    for question, company, status in (
        ("Каков срок действия договора Арсенала 2024 года?", "smartagro", "no_answer"),
        ("Какая погода в Тамбове завтра?", None, "no_answer"),
        ("Сколько стоит?", None, "clarification"),
    ):
        answer = request(base_url, "/api/ask", {"question": question, "company": company})
        assert answer["status"] == status
        assert answer["sources"] == []

    print("HTTP: health, тарифы, оборудование, договор, сравнение, фильтр, отказ и уточнение.")


if __name__ == "__main__":
    main()
