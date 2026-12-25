"""Combine manually reviewed facts with deterministic multi-source retrieval metrics."""

import argparse
import hashlib
import json
from math import ceil
from pathlib import Path
from statistics import median


def rows(path: Path) -> list[dict]:
    """Read one UTF-8 JSON object per line."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def text_digest(path: Path) -> str:
    """Bind text content while accepting Git's CRLF/LF checkout conversion."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def locations(gold: list[dict], runs: list[dict], documents: dict, stage: str) -> dict:
    """Count any and complete location hits without conflating multi-source labels."""
    counts = {
        "any_question_hit": 0,
        "all_question_locations_hit": 0,
        "matched_locations": 0,
        "expected_locations": 0,
    }
    for label, run in zip(gold, runs, strict=True):
        if label["expected_status"] != "ok":
            continue
        expected = {(documents[s["document"]]["doc_id"], s["page"]) for s in label["sources"]}
        stages = {
            "candidates_at_8": run["candidates"][:8],
            "candidates_at_50": run["candidates"],
            "evidence": run["evidence"],
            "citations": run["answer"]["sources"],
        }
        actual = {(s["doc_id"], s["page"]) for s in stages[stage]}
        matched = expected & actual
        counts["any_question_hit"] += bool(matched)
        counts["all_question_locations_hit"] += expected <= actual
        counts["matched_locations"] += len(matched)
        counts["expected_locations"] += len(expected)
    return counts


def summarize(gold: list[dict], runs: list[dict], reviews: list[dict], documents: dict) -> dict:
    """Check review alignment before reporting fact judgments and location-only signals."""
    if not gold or not len(gold) == len(runs) == len(reviews):
        raise ValueError("Missing or duplicate questions, results or reviews")
    if len({g["id"] for g in gold}) != len(gold):
        raise ValueError("Duplicate gold identifiers")
    for label, run, review in zip(gold, runs, reviews, strict=True):
        if not label["id"] == run["id"] == review["id"]:
            raise ValueError("Question order or identifiers do not match")
        if (
            label["question"] != run["question"]
            or label["expected_status"] != review["expected_status"]
            or run["answer"]["status"] != review["actual_status"]
            or len(label["required_facts"]) != len(review["facts_supported"])
        ):
            raise ValueError("Review no longer describes the corresponding run or gold")
        if any(type(value) is not bool for value in review["facts_supported"]):
            raise ValueError("Fact reviews must be explicit booleans")
        source_ids = {source["id"] for source in run["answer"]["sources"]}
        if not set(review["invalid_source_ids"]) <= source_ids:
            raise ValueError("Review references an absent citation")
        expected_full = (
            run["answer"]["status"] == "no_answer"
            if label["expected_status"] == "no_answer"
            else run["answer"]["status"] == "ok"
            and all(review["facts_supported"])
            and not review["invalid_source_ids"]
            and not review["unsupported_extra_claim"]
        )
        if review["fully_correct"] != expected_full:
            raise ValueError("Full-answer verdict contradicts the fact and citation review")
    positives = [
        (g, r, v)
        for g, r, v in zip(gold, runs, reviews, strict=True)
        if g["expected_status"] == "ok"
    ]
    durations = sorted(run["duration_ms"] for run in runs)
    result = {
        "questions": len(gold),
        "answerable": len(positives),
        "unanswerable": len(gold) - len(positives),
        "full_correct": sum(v["fully_correct"] for v in reviews),
        "full_correct_answerable": sum(v["fully_correct"] for _, _, v in positives),
        "false_refusals": sum(r["answer"]["status"] == "no_answer" for _, r, _ in positives),
        "correct_abstentions": sum(
            v["fully_correct"] for v in reviews if v["expected_status"] == "no_answer"
        ),
        "supported_facts": sum(sum(v["facts_supported"]) for v in reviews),
        "required_facts": sum(len(v["facts_supported"]) for v in reviews),
        "citation_sources": sum(len(r["answer"]["sources"]) for r in runs),
        "invalid_citation_sources": sum(len(v["invalid_source_ids"]) for v in reviews),
        "generation_errors": sum(bool(r["answer"]["generation_error"]) for r in runs),
        "llm_calls": sum(
            any(e["event"] == "generation_finished" for e in r["events"]) for r in runs
        ),
        "total_pipeline_seconds": round(sum(durations) / 1000, 3),
        "median_pipeline_ms": round(median(durations), 2),
        "p95_pipeline_ms": durations[ceil(0.95 * len(durations)) - 1],
    }
    for stage in ("candidates_at_8", "candidates_at_50", "evidence", "citations"):
        result[stage] = locations(gold, runs, documents, stage)
    return result


def main() -> None:
    """Read existing manual reviews; never ask an LLM to manufacture grades."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--runs-dir", type=Path, required=True)
    parser.add_argument("--reviews", type=Path, required=True)
    parser.add_argument("--review-context", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    context = json.loads(args.review_context.read_text(encoding="utf-8"))
    if context["hash_normalization"] != "utf8_lf":
        raise ValueError("Unsupported review hash normalization")
    checked = {
        args.gold: context["gold_sha256"],
        args.catalog: context["catalog_sha256"],
        args.reviews: context["reviews_sha256"],
        **{
            args.runs_dir / f"{phase}.jsonl": digest
            for phase, digest in context["runs_sha256"].items()
        },
    }
    if any(text_digest(path) != digest for path, digest in checked.items()):
        raise ValueError("Reviews are bound to different run, gold or catalog content")
    reviews = rows(args.reviews)
    gold = rows(args.gold)
    documents = json.loads(args.catalog.read_text(encoding="utf-8"))["documents"]
    result = {
        phase: summarize(
            gold,
            rows(args.runs_dir / f"{phase}.jsonl"),
            [review for review in reviews if review["phase"] == phase],
            documents,
        )
        for phase in sorted({review["phase"] for review in reviews})
    }
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
