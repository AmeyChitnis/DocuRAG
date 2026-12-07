"""Crawl the Python tutorial once and freeze it, so evaluation runs on the same text every time."""

import argparse
import dataclasses
import json
from pathlib import Path

from crawler import SAMPLE_URL, crawl

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=SAMPLE_URL)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--out", default="eval/corpus.jsonl")
    options = parser.parse_args()
    passages = crawl(options.url, options.limit, lambda **event: print(event.get("current") or event["message"]))
    out = Path(options.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as file:
        for passage in passages:
            file.write(json.dumps(dataclasses.asdict(passage), ensure_ascii=False) + "\n")
    print(f"Saved {len(passages)} passages from {len({p.url.split('#')[0] for p in passages})} pages to {out}")