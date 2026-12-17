"""Run the five local corpus probes against an existing index without a provider."""

import argparse
import asyncio
import json
from pathlib import Path

from app.application.answering import AnswerQuestion
from app.application.metrics import Reference, Trace
from app.application.models import AskCommand
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.knowledge import Knowledge, terms


async def measure(path: Path, questions: Path, labels: Path) -> list[dict]:
    """Measure without printing prompts, retrieved text or generated answers."""
    store = Knowledge(Database(path))
    expected = json.loads(labels.read_text(encoding="utf-8"))
    results = []
    for line in questions.read_text(encoding="utf-8-sig").splitlines():
        item = json.loads(line)
        trace = Trace()
        runner = AnswerQuestion(store, tokenize=terms, trace=trace.record)
        answer = await runner.answer(AskCommand(item["question"]), evaluation=True)
        reference = Reference(**expected[str(item["id"])])
        results.append({"id": item["id"], **trace.evaluate(answer, reference)})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", type=Path, required=True)
    parser.add_argument("--questions", type=Path, default=Path("examples/corpus-questions.jsonl"))
    parser.add_argument("--labels", type=Path, default=Path("examples/corpus-probes.json"))
    args = parser.parse_args()
    if not args.db_path.is_file():
        parser.error("Database does not exist")
    print(json.dumps(asyncio.run(measure(args.db_path, args.questions, args.labels)), indent=2))
