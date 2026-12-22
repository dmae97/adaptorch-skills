"""Convert JUnit XML reports into evidence.py verdicts with Git snapshot checks."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, NoReturn

MAX_XML_BYTES = 2 * 1024 * 1024
MAX_XML_CASES = 100_000
MAX_SNAPSHOT_BYTES = 16 * 1024
MAX_IDS_FILE_BYTES = 256 * 1024

_UNSAFE_XML_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_NON_ID_CHAR_RE = re.compile(r"[^A-Za-z0-9_.:-]+")
_NON_NEG_INT_RE = re.compile(r"^[0-9]+$")
_VALID_ID_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}")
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


def _sanitize_case_id(classname: str, name: str) -> str:
    combined = f"{classname}.{name}" if classname and name else (classname or name)
    cleaned = _NON_ID_CHAR_RE.sub("_", combined.strip()).strip("._:-")
    if not cleaned:
        cleaned = "case"
    if not (cleaned[0].isascii() and (cleaned[0].isalnum() or cleaned[0] == "_")):
        cleaned = f"c_{cleaned}"
    if len(cleaned) > 128:
        cleaned = cleaned[:128]
    return cleaned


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
    if has_skipped:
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
        actual = counts[key]
        if (actual == 0 and declared > 0) or (actual > 0 and declared == 0):
            raise _InvalidInput("inconsistent_junit")


def _walk_suite(
    suite: ET.Element,
    all_case_ids: list[str],
    passed_case_ids: list[str],
) -> dict[str, int]:
    totals = {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    child_suites = False
    for child in suite:
        if child.tag == "testsuite":
            child_suites = True
            sub = _walk_suite(child, all_case_ids, passed_case_ids)
            for key in totals:
                totals[key] += sub[key]
        elif child.tag == "testcase":
            if len(all_case_ids) >= MAX_XML_CASES:
                raise _InvalidInput("too_many_cases")
            status = _case_status(child)
            case_id = _sanitize_case_id(
                child.attrib.get("classname", ""),
                child.attrib.get("name", ""),
            )
            all_case_ids.append(case_id)
            if status == "passed":
                passed_case_ids.append(case_id)
            totals["total"] += 1
            totals[status] += 1
        elif child.tag == "testsuites":
            child_suites = True
            sub = _walk_suite(child, all_case_ids, passed_case_ids)
            for key in totals:
                totals[key] += sub[key]
    if not child_suites or "tests" in suite.attrib:
        _check_header_counts(suite, totals)
    return totals


def parse_junit(raw: bytes) -> tuple[dict[str, int], list[str], list[str]]:
    """Safely parse JUnit XML bytes into aggregate counts, all case IDs, and passed case IDs."""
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
    counts = _walk_suite(root, all_case_ids, passed_case_ids)
    if counts["total"] > MAX_XML_CASES:
        raise _InvalidInput("too_many_cases")
    if counts["total"] != counts["passed"] + counts["failed"] + counts["skipped"] + counts["errors"]:
        raise _InvalidInput("inconsistent_junit")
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
    if not collected or len(collected) > _EVIDENCE.MAX_IDS:
        raise _InvalidInput("invalid_ids")
    if any(not _VALID_ID_RE.fullmatch(item) for item in collected):
        raise _InvalidInput("invalid_ids")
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
    exit_code: int | None = 0,
    requested_ids: list[str] | None = None,
    include_observation: bool = False,
) -> dict[str, Any]:
    """Build an observation from JUnit XML and classify it via tools/evidence.py."""
    if runner not in _RUNNERS:
        raise _InvalidInput("invalid_runner")
    counts, _all_ids, passed_ids = parse_junit(raw)
    observation: dict[str, Any] = {
        "recorded": recorded,
        "current": current,
        "runner": runner,
        "exit_code": exit_code,
        "counts": counts,
    }
    if requested_ids is not None:
        if len(passed_ids) > _EVIDENCE.MAX_IDS:
            raise _InvalidInput("invalid_scope")
        if len(set(passed_ids)) != len(passed_ids):
            raise _InvalidInput("duplicate_id")
        observation["requested_ids"] = requested_ids
        observation["passed_ids"] = passed_ids
    try:
        result: dict[str, Any] = _EVIDENCE.classify(observation)
    except _EVIDENCE.Invalid as exc:
        raise _InvalidInput(str(exc)) from None
    if include_observation and result["verdict"] != "invalid":
        result["observation"] = observation
    return result


def _build_parser() -> _JsonArgParser:
    parser = _JsonArgParser(description=__doc__)
    parser.add_argument("--junit", required=True, help="JUnit XML file path or - for stdin")
    parser.add_argument("--recorded", required=True, help="Snapshot JSON or file path")
    parser.add_argument("--current", required=True, help="Snapshot JSON or file path")
    parser.add_argument("--exit-code", default="0", help="Runner exit code 0..255 or none")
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
        help="Required passing test case ID (repeatable)",
    )
    parser.add_argument(
        "--requested-ids-file",
        default=None,
        help="File with JSON array or newline-separated requested IDs",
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
        if parsed.junit == "-":
            raw = sys.stdin.buffer.read(MAX_XML_BYTES + 1)
        else:
            try:
                with Path(parsed.junit).open("rb") as handle:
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
