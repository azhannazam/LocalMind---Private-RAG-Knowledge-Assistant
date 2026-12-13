"""Compares the judge model with a person (TSD 13.6): draw judgements, label them, measure agreement.

    cd backend
    python ../evaluation/label_claims.py draw ../evaluation/results/<run>.json
    python ../evaluation/label_claims.py label --name "Your name"
    python ../evaluation/label_claims.py report

The judge's verdict is never shown while labelling.
"""

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    sys.path[:0] = [
        str(Path(__file__).resolve().parents[1] / "backend"),
        str(Path(__file__).resolve().parents[1]),
    ]

from evaluation.metrics import agreement

LABELS = Path(__file__).resolve().parent / "human_labels.jsonl"


def judgements(run: dict[str, Any]) -> list[dict[str, Any]]:
    """Every (claim, text) pair the judge decided. Word-for-word matches need no judge."""
    found = []
    for item in run["items"]:
        sources = {source["number"]: source for source in item["retrieved"]["sources"]}
        for claim in item["scores"].get("claims", []):
            pairs = [([pair["marker"]], pair["judgement"]) for pair in claim["pairs"]]
            if claim["context"]:
                pairs.append((sorted(sources), claim["context"]))
            for numbers, judgement in pairs:
                if judgement["method"] != "VERBATIM":
                    texts = [
                        f"{sources[n]['document']} — {sources[n]['location']}\n{sources[n]['text']}"
                        for n in numbers
                    ]
                    found.append(
                        {
                            "question_key": item["question_key"],
                            "question": item["question"],
                            "claim": claim["text"],
                            "sources": numbers,
                            "text": "\n\n".join(texts),
                            "judge": judgement["supported"],
                            "method": judgement["method"],
                        }
                    )
    return found


def draw(run: dict[str, Any], count: int, seed: int) -> list[dict[str, Any]]:
    """Half supported and half not, as far as there are enough: errors of both kinds have to show."""
    chance = random.Random(seed)
    groups = [[j for j in judgements(run) if j["judge"] is verdict] for verdict in (False, True)]
    for group in groups:
        chance.shuffle(group)
    rejected = groups[0][: max(count // 2, count - len(groups[1]))]
    accepted = groups[1][: count - len(rejected)]
    chosen = [
        {**entry, "weight": round(len(group) / len(part), 4)}
        for group, part in zip(groups, (rejected, accepted), strict=True)
        for entry in part
    ]
    chance.shuffle(chosen)
    origin = {"run": run["retrieval_config"]["name"], "judge_model": run["judge_model"]}
    return [{**origin, **entry, "person": None, "labelled_by": None} for entry in chosen]


def read() -> list[dict[str, Any]]:
    return [json.loads(line) for line in LABELS.read_text(encoding="utf-8").splitlines() if line.strip()]


def write(entries: list[dict[str, Any]]) -> None:
    lines = "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in entries)
    LABELS.write_text(lines, encoding="utf-8", newline="\n")


def label(name: str, review: bool) -> None:
    """`review` goes through labels of others as well, for example those an assistant proposed."""
    entries = read()
    for number, entry in enumerate(entries, start=1):
        if entry["person"] is not None and (not review or entry["labelled_by"] == name):
            continue
        print(f"\n{'=' * 80}\n{number} of {len(entries)}\n\n{entry['text']}\n\n{'-' * 80}")
        print(f"Question: {entry['question']}\nClaim:    {entry['claim']}")
        answer = ""
        while answer not in ("y", "n", "q"):
            answer = input("Does the text support the whole claim? [y/n, q to stop] ").strip().lower()
        if answer == "q":
            return
        entry["person"], entry["labelled_by"] = answer == "y", name
        write(entries)


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the judge model against a person.")
    commands = parser.add_subparsers(dest="command", required=True)
    drawing = commands.add_parser("draw")
    drawing.add_argument("run", type=Path)
    drawing.add_argument("--count", type=int, default=40)
    drawing.add_argument("--seed", type=int, default=13)
    labelling = commands.add_parser("label")
    labelling.add_argument("--name", required=True)
    labelling.add_argument("--review", action="store_true", help="also go through labels made by others")
    commands.add_parser("report")
    args = parser.parse_args()
    if args.command == "draw":
        if LABELS.is_file() and any(entry["person"] is not None for entry in read()):
            print(f"{LABELS.name} already contains labels. Move it away first.")
            return 1
        write(draw(json.loads(args.run.read_text(encoding="utf-8")), args.count, args.seed))
    elif args.command == "label":
        label(args.name, args.review)
    else:
        done = [entry for entry in read() if entry["person"] is not None]
        labels = [(entry["judge"], entry["person"]) for entry in done]
        print(json.dumps(agreement(labels, [entry["weight"] for entry in done]), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
