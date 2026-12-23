"""Read-only local PR diff structural advisor and Zero-Source digest emitter."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

RECEIPT_SCHEMA_VERSION = "adaptorch.skills-pr-guard/v1"
MAX_RAW_DIFF_BYTES = 4 * 1024 * 1024
GIT_TIMEOUT_SECONDS = 30
SIZE_ORDER: dict[str, int] = {"XS": 1, "S": 2, "M": 3, "L": 4, "XL": 5}
ALLOWED_MAX_PR_SIZES: frozenset[str] = frozenset({"off", "S", "M", "L", "XL"})

TOPOLOGY_SINGLE_PASS = "SINGLE_PASS"
TOPOLOGY_SEQUENTIAL_CHECKLIST = "SEQUENTIAL_CHECKLIST"
TOPOLOGY_PARALLEL_MODULE_SPLIT = "PARALLEL_MODULE_SPLIT"
TOPOLOGY_ESCALATE_GUARD = "ESCALATE_GUARD"

RISK_LOW = "LOW"
RISK_MEDIUM = "MEDIUM"
RISK_HIGH = "HIGH"
RISK_BLOCKED = "BLOCKED"

_GIT_SAFE_CONFIG: tuple[str, ...] = (
    "--no-optional-locks",
    "-c",
    "core.quotepath=false",
    "-c",
    "diff.noprefix=false",
    "-c",
    "diff.mnemonicPrefix=false",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.untrackedCache=false",
    "--no-pager",
)

_GIT_REF_RE = re.compile(r"^[A-Za-z0-9_./~^][A-Za-z0-9_./~^-]{0,127}\Z")
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|specs?)/|"
    r"(?:^|/)test_[^/]+$|"
    r"(?:_test|\.(?:test|spec))\.[A-Za-z0-9]+$",
    re.IGNORECASE,
)
_CI_PATH_RE = re.compile(
    r"(?:^|/)\.github/workflows/[^/]+\.ya?ml$|"
    r"(?:^|/)action\.ya?ml$|"
    r"(?:^|/)\.gitlab-ci\.ya?ml$|"
    r"(?:^|/)\.circleci/config\.ya?ml$|"
    r"(?:^|/)Jenkinsfile$",
    re.IGNORECASE,
)
_REVIEW_SENSITIVE_PATH_RE = re.compile(
    r"(?:^|/)(?:auth|authn|authz|identity|oauth|sso|rbac|permissions?|billing|payments?|"
    r"stripe|checkout|migrations?|deploy|terraform|k8s|helm)(?:/|$|[._-])",
    re.IGNORECASE,
)
_DOCS_BASENAMES: frozenset[str] = frozenset({
    "readme",
    "readme.md",
    "readme.rst",
    "readme.txt",
    "changelog",
    "changelog.md",
    "license",
    "license.md",
    "license.txt",
    "notice",
    "contributing.md",
    "security.md",
    "codeowners",
    ".gitignore",
    ".gitattributes",
    ".editorconfig",
})
_DOCS_SUFFIXES: frozenset[str] = frozenset({
    ".md",
    ".mdx",
    ".rst",
    ".txt",
    ".adoc",
    ".svg",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
})
_LOCKFILES: frozenset[str] = frozenset({
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "uv.lock",
    "Cargo.lock",
    "poetry.lock",
    "composer.lock",
    "Gemfile.lock",
    "go.sum",
})
_SAFE_ENV_TEMPLATES: frozenset[str] = frozenset({
    ".env.example",
    ".env.sample",
    ".env.template",
    ".env.dist",
    ".env.schema",
    ".env.defaults",
})
_SECRET_FILE_GLOBS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "id_rsa",
    "id_rsa.*",
    "id_ed25519",
    "id_ed25519.*",
    ".npmrc",
    ".pypirc",
    ".netrc",
    "credentials.json",
    "service-account*.json",
    "*secrets*.yml",
    "*secrets*.yaml",
    "*secrets*.json",
    "*secrets*.toml",
    "*secrets*.ini",
    "*credentials*.yml",
    "*credentials*.yaml",
    "*credentials*.json",
    "*credentials*.toml",
    "*credentials*.ini",
)

_PEM_BEGIN_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE " + r"KEY-----")
_CREDENTIAL_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key-header", _PEM_BEGIN_RE),
    ("api-key-sk", re.compile(r"\bsk-(?:proj-|ant-|live-)?[A-Za-z0-9_-]{20,}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr|github_pat)_[A-Za-z0-9_]{20,}\b")),
    ("adaptorch-token", re.compile(r"\bado_(?:live|prod)_[A-Za-z0-9_-]{12,}\b")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{16,}\b")),
    ("stripe-key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{20,}\b")),
    ("stripe-webhook-secret", re.compile(r"\bwhsec_[0-9A-Za-z]{24,}\b")),
    ("groq-api-key", re.compile(r"\bgsk_[0-9A-Za-z]{24,}\b")),
    ("hf-token", re.compile(r"\bhf_[0-9A-Za-z]{24,}\b")),
    ("npm-token", re.compile(r"\bnpm_[0-9A-Za-z]{24,}\b")),
    ("pypi-token", re.compile(r"\bpypi-[0-9A-Za-z_-]{24,}\b")),
    ("gitlab-token", re.compile(r"\bglpat-[0-9A-Za-z_-]{20,}\b")),
    ("supabase-token", re.compile(r"\bsbp_[0-9a-f]{40}\b")),
    ("digitalocean-token", re.compile(r"\bdop_v1_[0-9a-f]{64}\b")),
    ("xai-api-key", re.compile(r"\bxai-[A-Za-z0-9]{32,}\b")),
    ("sendgrid-api-key", re.compile(r"\bSG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}\b")),
    (
        "db-uri-password",
        re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^:\s/]+:[^@\s]{8,}@"),
    ),
)


class GuardError(ValueError):
    """Fixed reason code safe to print without leaking repository details."""


class _JsonArgParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise GuardError("usage")


@dataclass(frozen=True, slots=True)
class FileEntry:
    path: str
    additions: int
    deletions: int
    role: str
    is_binary: bool
    is_secret_file: bool
    is_review_sensitive: bool


@dataclass(frozen=True, slots=True)
class SecretFinding:
    rule: str
    file: str
    line: int


def _load_evidence() -> Any:
    path = Path(__file__).resolve().with_name("evidence.py")
    spec = importlib.util.spec_from_file_location("_adaptorch_evidence_pr", path)
    if spec is None or spec.loader is None:
        raise GuardError("evidence_unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_git_ref(ref: str) -> str:
    cleaned = ref.strip()
    if (
        not cleaned
        or cleaned.startswith("-")
        or ".." in cleaned
        or "@{" in cleaned
        or not _GIT_REF_RE.fullmatch(cleaned)
    ):
        raise GuardError("invalid_base_ref")
    return cleaned


def _canonical_digest(body: dict[str, Any]) -> str:
    encoded = json.dumps(
        body,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def verify_receipt(payload: Any) -> bool:
    """Verify canonical self-digest and Zero-Source boundary invariants."""
    if not isinstance(payload, dict):
        return False
    if payload.get("schema_version") != RECEIPT_SCHEMA_VERSION:
        return False
    if payload.get("zero_source") is not True:
        return False
    if payload.get("is_correctness_proof") is not False:
        return False
    if payload.get("release_authorized") is not False:
        return False
    expected = payload.get("receipt_sha256")
    if not isinstance(expected, str) or len(expected) != 64:
        return False
    body = {key: value for key, value in payload.items() if key != "receipt_sha256"}
    return _canonical_digest(body) == expected


def _run_git(workspace: Path, args: list[str]) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            ["git", *_GIT_SAFE_CONFIG, *args],
            cwd=workspace,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise GuardError("git_unavailable") from None


def _kill_process_tree(proc: subprocess.Popen[bytes]) -> None:
    try:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


def _read_bounded_git_diff(workspace: Path, range_args: list[str]) -> tuple[bytes, bool]:
    cmd = ["git", *_GIT_SAFE_CONFIG, "diff", "--no-color", "--no-ext-diff", *range_args]
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=workspace,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=(os.name != "nt"),
        )
    except OSError:
        raise GuardError("git_unavailable") from None

    chunks: list[bytes] = []
    seen = 0
    truncated = False
    stdout = proc.stdout
    assert stdout is not None

    def _drain() -> None:
        nonlocal seen, truncated
        try:
            while True:
                chunk = stdout.read(65536)
                if not chunk:
                    break
                remaining = MAX_RAW_DIFF_BYTES - seen
                if len(chunk) > remaining:
                    if remaining > 0:
                        chunks.append(chunk[:remaining])
                        seen += remaining
                    truncated = True
                    _kill_process_tree(proc)
                    break
                chunks.append(chunk)
                seen += len(chunk)
        except OSError:
            pass
        finally:
            stdout.close()

    reader = threading.Thread(target=_drain, daemon=True)
    reader.start()
    try:
        proc.wait(timeout=GIT_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        reader.join(timeout=2)
        raise GuardError("git_timeout") from None
    reader.join(timeout=5)

    if not truncated and proc.returncode not in (0, 1):
        raise GuardError("git_diff_failed")
    return b"".join(chunks), truncated


def _normalize_rel_path(raw: str) -> str:
    text = raw.strip()
    if text.startswith(("a/", "b/")):
        text = text[2:]
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def _is_secret_filename(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    if name in _SAFE_ENV_TEMPLATES:
        return False
    return any(fnmatch.fnmatch(name, pattern.lower()) for pattern in _SECRET_FILE_GLOBS)


def _classify_file(rel_path: str, is_binary: bool, is_submodule: bool) -> str:
    name = Path(rel_path).name
    lower_name = name.lower()
    if is_submodule:
        return "submodule"
    if _CI_PATH_RE.search(rel_path):
        return "ci"
    if name in _LOCKFILES:
        return "lockfile"
    if _TEST_PATH_RE.search(rel_path):
        return "test"
    if lower_name in _DOCS_BASENAMES or Path(lower_name).suffix in _DOCS_SUFFIXES:
        return "docs"
    if is_binary:
        return "binary"
    return "source"


def _top_level_module(rel_path: str) -> str:
    parts = Path(rel_path).parts
    if len(parts) <= 1:
        return "(root)"
    if parts[0] in {"src", "packages", "apps", "lib", "services"} and len(parts) >= 3:
        return f"{parts[0]}/{parts[1]}"
    return parts[0]


def _size_label(total_lines: int) -> str:
    if total_lines <= 10:
        return "XS"
    if total_lines <= 100:
        return "S"
    if total_lines <= 300:
        return "M"
    if total_lines <= 800:
        return "L"
    return "XL"


def _parse_numstat_z(data: bytes) -> list[tuple[str, int, int, bool]]:
    entries: list[tuple[str, int, int, bool]] = []
    tokens = data.split(b"\0")
    idx = 0
    while idx < len(tokens):
        token = tokens[idx]
        if not token:
            idx += 1
            continue
        parts = token.split(b"\t", 2)
        if len(parts) != 3:
            idx += 1
            continue
        add_raw, del_raw, path_raw = parts
        if path_raw == b"" and idx + 2 < len(tokens):
            # Rename/copy format: add\tdel\t\0old\0new\0
            rel_path = _normalize_rel_path(tokens[idx + 2].decode("utf-8", errors="replace"))
            idx += 3
        else:
            rel_path = _normalize_rel_path(path_raw.decode("utf-8", errors="replace"))
            idx += 1
        if add_raw == b"-" or del_raw == b"-":
            entries.append((rel_path, 0, 0, True))
        else:
            entries.append((rel_path, int(add_raw), int(del_raw), False))
    return entries


def _parse_submodules_raw_z(data: bytes) -> set[str]:
    submodules: set[str] = set()
    tokens = data.split(b"\0")
    idx = 0
    while idx < len(tokens):
        header = tokens[idx]
        if not header or not header.startswith(b":"):
            idx += 1
            continue
        fields = header[1:].split()
        if len(fields) < 5 or idx + 1 >= len(tokens):
            idx += 1
            continue
        old_mode, new_mode, _, _, status = fields[:5]
        if status.startswith((b"R", b"C")) and idx + 2 < len(tokens):
            path_raw = tokens[idx + 2]
            idx += 3
        else:
            path_raw = tokens[idx + 1]
            idx += 2
        if old_mode == b"160000" or new_mode == b"160000":
            submodules.add(_normalize_rel_path(path_raw.decode("utf-8", errors="replace")))
    return submodules


def _inspect_added_lines(
    raw_diff: bytes,
    secret_files: set[str],
) -> list[SecretFinding]:
    findings: list[SecretFinding] = []
    text = raw_diff.decode("utf-8", errors="replace")
    current_file = ""
    line_no = 0
    skip_current = False

    for line in text.splitlines():
        if line.startswith("diff --git "):
            current_file = ""
            line_no = 0
            skip_current = False
            continue
        if line.startswith("+++ "):
            target = line[4:].strip()
            if target == "/dev/null":
                current_file = ""
                skip_current = True
            else:
                current_file = _normalize_rel_path(target)
                skip_current = current_file in secret_files
            continue
        if line.startswith("@@ "):
            match = _HUNK_RE.match(line)
            line_no = int(match.group(1)) if match else 0
            continue
        if line.startswith("+"):
            if not skip_current and current_file:
                added_text = line[1:]
                for rule_name, pattern in _CREDENTIAL_RULES:
                    if pattern.search(added_text):
                        findings.append(SecretFinding(rule_name, current_file, line_no))
            line_no += 1
        elif line.startswith(" "):
            line_no += 1
    return findings


def _resolve_diff_range(
    workspace: Path,
    *,
    base_ref: str,
    working_tree: bool,
) -> tuple[str, list[str], bool]:
    shallow_proc = _run_git(workspace, ["rev-parse", "--is-shallow-repository"])
    shallow = shallow_proc.returncode == 0 and shallow_proc.stdout.strip() == b"true"

    if working_tree:
        return "HEAD", ["HEAD"], shallow

    if base_ref:
        validated = validate_git_ref(base_ref)
        verify = _run_git(workspace, ["rev-parse", "--verify", f"{validated}^{{commit}}"])
        if verify.returncode != 0:
            raise GuardError("unknown_base_ref")
        merge_base = _run_git(workspace, ["merge-base", validated, "HEAD"])
        if merge_base.returncode == 0:
            base_sha = merge_base.stdout.strip().decode("ascii", errors="ignore")
            if base_sha:
                return validated, [f"{base_sha}..HEAD"], shallow
        return validated, [f"{validated}..HEAD"], True

    prev = _run_git(workspace, ["rev-parse", "--verify", "HEAD~1"])
    if prev.returncode == 0:
        return "HEAD~1", ["HEAD~1..HEAD"], shallow
    head_proc = _run_git(workspace, ["rev-parse", "--verify", "HEAD"])
    if head_proc.returncode == 0:
        head_hex = head_proc.stdout.strip().decode("ascii", errors="ignore")
        if len(head_hex) == 40:
            empty_tree = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
        else:
            empty_proc = _run_git(workspace, ["hash-object", "-t", "tree", "--stdin"])
            empty_tree = (
                empty_proc.stdout.strip().decode("ascii", errors="ignore")
                if empty_proc.returncode == 0
                else ""
            )
        if empty_tree:
            return "<empty-tree>", [f"{empty_tree}..HEAD"], shallow
    return "HEAD", ["HEAD"], shallow


def _extract_modules(files: list[FileEntry]) -> list[str]:
    modules: set[str] = set()
    for item in files:
        if item.role in {"test", "docs"}:
            continue
        mod = _top_level_module(item.path)
        if mod != "(root)":
            modules.add(mod)
    if modules:
        return sorted(modules)
    for item in files:
        if item.role not in {"test", "docs"}:
            modules.add(_top_level_module(item.path))
    return sorted(modules)


def _load_check_run() -> Any:
    path = Path(__file__).resolve().with_name("check_run.py")
    spec = importlib.util.spec_from_file_location("_adaptorch_check_run_pr", path)
    if spec is None or spec.loader is None:
        raise GuardError("snapshot_unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _compute_live_snapshot(root: Path) -> dict[str, str] | None:
    try:
        mod = _load_check_run()
        prev_cwd = Path.cwd()
        try:
            os.chdir(root)
            snap: dict[str, str] = mod.snapshot()
            return snap
        finally:
            os.chdir(prev_cwd)
    except (GuardError, OSError, subprocess.SubprocessError, ValueError, RuntimeError):
        return None


def _evaluate_execution_evidence(
    evidence_path: str | None,
    head_sha: str,
    *,
    root: Path,
    working_tree: bool,
    working_tree_dirty: bool,
    untracked_count: int,
    raw_diff_sha256: str,
) -> tuple[dict[str, Any], bool]:
    if evidence_path is None:
        return (
            {
                "status": "SKIP",
                "verdict": "missing",
                "reason": "not_supplied",
                "scope": None,
                "revision_match": None,
            },
            False,
        )
    evidence_mod = _load_evidence()
    try:
        with Path(evidence_path).open("rb") as handle:
            raw = handle.read(int(evidence_mod.MAX_BYTES) + 1)
    except OSError:
        raise GuardError("evidence_read_error") from None

    result: dict[str, Any] = evidence_mod.evaluate(raw)
    if result["verdict"] == "invalid":
        return (
            {
                "status": "WARN",
                "verdict": "invalid",
                "reason": result["reason"],
                "scope": None,
                "revision_match": None,
            },
            False,
        )
    parsed = json.loads(raw.decode("utf-8-sig"))
    rec_rev = parsed["recorded"]["revision"]
    cur_rev = parsed["current"]["revision"]
    rev_match = head_sha != "unknown" and rec_rev == head_sha and cur_rev == head_sha
    if not rev_match:
        return (
            {
                "status": "WARN",
                "verdict": "inconclusive",
                "reason": "stale",
                "scope": result["scope"],
                "revision_match": False,
            },
            False,
        )
    if working_tree or working_tree_dirty:
        rec_sha = parsed["recorded"]["diff_sha256"]
        cur_sha = parsed["current"]["diff_sha256"]
        if untracked_count > 0 or rec_sha != cur_sha:
            return (
                {
                    "status": "WARN",
                    "verdict": "inconclusive",
                    "reason": "stale",
                    "scope": result["scope"],
                    "revision_match": True,
                    "snapshot_match": False,
                },
                False,
            )
        live_snap = _compute_live_snapshot(root)
        allowed_shas = {raw_diff_sha256}
        if live_snap is not None:
            allowed_shas.add(live_snap["diff_sha256"])
        if live_snap is None or cur_sha not in allowed_shas:
            return (
                {
                    "status": "WARN",
                    "verdict": "inconclusive",
                    "reason": "stale",
                    "scope": result["scope"],
                    "revision_match": True,
                    "snapshot_match": False,
                },
                False,
            )
    verdict = str(result["verdict"])
    if verdict == "pass":
        status = "PASS"
    elif verdict == "fail":
        status = "FAIL"
    else:
        status = "WARN"
    return (
        {
            "status": status,
            "verdict": verdict,
            "reason": result["reason"],
            "scope": result["scope"],
            "revision_match": True,
        },
        verdict == "fail",
    )


def _build_review_stages(
    topology: str,
    modules: list[str],
    zero_test_source_edit: bool,
) -> list[dict[str, Any]]:
    if topology == TOPOLOGY_ESCALATE_GUARD:
        return [
            {
                "stage": 1,
                "mode": "blocking_triage",
                "focus": "Resolve secret alerts, failing checks, or oversized diff first",
            },
            {
                "stage": 2,
                "mode": "split_or_reverify",
                "focus": "Re-run read-only guard and tests after remediation",
            },
        ]
    if topology == TOPOLOGY_PARALLEL_MODULE_SPLIT:
        return [
            {
                "stage": 1,
                "mode": "parallel_module_review",
                "targets": modules if modules else ["changed_modules"],
            },
            {
                "stage": 2,
                "mode": "integration_and_test_check",
                "focus": "Verify cross-module contracts and test evidence",
            },
        ]
    if topology == TOPOLOGY_SEQUENTIAL_CHECKLIST:
        focus = (
            "Review source changes, then require explicit test evidence"
            if zero_test_source_edit
            else "Review implementation and corresponding tests sequentially"
        )
        return [
            {"stage": 1, "mode": "implementation_review", "focus": focus},
            {
                "stage": 2,
                "mode": "verification_checklist",
                "focus": "Confirm sensitive paths, CI workflows, and test results",
            },
        ]
    return [
        {
            "stage": 1,
            "mode": "single_pass",
            "focus": "Focused single-pass review over bounded diff",
        }
    ]


def analyze_repo(
    workspace: Path,
    *,
    base_ref: str = "",
    working_tree: bool = False,
    max_pr_size: str = "off",
    fail_on_secrets: bool = True,
    fail_on_zero_tests: bool = False,
    evidence_path: str | None = None,
    include_paths: bool = False,
) -> tuple[dict[str, Any], int]:
    """Inspect git diff structurally and return a Zero-Source review payload plus exit code."""
    normalized_cap = (max_pr_size or "off").strip()
    normalized_cap = "off" if normalized_cap.lower() == "off" else normalized_cap.upper()
    if normalized_cap not in ALLOWED_MAX_PR_SIZES:
        raise GuardError("invalid_max_pr_size")

    root_proc = _run_git(workspace, ["rev-parse", "--show-toplevel"])
    if root_proc.returncode != 0:
        raise GuardError("not_a_git_repo")
    root = Path(root_proc.stdout.decode("utf-8", errors="replace").strip()).resolve()

    head_proc = _run_git(root, ["rev-parse", "--verify", "HEAD"])
    head_sha = (
        head_proc.stdout.strip().decode("ascii", errors="ignore")
        if head_proc.returncode == 0
        else "unknown"
    )

    resolved_base, range_args, shallow_clone = _resolve_diff_range(
        root, base_ref=base_ref, working_tree=working_tree
    )
    numstat_proc = _run_git(root, ["diff", "--numstat", "-z", *range_args])
    if numstat_proc.returncode not in (0, 1):
        raise GuardError("git_diff_failed")
    raw_proc = _run_git(root, ["diff", "--raw", "--no-abbrev", "-z", *range_args])
    submodules = _parse_submodules_raw_z(raw_proc.stdout) if raw_proc.returncode in (0, 1) else set()
    untracked_count = 0
    if working_tree:
        untracked_proc = _run_git(root, ["ls-files", "--others", "--exclude-standard", "-z"])
        if untracked_proc.returncode == 0 and untracked_proc.stdout:
            untracked_count = sum(1 for item in untracked_proc.stdout.split(b"\0") if item)
    status_proc = _run_git(root, ["status", "--porcelain"])
    working_tree_dirty = status_proc.returncode == 0 and bool(status_proc.stdout.strip())

    raw_diff, raw_truncated = _read_bounded_git_diff(root, range_args)
    diff_sha256 = hashlib.sha256(raw_diff).hexdigest()

    files: list[FileEntry] = []
    secret_files: set[str] = set()
    for rel_path, adds, dels, is_binary in _parse_numstat_z(numstat_proc.stdout):
        is_submodule = rel_path in submodules
        role = _classify_file(rel_path, is_binary, is_submodule)
        is_secret = _is_secret_filename(rel_path)
        if is_secret:
            secret_files.add(rel_path)
        is_review_sensitive = is_secret or role == "ci" or bool(
            _REVIEW_SENSITIVE_PATH_RE.search(rel_path)
        )
        files.append(
            FileEntry(
                path=rel_path,
                additions=adds,
                deletions=dels,
                role=role,
                is_binary=is_binary,
                is_secret_file=is_secret,
                is_review_sensitive=is_review_sensitive,
            )
        )

    findings: list[SecretFinding] = [
        SecretFinding("sensitive-file", path, 0) for path in sorted(secret_files)
    ]
    findings.extend(_inspect_added_lines(raw_diff, secret_files))
    secret_alert_counts = dict(sorted(Counter(item.rule for item in findings).items()))
    secret_count = len(findings)

    additions = sum(item.additions for item in files)
    deletions = sum(item.deletions for item in files)
    source_files = sum(1 for item in files if item.role == "source")
    source_additions = sum(item.additions for item in files if item.role == "source")
    test_files = sum(1 for item in files if item.role == "test")
    test_additions = sum(item.additions for item in files if item.role == "test")
    test_deletions = sum(item.deletions for item in files if item.role == "test")
    test_net_deletions = max(0, test_deletions - test_additions) if source_additions > 0 else 0
    docs_files = sum(1 for item in files if item.role == "docs")
    ci_files = sum(1 for item in files if item.role == "ci")
    binary_files = sum(1 for item in files if item.is_binary)
    submodule_files = sum(1 for item in files if item.role == "submodule")
    lockfiles_changed = sum(1 for item in files if item.role == "lockfile")
    sensitive_files_count = sum(1 for item in files if item.is_review_sensitive)

    size_label = _size_label(additions + deletions)
    size_exceeded = normalized_cap != "off" and SIZE_ORDER[size_label] >= SIZE_ORDER[normalized_cap]
    zero_test_source_edit = source_files > 0 and test_files == 0
    zero_test_blocked = fail_on_zero_tests and zero_test_source_edit
    modules = _extract_modules(files)
    module_count = len(modules)

    evidence_row, evidence_failed = _evaluate_execution_evidence(
        evidence_path,
        head_sha,
        root=root,
        working_tree=working_tree,
        working_tree_dirty=working_tree_dirty,
        untracked_count=untracked_count,
        raw_diff_sha256=diff_sha256,
    )

    checks: list[dict[str, str]] = [
        {
            "name": "secret-hygiene",
            "status": (
                ("FAIL" if fail_on_secrets else "WARN") if secret_count > 0 else "PASS"
            ),
            "detail": (
                f"{secret_count} potential secret or sensitive-file alert(s)"
                if secret_count > 0
                else "0 credential patterns or sensitive files detected"
            ),
        },
        {
            "name": "diff-scope",
            "status": (
                "FAIL"
                if size_exceeded
                else ("WARN" if size_label in {"L", "XL"} else "PASS")
            ),
            "detail": f"PR size {size_label} (+{additions}/-{deletions})",
        },
        {
            "name": "test-coverage-touch",
            "status": (
                "SKIP"
                if source_files == 0
                else (
                    ("FAIL" if zero_test_blocked else "WARN")
                    if zero_test_source_edit
                    else ("WARN" if test_net_deletions > 0 else "PASS")
                )
            ),
            "detail": (
                "No non-test source files modified"
                if source_files == 0
                else (
                    f"{source_files} source file(s) changed with 0 test files touched"
                    if zero_test_source_edit
                    else (
                        f"{test_files} test file(s) touched with net -{test_net_deletions} line(s)"
                        if test_net_deletions > 0
                        else f"{test_files} test file(s) updated alongside {source_files} source"
                    )
                )
            ),
        },
        {
            "name": "ci-workflow-touch",
            "status": "WARN" if ci_files > 0 else "PASS",
            "detail": f"{ci_files} CI/workflow file(s) modified",
        },
        {
            "name": "module-blast-radius",
            "status": "WARN" if module_count >= 3 else "PASS",
            "detail": f"{module_count} distinct code module(s) touched",
        },
        {
            "name": "diff-integrity",
            "status": (
                "WARN" if (shallow_clone or raw_truncated or untracked_count > 0) else "PASS"
            ),
            "detail": (
                "Incomplete diff visibility (shallow, truncated, or untracked files present)"
                if (shallow_clone or raw_truncated or untracked_count > 0)
                else "Full diff scanned"
            ),
        },
        {
            "name": "execution-evidence",
            "status": str(evidence_row["status"]),
            "detail": f"{evidence_row['verdict']} ({evidence_row['reason']})",
        },
    ]

    blockers: list[str] = []
    if fail_on_secrets and secret_count > 0:
        blockers.append(f"secret-hygiene ({secret_count})")
    if evidence_failed:
        blockers.append("execution-evidence (fail)")
    if size_exceeded:
        blockers.append(f"diff-scope ({size_label} >= {normalized_cap})")
    if zero_test_blocked:
        blockers.append("test-coverage-touch (0 test files)")

    if blockers:
        topology = TOPOLOGY_ESCALATE_GUARD
        risk = RISK_BLOCKED
        reason = f"Blocked by {', '.join(blockers)}; resolve findings before merge."
    elif secret_count > 0 or size_label == "XL":
        topology = TOPOLOGY_ESCALATE_GUARD
        risk = RISK_HIGH
        reason = "High-risk diff scope or secret warning; split and audit before approval."
    elif size_label == "L" or module_count >= 3:
        topology = TOPOLOGY_PARALLEL_MODULE_SPLIT
        risk = RISK_HIGH if (zero_test_source_edit or ci_files > 0) else RISK_MEDIUM
        reason = "Multi-module or large change; review module boundaries then integrate."
    elif (
        size_label == "M"
        or zero_test_source_edit
        or ci_files > 0
        or len(files) > 3
        or test_net_deletions > 0
        or shallow_clone
        or raw_truncated
    ):
        topology = TOPOLOGY_SEQUENTIAL_CHECKLIST
        risk = RISK_MEDIUM
        reason = "Run a sequential code, sensitive-path, and verification checklist review."
    else:
        topology = TOPOLOGY_SINGLE_PASS
        risk = RISK_LOW
        reason = "Focused diff; single-pass review is sufficient."

    body: dict[str, Any] = {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "mode": "local-read-only",
        "zero_source": True,
        "is_correctness_proof": False,
        "release_authorized": False,
        "status": "BLOCKED" if blockers else "OK",
        "base_ref": resolved_base,
        "head_sha": head_sha,
        "diff_sha256": diff_sha256,
        "diff_bytes": len(raw_diff),
        "raw_truncated": raw_truncated,
        "shallow_clone": shallow_clone,
        "summary": {
            "changed_files": len(files),
            "test_files": test_files,
            "sensitive_files_count": sensitive_files_count,
            "execution_evidence": evidence_row,
        },
        "counts": {
            "changed_files": len(files),
            "source_files": source_files,
            "test_files": test_files,
            "docs_files": docs_files,
            "ci_files": ci_files,
            "binary_files": binary_files,
            "submodule_files": submodule_files,
            "lockfiles_changed": lockfiles_changed,
            "sensitive_files": sensitive_files_count,
            "untracked_files": untracked_count,
            "secret_alerts": secret_count,
            "additions": additions,
            "deletions": deletions,
            "test_net_deletions": test_net_deletions,
        },
        "size_label": size_label,
        "size_exceeded": size_exceeded,
        "modules_touched_count": module_count,
        "topology": topology,
        "risk": risk,
        "reason": reason,
        "blockers": blockers,
        "checks": checks,
        "review_stages": _build_review_stages(
            topology,
            modules if include_paths else [],
            zero_test_source_edit,
        ),
        "secret_alert_counts": secret_alert_counts,
    }
    if include_paths:
        body["modules_touched"] = modules
        body["paths"] = [item.path for item in files]
        body["sensitive_paths"] = [item.path for item in files if item.is_review_sensitive]
        body["secret_alerts"] = [
            {"rule": item.rule, "file": item.file, "line": item.line}
            for item in findings[:50]
        ]

    payload = {**body, "receipt_sha256": _canonical_digest(body)}
    return payload, 1 if blockers else 0


def _build_parser() -> _JsonArgParser:
    parser = _JsonArgParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="Git checkout path")
    parser.add_argument("--base", default="", help="Base Git ref for merge-base diff")
    parser.add_argument(
        "--working-tree",
        action="store_true",
        help="Compare HEAD against staged/unstaged working tree changes",
    )
    parser.add_argument(
        "--max-pr-size",
        default="off",
        help="Optional size blocker: off, S, M, L, or XL",
    )
    parser.add_argument(
        "--no-fail-on-secrets",
        action="store_true",
        help="Warn instead of blocking on secret alerts",
    )
    parser.add_argument(
        "--fail-on-zero-tests",
        action="store_true",
        help="Block when source files change without test file updates",
    )
    parser.add_argument(
        "--evidence",
        default=None,
        help="Optional tools/evidence.py observation JSON file to verify against HEAD",
    )
    parser.add_argument(
        "--include-paths",
        action="store_true",
        help="Include relative file paths for private local review (omitted by default)",
    )
    return parser


def main(args: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        parsed = parser.parse_args(sys.argv[1:] if args is None else args)
        payload, code = analyze_repo(
            Path(parsed.repo),
            base_ref=parsed.base,
            working_tree=bool(parsed.working_tree),
            max_pr_size=parsed.max_pr_size,
            fail_on_secrets=not bool(parsed.no_fail_on_secrets),
            fail_on_zero_tests=bool(parsed.fail_on_zero_tests),
            evidence_path=parsed.evidence,
            include_paths=bool(parsed.include_paths),
        )
    except GuardError as exc:
        print(json.dumps({"error": str(exc)}, sort_keys=True))
        return 2
    print(json.dumps(payload, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
