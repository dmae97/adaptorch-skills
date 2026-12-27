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
MAX_XML_DEPTH = 64
MAX_SNAPSHOT_BYTES = 16 * 1024
MAX_IDS_FILE_BYTES = 256 * 1024

_UNSAFE_XML_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_NON_ID_CHAR_RE = re.compile(r"[^A-Za-z0-9_.:-]+")
_NON_NEG_INT_RE = re.compile(r"^[0-9]+$")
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


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _case_status_and_elements(case: ET.Element) -> tuple[str, int, int, int]:
    err_elems = 0
    fail_elems = 0
    skip_elems = 0
    for child in case:
        tag = _local_tag(child.tag)
        if tag == "error":
            err_elems += 1
        elif tag == "failure":
            fail_elems += 1
        elif tag == "skipped":
            skip_elems += 1
    if err_elems:
        return "errors", err_elems, fail_elems, skip_elems
    if fail_elems:
        return "failed", err_elems, fail_elems, skip_elems
    # GoogleTest and Abseil mark a disabled test only with these attributes.
    if skip_elems or any(case.attrib.get(key, "").lower() in _NOT_RUN for key in ("status", "result")):
        return "skipped", err_elems, fail_elems, skip_elems
    return "passed", err_elems, fail_elems, skip_elems


def _check_header_counts(
    suite: ET.Element,
    counts: dict[str, int],
    elem_counts: dict[str, int],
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
        if declared not in {counts[key], elem_counts[key]}:
            raise _InvalidInput("inconsistent_junit")


def _walk_suite(
    root: ET.Element,
    all_case_ids: list[str],
    passed_case_ids: list[str],
    retried_case_ids: list[str],
) -> dict[str, int]:
    def _empty_counts() -> dict[str, int]:
        return {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "errors": 0}

    stack: list[tuple[ET.Element, int, bool, bool, dict[str, int], dict[str, int]]] = [
        (root, 1, False, False, _empty_counts(), {"failed": 0, "errors": 0, "skipped": 0})
    ]
    root_totals: dict[str, int] | None = None

    while stack:
        suite, depth, expanded, has_child_suites, totals, elem_totals = stack.pop()
        if depth > MAX_XML_DEPTH:
            raise _InvalidInput("invalid_junit")
        if not expanded:
            children = [
                child for child in suite if _local_tag(child.tag) in {"testsuite", "testsuites", "testcase"}
            ]
            sub_suites: list[ET.Element] = []
            for child in children:
                tag = _local_tag(child.tag)
                if tag in {"testsuite", "testsuites"}:
                    sub_suites.append(child)
                elif tag == "testcase":
                    if len(all_case_ids) >= MAX_XML_CASES:
                        raise _InvalidInput("too_many_cases")
                    status, err_n, fail_n, skip_n = _case_status_and_elements(child)
                    case_id = _sanitize_case_id(
                        child.attrib.get("classname", ""),
                        child.attrib.get("name", ""),
                    )
                    all_case_ids.append(case_id)
                    if status == "passed":
                        passed_case_ids.append(case_id)
                        if any(_local_tag(part.tag) in _RETRY_TAGS for part in child):
                            retried_case_ids.append(case_id)
                    totals["total"] += 1
                    totals[status] += 1
                    elem_totals["errors"] += err_n
                    elem_totals["failed"] += fail_n
                    elem_totals["skipped"] += skip_n
            stack.append((suite, depth, True, bool(sub_suites), totals, elem_totals))
            for sub in reversed(sub_suites):
                stack.append(
                    (sub, depth + 1, False, False, _empty_counts(), {"failed": 0, "errors": 0, "skipped": 0})
                )
        else:
            if not has_child_suites or "tests" in suite.attrib:
                _check_header_counts(suite, totals, elem_totals)
            if stack:
                # Aggregate into the nearest ancestor frame that is already expanded.
                for idx in range(len(stack) - 1, -1, -1):
                    if stack[idx][2]:
                        parent_totals = stack[idx][4]
                        parent_elems = stack[idx][5]
                        for key in totals:
                            parent_totals[key] += totals[key]
                        for key in elem_totals:
                            parent_elems[key] += elem_totals[key]
                        break
            else:
                root_totals = totals

    assert root_totals is not None
    return root_totals


def _parse(raw: bytes) -> tuple[dict[str, int], list[str], list[str], list[str]]:
    if len(raw) > MAX_XML_BYTES:
        raise _InvalidInput("too_large")
    if _UNSAFE_XML_RE.search(raw):
        raise _InvalidInput("unsafe_xml")
    try:
        root = ET.fromstring(raw.decode("utf-8-sig"))
    except (UnicodeError, ET.ParseError, RecursionError):
        raise _InvalidInput("invalid_junit") from None
    if _local_tag(root.tag) not in {"testsuite", "testsuites"}:
        raise _InvalidInput("invalid_junit")

    all_case_ids: list[str] = []
    passed_case_ids: list[str] = []
    retried_case_ids: list[str] = []
    counts = _walk_suite(root, all_case_ids, passed_case_ids, retried_case_ids)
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
    counts, _all_ids, passed_ids, retried_ids = _parse(raw)
    observation: dict[str, Any] = {
        "recorded": recorded,
        "current": current,
        "runner": runner,
        "exit_code": exit_code,
        "counts": counts,
    }
    if requested_ids is not None and len(set(passed_ids)) != len(passed_ids):
        raise _InvalidInput("duplicate_id")
    # A retry is no pass (docs/evidence.md). Outcomes that do not fit the counts go in as null.
    retried = not (counts["failed"] or counts["errors"]) and bool(
        set(retried_ids).intersection(retried_ids if requested_ids is None else requested_ids)
    )
    if retried:
        observation["counts"] = None
    elif requested_ids is not None:
        if len(passed_ids) <= _EVIDENCE.MAX_IDS:
            observation["requested_ids"] = requested_ids
            observation["passed_ids"] = passed_ids
        else:
            try:
                rec_valid = _EVIDENCE.require_snapshot(recorded)
                cur_valid = _EVIDENCE.require_snapshot(current)
                requested_set = _EVIDENCE.case_ids(requested_ids)
                if not requested_set:
                    raise _InvalidInput("invalid_scope")
                if exit_code is not None and (type(exit_code) is not int or not 0 <= exit_code <= 255):
                    raise _InvalidInput("invalid_exit")
                if counts["total"] != counts["passed"] + counts["failed"] + counts["skipped"] + counts["errors"]:
                    raise _InvalidInput("invalid_counts")
                missing = len(requested_set - set(passed_ids))
                result = _EVIDENCE._verdict_from_validated(
                    rec_valid,
                    cur_valid,
                    runner,
                    exit_code,
                    counts,
                    scoped=True,
                    missing=missing,
                )
            except _EVIDENCE.Invalid as exc:
                raise _InvalidInput(str(exc)) from None
            if include_observation and result["verdict"] != "invalid":
                result["observation"] = {
                    **observation,
                    "requested_ids": requested_ids,
                }
            return result
    try:
        result = _EVIDENCE.classify(observation)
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
