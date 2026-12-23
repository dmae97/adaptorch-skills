"""Classify supplied test observations. No runner, repository or network access."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

MAX_BYTES = 65536
MAX_COUNT = 1_000_000
MAX_IDS = 1000
REQUIRED: frozenset[str] = frozenset({"recorded", "current", "runner", "exit_code", "counts"})
SCOPE: frozenset[str] = frozenset({"requested_ids", "passed_ids"})
COUNTS: frozenset[str] = frozenset({"total", "passed", "failed", "skipped", "errors"})
_RUNNERS: frozenset[str] = frozenset({"completed", "timeout", "unavailable", "error"})
_HEX_RE = re.compile(r"[0-9a-f]+")
_CASE_ID_RE = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,127}")


class Invalid(ValueError):
    """Only constant reason codes are safe to report."""


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise Invalid("duplicate_key")
        result[key] = value
    return result


def reject_number(_value: str) -> Any:
    raise Invalid("invalid_number")


def require_snapshot(snapshot: Any) -> dict[str, str]:
    if not isinstance(snapshot, dict) or snapshot.keys() != {"revision", "diff_sha256"}:
        raise Invalid("invalid_snapshot")
    validated: dict[str, str] = {}
    for field, lengths in (("revision", (40, 64)), ("diff_sha256", (64,))):
        value = snapshot[field]
        if (
            not isinstance(value, str)
            or len(value) not in lengths
            or not _HEX_RE.fullmatch(value)
            or not value.strip("0")
        ):
            raise Invalid("invalid_snapshot")
        validated[field] = value
    return validated


def case_ids(values: Any) -> set[str]:
    if not isinstance(values, list) or len(values) > MAX_IDS:
        raise Invalid("invalid_ids")
    if any(not isinstance(value, str) or not _CASE_ID_RE.fullmatch(value) for value in values):
        raise Invalid("invalid_ids")
    ids = set(values)
    if len(ids) != len(values):
        raise Invalid("duplicate_id")
    return ids


def _verdict_from_validated(
    recorded: dict[str, str],
    current: dict[str, str],
    runner: str,
    code: int | None,
    counts: dict[str, int] | None,
    *,
    scoped: bool,
    missing: int,
) -> dict[str, Any]:
    def outcome(verdict: str, reason: str) -> dict[str, Any]:
        return {
            "verdict": verdict,
            "reason": reason,
            "scope": "requested" if scoped else "observed",
            "counts": counts,
            "missing_count": missing if scoped else None,
        }

    if recorded != current:
        return outcome("inconclusive", "stale")
    if runner != "completed":
        return outcome("environment_error", runner)
    if counts is None or code is None:
        return outcome("inconclusive", "missing_observation")
    if counts["errors"]:
        return outcome("environment_error", "runner_errors")
    if counts["failed"]:
        if code == 0:
            return outcome("inconclusive", "contradictory_exit")
        return outcome("fail", "test_failure")
    if counts["total"] == 0:
        return outcome("inconclusive", "no_tests")
    if counts["passed"] == 0:
        return outcome("inconclusive", "all_skipped")
    if code != 0:
        return outcome("inconclusive", "unexplained_exit")
    if missing or (not scoped and counts["skipped"]):
        return outcome("inconclusive", "coverage_gap")
    return outcome("pass", "observed_pass")


def classify(data: Any) -> dict[str, Any]:
    """Validate all fields before evaluating the current observation."""
    if not isinstance(data, dict) or data.keys() not in (REQUIRED, REQUIRED | SCOPE):
        raise Invalid("invalid_shape")
    recorded = require_snapshot(data["recorded"])
    current = require_snapshot(data["current"])
    runner = data["runner"]
    if not isinstance(runner, str) or runner not in _RUNNERS:
        raise Invalid("invalid_runner")
    code = data["exit_code"]
    if code is not None and (type(code) is not int or not 0 <= code <= 255):
        raise Invalid("invalid_exit")
    counts = data["counts"]
    if counts is not None and (
        not isinstance(counts, dict)
        or counts.keys() != COUNTS
        or any(type(n) is not int or not 0 <= n <= MAX_COUNT for n in counts.values())
        or counts["total"] != sum(counts[k] for k in COUNTS - {"total"})
    ):
        raise Invalid("invalid_counts")

    scoped = "requested_ids" in data
    missing = 0
    if scoped:
        requested = case_ids(data["requested_ids"])
        passed = case_ids(data["passed_ids"])
        if not requested or counts is None or len(passed) != counts["passed"]:
            raise Invalid("invalid_scope")
        missing = len(requested - passed)

    return _verdict_from_validated(
        recorded,
        current,
        runner,
        code,
        counts,
        scoped=scoped,
        missing=missing,
    )


def invalid(reason: str) -> dict[str, Any]:
    return {
        "verdict": "invalid",
        "reason": reason,
        "scope": None,
        "counts": None,
        "missing_count": None,
    }


def evaluate(raw: bytes) -> dict[str, Any]:
    """Decode one UTF-8 JSON document and return a data-minimal verdict."""
    if len(raw) > MAX_BYTES:
        return invalid("too_large")
    try:
        obj = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=unique_fields,
            parse_float=reject_number,
            parse_constant=reject_number,
        )
        return classify(obj)
    except Invalid as exc:
        return invalid(str(exc))
    except (ValueError, RecursionError):
        return invalid("invalid_json")


def main(args: list[str]) -> int:
    if args in (["--help"], ["-h"]):
        print("usage: python tools/evidence.py --input FILE  (use - for stdin)")
        return 0
    if len(args) != 2 or args[0] != "--input":
        result = invalid("usage")
    else:
        try:
            if args[1] == "-":
                raw = sys.stdin.buffer.read(MAX_BYTES + 1)
            else:
                with Path(args[1]).open("rb") as stream:
                    raw = stream.read(MAX_BYTES + 1)
            result = evaluate(raw)
        except OSError:
            result = invalid("read_error")
    print(json.dumps(result, sort_keys=True))
    verdict = result["verdict"]
    if verdict == "pass":
        return 0
    if verdict == "fail":
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
