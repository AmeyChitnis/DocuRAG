"""Measure retrieval quality, answer content and abstention for each search mode."""

import argparse
import json
import tempfile
from pathlib import Path
from statistics import mean

from crawler import SAMPLE_URL, Passage
from metrics import hit_at_k, is_relevant, ndcg_at_k, precision_at_k, reciprocal_rank
from search import Index, answer_question, sample_passages

K = 4


def load_jsonl(path):
    with open(path, encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def evaluate_mode(index, passages, questions, mode):
    rows = []
    for case in questions:
        retrieved = index.retrieve(case["question"], mode)
        urls = [passage.url for passage in retrieved]
        result = answer_question(index, case["question"], mode, allow_model=False)
        row = {"id": case["id"], "kind": case["kind"], "refused": result["insufficient"], "urls": urls}
        if case["gold"]:
            total = sum(is_relevant(passage.url, case["gold"]) for passage in passages)
            answer = result["answer"].lower()
            row |= {
                "hit": hit_at_k(urls, case["gold"], K),
                "rr": reciprocal_rank(urls, case["gold"]),
                "precision": precision_at_k(urls, case["gold"], K),
                "ndcg": ndcg_at_k(urls, case["gold"], K, total),
                "contains": float(not result["insufficient"]
                                  and all(word in answer for word in case["must_contain"])),
            }
        rows.append(row)
    return rows


def summarise(rows):
    answerable = [row for row in rows if "hit" in row]
    unanswerable = [row for row in rows if "hit" not in row]
    summary = {
        f"hit@{K}": mean(row["hit"] for row in answerable),
        "mrr": mean(row["rr"] for row in answerable),
        f"precision@{K}": mean(row["precision"] for row in answerable),
        f"ndcg@{K}": mean(row["ndcg"] for row in answerable),
        "answer_contains": mean(row["contains"] for row in answerable),
        "false_refusal_rate": mean(row["refused"] for row in answerable),
        "correct_refusal_rate": mean(row["refused"] for row in unanswerable) if unanswerable else 0.0,
    }
    return {name: round(value, 3) for name, value in summary.items()}


def by_kind(rows):
    kinds = sorted({row["kind"] for row in rows if "hit" in row})
    return {kind: round(mean(row["hit"] for row in rows if row["kind"] == kind and "hit" in row), 3)
            for kind in kinds}


def print_table(results):
    names = list(next(iter(results.values()))["summary"])
    print(f"{'metric':<22}" + "".join(f"{mode:>10}" for mode in results))
    for name in names:
        print(f"{name:<22}" + "".join(f"{results[mode]['summary'][name]:>10.3f}" for mode in results))
    print(f"\nhit@{K} by question kind")
    for kind in next(iter(results.values()))["by_kind"]:
        print(f"  {kind:<20}" + "".join(f"{results[mode]['by_kind'][kind]:>10.3f}" for mode in results))


def check(results, baseline_path, tolerance):
    baseline = json.loads(Path(baseline_path).read_text())
    failures = []
    for mode, old in baseline.items():
        for name, value in old["summary"].items():
            new = results[mode]["summary"][name]
            worse = new > value + tolerance if "false_refusal" in name else new < value - tolerance
            if worse:
                failures.append(f"{mode} {name}: {value:.3f} -> {new:.3f}")
    for failure in failures:
        print("REGRESSION", failure)
    return not failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", default="eval/corpus.jsonl", help="Frozen crawl from snapshot.py.")
    parser.add_argument("--questions", default="eval/questions.jsonl")
    parser.add_argument("--save", help="Write the full results to this JSON file.")
    parser.add_argument("--check", help="Fail if any metric is worse than this baseline JSON.")
    parser.add_argument("--tolerance", type=float, default=0.02)
    options = parser.parse_args()

    if Path(options.corpus).exists():
        passages = [Passage(**row) for row in load_jsonl(options.corpus)]
    else:
        print(f"{options.corpus} not found, using the bundled sample. Run snapshot.py first.")
        passages = sample_passages()
    questions = load_jsonl(options.questions)

    with tempfile.TemporaryDirectory() as directory:
        index = Index(Path(directory) / "eval.sqlite3")
        index.replace(passages, SAMPLE_URL, "eval")
        results = {}
        for mode in ("keyword", "vector", "hybrid"):
            rows = evaluate_mode(index, passages, questions, mode)
            results[mode] = {"summary": summarise(rows), "by_kind": by_kind(rows), "rows": rows}

    print_table(results)
    if options.save:
        Path(options.save).write_text(json.dumps(results, indent=2, ensure_ascii=False))
    if options.check:
        raise SystemExit(0 if check(results, options.check, options.tolerance) else 1)