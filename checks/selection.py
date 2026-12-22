"""Export unlabelled skill requests or grade an independent selector's JSON answer."""

from __future__ import annotations

import argparse
import importlib.util
import json
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LABELS: list[str] = [
    "none",
    "using-adaptorch",
    "adaptorch-verify",
    "adaptorch-pr-guard",
    "adaptorch-dag-plan",
    "adaptorch-synthesize",
]


def _load_frontmatter() -> Any:
    path = Path(__file__).resolve().with_name("frontmatter.py")
    spec = importlib.util.spec_from_file_location("_adaptorch_frontmatter_selection", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("frontmatter_unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_FRONTMATTER = _load_frontmatter()


def cases() -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(
        (ROOT / "checks/selection.json").read_text(encoding="utf-8")
    )
    if len(data) < 30 or [q["id"] for q in data] != list(range(1, len(data) + 1)):
        raise ValueError("Missing or repeated case")
    if len({q["prompt"] for q in data}) != len(data):
        raise ValueError("Duplicate prompt")
    if {q["expected"] for q in data} != set(LABELS):
        raise ValueError("Incomplete label set")
    return data


def score(answers: Any, data: list[dict[str, Any]]) -> dict[str, Any]:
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


def main() -> None:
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
        fields, _body = _FRONTMATTER.parse_skill_frontmatter(path.read_text(encoding="utf-8"))
        info = (
            f"location: skills/{name}/SKILL.md"
            if args.names_only
            else f"description: {fields['description']}"
        )
        print(f"name: {name}\n{info}")
    print("\nUSER REQUESTS")
    for row in data:
        print(row["id"], row["prompt"])


if __name__ == "__main__":
    main()
