"""Convert JUnit XML reports into evidence.py verdicts with Git snapshot checks."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any, NoReturn

MAX_XML_BYTES = 2 * 1024 * 1024
MAX_XML_CASES = 100_000
MAX_SNAPSHOT_BYTES = 16 * 1024
MAX_IDS_FILE_BYTES = 256 * 1024

_UNSAFE_XML_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_NON_ID_CHAR_RE = re.compile(r"[^A-Za-z0-9_.:-]+")
_NON_NEG_INT_RE = re.compile(r"^[0-9]{1,10}$")
_VALID_ID_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}")
_RETRY_TAGS: frozenset[str] = frozenset({"flakyFailure", "flakyError"})
_NOT_RUN: frozenset[str] = frozenset({"notrun", "disabled", "skipped", "suppressed"})
_RUNNERS: frozenset[str] = frozenset({"completed", "timeout", "unavailable", "error"})


def _load_evidence() -> Any:
    path = Path(__file__).resolve().with_name("evidence.py")
    spec = importlib.util.spec_from_file_location("_adaptorch_evidence", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("evidence_unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_EVIDENCE = _load_evidence()


class _InvalidInput(ValueError):
    """Fixed reason code safe to print without leaking XML or paths."""


class _JsonArgParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise _InvalidInput("usage")


def _parse_non_neg_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    text = raw.strip()
    if not _NON_NEG_INT_RE.fullmatch(text):
        raise _InvalidInput("inconsistent_junit")
    value = int(text)
    if value > _EVIDENCE.MAX_COUNT:
        raise _InvalidInput("inconsistent_junit")
    return value


def _case_id(name: str) -> str:
    """Return the name as an ID that evidence.py takes. A name that has to change ends in a hash, so no other name gets its ID."""
    if _VALID_ID_RE.fullmatch(name):
        return name
    cleaned = _NON_ID_CHAR_RE.sub("_", name).strip("._:-") or "case"
    digest = hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()
    return f"{cleaned[:115]}_{digest[:12]}"


def _distinct(ids: list[str], taken: set[str]) -> list[str]:
    """Number the cases that a report lists under one name, because evidence.py takes each ID only once."""
    shared = {item for item, count in Counter(ids).items() if count > 1}
    numbers: Counter[str] = Counter()
    result: list[str] = []
    for item in ids:
        if item in shared:
            start = item[:120]
            while (item := f"{start}:{numbers[start]}") in taken:
                numbers[start] += 1
            taken.add(item)
        result.append(item)
    return result


def _case_status(case: ET.Element) -> str:
    has_error = False
    has_failure = False
    has_skipped = False
    for child in case:
        tag = child.tag
        if tag == "error":
            has_error = True
        elif tag == "failure":
            has_failure = True
        elif tag == "skipped":
            has_skipped = True
    if has_error:
        return "errors"
    if has_failure:
        return "failed"
    # GoogleTest and Abseil mark a disabled test only with these attributes.
    if has_skipped or any(case.attrib.get(key, "").lower() in _NOT_RUN for key in ("status", "result")):
        return "skipped"
    return "passed"


def _check_header_counts(
    suite: ET.Element,
    counts: dict[str, int],
) -> None:
    declared_tests = _parse_non_neg_int(suite.attrib.get("tests"))
    if declared_tests is not None and declared_tests != counts["total"]:
        raise _InvalidInput("inconsistent_junit")
    for attr, key in (("failures", "failed"), ("errors", "errors"), ("skipped", "skipped")):
        declared = _parse_non_neg_int(suite.attrib.get(attr))
        if declared is None:
            continue
        if attr == "skipped":
            declared += _parse_non_neg_int(suite.attrib.get("disabled")) or 0
        actual = counts[key]
        if (actual == 0 and declared > 0) or (actual > 0 and declared == 0):
            raise _InvalidInput("inconsistent_junit")


def _walk_suite(
    suite: ET.Element,
    all_case_ids: list[str],
    passed_case_ids: list[str],
    retried_case_ids: list[str],
) -> dict[str, int]:
    totals = {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    child_suites = False
    for child in suite:
        if child.tag == "testsuite":
            child_suites = True
            sub = _walk_suite(child, all_case_ids, passed_case_ids, retried_case_ids)
            for key in totals:
                totals[key] += sub[key]
        elif child.tag == "testcase":
            if len(all_case_ids) >= MAX_XML_CASES:
                raise _InvalidInput("too_many_cases")
            status = _case_status(child)
            case_id = _case_id(".".join(filter(None, (child.attrib.get("classname"), child.attrib.get("name")))))
            all_case_ids.append(case_id)
            if status == "passed":
                passed_case_ids.append(case_id)
                if any(part.tag in _RETRY_TAGS for part in child):
                    retried_case_ids.append(case_id)
            totals["total"] += 1
            totals[status] += 1
        elif child.tag == "testsuites":
            child_suites = True
            sub = _walk_suite(child, all_case_ids, passed_case_ids, retried_case_ids)
            for key in totals:
                totals[key] += sub[key]
    if not child_suites or "tests" in suite.attrib:
        _check_header_counts(suite, totals)
    return totals


def _parse(raw: bytes) -> tuple[dict[str, int], list[str], list[str], list[str]]:
    if len(raw) > MAX_XML_BYTES:
        raise _InvalidInput("too_large")
    if _UNSAFE_XML_RE.search(raw):
        raise _InvalidInput("unsafe_xml")
    try:
        root = ET.fromstring(raw.decode("utf-8-sig"))
    except (UnicodeError, ET.ParseError):
        raise _InvalidInput("invalid_junit") from None
    if root.tag not in {"testsuite", "testsuites"}:
        raise _InvalidInput("invalid_junit")

    all_case_ids: list[str] = []
    passed_case_ids: list[str] = []
    retried_case_ids: list[str] = []
    try:
        counts = _walk_suite(root, all_case_ids, passed_case_ids, retried_case_ids)
    except RecursionError:
        raise _InvalidInput("invalid_junit") from None
    if counts["total"] > MAX_XML_CASES:
        raise _InvalidInput("too_many_cases")
    if counts["total"] != counts["passed"] + counts["failed"] + counts["skipped"] + counts["errors"]:
        raise _InvalidInput("inconsistent_junit")
    return counts, all_case_ids, passed_case_ids, retried_case_ids


def parse_junit(raw: bytes) -> tuple[dict[str, int], list[str], list[str]]:
    """Safely parse JUnit XML bytes into aggregate counts, all case IDs, and passed case IDs."""
    counts, all_case_ids, passed_case_ids, _retried = _parse(raw)
    return counts, all_case_ids, passed_case_ids


def _load_snapshot(spec: str) -> dict[str, str]:
    stripped = spec.strip()
    if stripped.startswith("{"):
        raw = stripped.encode("utf-8")
    else:
        try:
            with Path(spec).open("rb") as handle:
                raw = handle.read(MAX_SNAPSHOT_BYTES + 1)
        except OSError:
            raise _InvalidInput("read_error") from None
    if len(raw) > MAX_SNAPSHOT_BYTES:
        raise _InvalidInput("too_large")
    try:
        parsed = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=_EVIDENCE.unique_fields,
            parse_float=_EVIDENCE.reject_number,
            parse_constant=_EVIDENCE.reject_number,
        )
        result: dict[str, str] = _EVIDENCE.require_snapshot(parsed)
        return result
    except _EVIDENCE.Invalid as exc:
        raise _InvalidInput(str(exc)) from None
    except (ValueError, RecursionError):
        raise _InvalidInput("invalid_snapshot") from None


def _load_requested_ids(cli_ids: list[str], file_path: str | None) -> list[str] | None:
    if not cli_ids and file_path is None:
        return None
    collected = list(cli_ids)
    if file_path is not None:
        try:
            with Path(file_path).open("rb") as handle:
                raw = handle.read(MAX_IDS_FILE_BYTES + 1)
        except OSError:
            raise _InvalidInput("read_error") from None
        if len(raw) > MAX_IDS_FILE_BYTES:
            raise _InvalidInput("too_large")
        try:
            text = raw.decode("utf-8-sig").strip()
        except UnicodeError:
            raise _InvalidInput("invalid_ids") from None
        if text.startswith("["):
            try:
                loaded = json.loads(
                    text,
                    object_pairs_hook=_EVIDENCE.unique_fields,
                    parse_float=_EVIDENCE.reject_number,
                    parse_constant=_EVIDENCE.reject_number,
                )
            except (_EVIDENCE.Invalid, ValueError, RecursionError):
                raise _InvalidInput("invalid_ids") from None
            if not isinstance(loaded, list) or any(not isinstance(item, str) for item in loaded):
                raise _InvalidInput("invalid_ids")
            collected.extend(loaded)
        else:
            collected.extend(line.strip() for line in text.splitlines() if line.strip())
    if not collected or len(collected) > _EVIDENCE.MAX_IDS or "" in collected:
        raise _InvalidInput("invalid_ids")
    collected = [_case_id(item) for item in collected]
    if len(set(collected)) != len(collected):
        raise _InvalidInput("duplicate_id")
    return collected


def _parse_exit_code(raw: str) -> int | None:
    text = raw.strip().lower()
    if text == "none":
        return None
    if not _NON_NEG_INT_RE.fullmatch(text):
        raise _InvalidInput("invalid_exit")
    code = int(text)
    if not 0 <= code <= 255:
        raise _InvalidInput("invalid_exit")
    return code


def evaluate_junit(
    raw: bytes,
    *,
    recorded: dict[str, str],
    current: dict[str, str],
    runner: str = "completed",
    exit_code: int | None = None,
    requested_ids: list[str] | None = None,
    include_observation: bool = False,
) -> dict[str, Any]:
    """Build an observation from JUnit XML and classify it via tools/evidence.py."""
    if runner not in _RUNNERS:
        raise _InvalidInput("invalid_runner")
    counts, all_ids, passed_ids, retried_ids = _parse(raw)
    observation: dict[str, Any] = {
        "recorded": recorded,
        "current": current,
        "runner": runner,
        "exit_code": exit_code,
        "counts": counts,
    }
    if requested_ids is not None:
        seen = Counter(all_ids)
        if any(seen[item] > 1 for item in requested_ids):
            raise _InvalidInput("duplicate_id")
    # A retry is no pass (docs/evidence.md). Outcomes that do not fit the counts go in as null.
    retried = not (counts["failed"] or counts["errors"]) and bool(
        set(retried_ids).intersection(retried_ids if requested_ids is None else requested_ids)
    )
    if retried:
        observation["counts"] = None
    elif requested_ids is not None:
        observation["requested_ids"] = requested_ids
        observation["passed_ids"] = _distinct(passed_ids, {*all_ids, *requested_ids})
    try:
        result: dict[str, Any] = _EVIDENCE.classify(observation)
    except _EVIDENCE.Invalid as exc:
        raise _InvalidInput(str(exc)) from None
    if retried and result["reason"] == "missing_observation":
        result["reason"] = "retried"
    if include_observation and result["verdict"] != "invalid":
        result["observation"] = observation
    return result


def _build_parser() -> _JsonArgParser:
    parser = _JsonArgParser(description=__doc__)
    parser.add_argument(
        "--junit",
        action="append",
        required=True,
        help="JUnit XML file path or - for stdin. One report per call",
    )
    parser.add_argument("--recorded", required=True, help="Snapshot JSON or file path")
    parser.add_argument("--current", required=True, help="Snapshot JSON or file path")
    parser.add_argument(
        "--exit-code",
        default="none",
        help="Runner exit code 0..255. Without it (or with none) there is no pass",
    )
    parser.add_argument(
        "--runner",
        default="completed",
        choices=sorted(_RUNNERS),
        help="Runner completion state",
    )
    parser.add_argument(
        "--requested-id",
        action="append",
        default=[],
        help="Required passing case, as classname.name in the report (repeatable)",
    )
    parser.add_argument(
        "--requested-ids-file",
        default=None,
        help="File with these names as a JSON array or one per line",
    )
    parser.add_argument(
        "--include-observation",
        action="store_true",
        help="Include the generated evidence.py observation object",
    )
    return parser


def main(args: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        parsed = parser.parse_args(sys.argv[1:] if args is None else args)
        if len(parsed.junit) != 1:
            raise _InvalidInput("usage")
        report = parsed.junit[0]
        if report == "-":
            raw = sys.stdin.buffer.read(MAX_XML_BYTES + 1)
        else:
            try:
                with Path(report).open("rb") as handle:
                    raw = handle.read(MAX_XML_BYTES + 1)
            except OSError:
                raise _InvalidInput("read_error") from None
        recorded = _load_snapshot(parsed.recorded)
        current = _load_snapshot(parsed.current)
        exit_code = _parse_exit_code(parsed.exit_code)
        requested_ids = _load_requested_ids(parsed.requested_id, parsed.requested_ids_file)
        result = evaluate_junit(
            raw,
            recorded=recorded,
            current=current,
            runner=parsed.runner,
            exit_code=exit_code,
            requested_ids=requested_ids,
            include_observation=bool(parsed.include_observation),
        )
    except _InvalidInput as exc:
        result = _EVIDENCE.invalid(str(exc))
    print(json.dumps(result, sort_keys=True))
    verdict = result["verdict"]
    if verdict == "pass":
        return 0
    if verdict == "fail":
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
