"""Exercise the public HTTP contract against a running isolated service."""

import argparse
import json
from time import monotonic, sleep
from urllib.request import Request, urlopen
from uuid import uuid4


def request(base_url: str, path: str, payload: dict | None = None) -> dict:
    """Send one bounded JSON request to the selected service."""
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    with urlopen(
        Request(base_url.rstrip("/") + path, data=data, headers=headers), timeout=10
    ) as response:
        return json.load(response)


def check_evaluation(base_url: str) -> None:
    """Validate the expected public response of this smoke scenario."""
    question = "Какие тарифы  на\nабонентское обслуживание?"
    rows = [{"id": number, "question": question} for number in range(1, 52)]
    payload = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows).encode()
    boundary = uuid4().hex
    start = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="smoke.jsonl"\r\n'
        "Content-Type: application/x-ndjson\r\n\r\n"
    ).encode()
    body = start + payload + f"\r\n--{boundary}--\r\n".encode()
    with urlopen(
        Request(
            base_url + "/api/evaluations",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        ),
        timeout=10,
    ) as response:
        assert response.status == 202
        run_id = json.load(response)["id"]

    path = "/api/evaluations/" + run_id
    deadline = monotonic() + 15
    while (status := request(base_url, path))["status"] == "running":
        assert monotonic() < deadline, status
        sleep(0.1)
    assert status["status"] == "completed" and status["processed"] == 51 and status["errors"] == 0
    with urlopen(base_url + path + "/results", timeout=10) as response:
        assert "attachment" in response.headers["Content-Disposition"]
        result = [json.loads(line) for line in response.read().decode().splitlines()]
    assert len(result) == len(rows)
    for received, expected in zip(result, rows, strict=True):
        assert received["id"] == expected["id"] and received["question"] == expected["question"]
        assert "550 рублей" in received["answer"] and received["sources_found"]
        assert not received["error"]


def main() -> None:
    """Run the demo scenarios and validate their public responses."""
    parser = argparse.ArgumentParser(description="Проверка демо через работающий HTTP-сервер.")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    base_url = args.url.rstrip("/")
    with urlopen(base_url + "/", timeout=10) as response:
        html = response.read().decode()
        assert 'id="chat-form"' in html and 'id="evaluation-form"' in html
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
        "demo-contract-mielta",
        "demo-contract-smartagro",
    }

    for question, company, status in (
        ("Каков срок действия договора Миэлты 2024 года?", "smartagro", "no_answer"),
        ("Какая погода в Тамбове завтра?", None, "no_answer"),
        ("Сколько стоит?", None, "clarification"),
    ):
        answer = request(base_url, "/api/ask", {"question": question, "company": company})
        assert answer["status"] == status
        assert answer["sources"] == []

    check_evaluation(base_url)
    print(
        "HTTP: health, тарифы, оборудование, договор, сравнение, фильтр, отказ,"
        " уточнение и экспорт 51 вопроса."
    )


if __name__ == "__main__":
    main()
