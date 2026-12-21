"""Export unlabelled skill requests or grade an independent selector's JSON answer."""

import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABELS = [
    "none",
    "using-adaptorch",
    "adaptorch-verify",
    "adaptorch-pr-guard",
    "adaptorch-dag-plan",
    "adaptorch-synthesize",
]


def cases():
    data = json.loads((ROOT / "checks/selection.json").read_text(encoding="utf-8"))
    if len(data) < 30 or [q["id"] for q in data] != list(range(1, len(data) + 1)):
        raise ValueError("Missing or repeated case")
    if len({q["prompt"] for q in data}) != len(data):
        raise ValueError("Duplicate prompt")
    if {q["expected"] for q in data} != set(LABELS):
        raise ValueError("Incomplete label set")
    return data


def score(answers, data):
    if not isinstance(answers, list) or len(answers) != len(data):
        raise ValueError("Supply exactly one integer per request")
    if any(type(n) is not int or not 0 <= n < len(LABELS) for n in answers):
        raise ValueError("Invalid choice")
    miss = [
        q["id"]
        for q, n in zip(data, answers, strict=True)
        if q["expected"] != LABELS[n]
    ]
    false = sum(
        q["expected"] == "none" and n != 0 for q, n in zip(data, answers, strict=True)
    )
    return {
        "correct": len(data) - len(miss),
        "total": len(data),
        "missed": miss,
        "false_triggers": false,
        "expected": Counter(q["expected"] for q in data),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--score", type=Path)
    parser.add_argument("--names-only", action="store_true")
    args = parser.parse_args()
    data = cases()
    if args.score:
        result = score(json.loads(args.score.read_text(encoding="utf-8")), data)
        print(json.dumps(result, ensure_ascii=False))
        return
    for name in sorted(LABELS[1:]):
        path = ROOT / "skills" / name / "SKILL.md"
        info = path.read_text(encoding="utf-8").splitlines()[2]
        if args.names_only:
            info = f"location: skills/{name}/SKILL.md"
        print(f"name: {name}\n{info}")
    print("\nUSER REQUESTS")
    for row in data:
        print(row["id"], row["prompt"])


if __name__ == "__main__":
    main()
