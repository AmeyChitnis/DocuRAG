"""Evaluate retrieval, citation content, and abstention against the Python tutorial."""

import argparse
from pathlib import Path
import tempfile

from crawler import SAMPLE_URL, crawl
from search import Index, answer_question, sample_passages

CASES = [
    ("What is the difference between list.append() and list.extend()?",
     "datastructures.html", ("append", "extend")),
    ("Is the stop value included in range()?",
     "controlflow.html", ("range",)),
    ("How do I handle a ValueError with try and except?",
     "errors.html", ("valueerror", "except")),
    ("What is the weather forecast for Berlin tomorrow?", None, ()),
    ("Can list.append upload files to an S3 bucket?", None, ()),
]


def evaluate(index):
    success = True
    for mode in ("hybrid", "vector", "keyword"):
        print(f"\n{mode.upper()}")
        for question, page, fragments in CASES:
            result = answer_question(index, question, mode, allow_model=False)
            answer = result["answer"].lower()
            if page:
                passed = (not result["insufficient"]
                          and any(page in item["url"] for item in result["sources"])
                          and all(fragment in answer for fragment in fragments))
            else:
                passed = result["insufficient"] and not result["sources"]
            success &= passed
            print(f"  {'PASS' if passed else 'FAIL'}  {question}")
            if not passed:
                print(f"        {result['answer']}")
    return success


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Crawl the current public tutorial before evaluating.")
    options = parser.parse_args()
    if options.live:
        passages = crawl(SAMPLE_URL, 15, lambda **event: print(event.get("current") or event["message"], flush=True))
    else:
        passages = sample_passages()
    with tempfile.TemporaryDirectory() as directory:
        index = Index(Path(directory) / "eval.sqlite3")
        index.replace(passages, SAMPLE_URL, "live" if options.live else "sample")
        raise SystemExit(0 if evaluate(index) else 1)
