"""Read-only local PR diff structural advisor and Zero-Source digest emitter."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import json
import math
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
    "-c",
    "diff.autoRefreshIndex=true",  # or a file that was only touched counts as edited
    "--no-pager",
)
_DIFF_FLAGS: tuple[str, ...] = ("--no-ext-diff", "--submodule=short")
# With a fixed limit, or a low diff.renameLimit turns a moved file into new lines.
_FIND_RENAMES: tuple[str, ...] = ("--find-renames", "-l1000")

_GIT_REF_RE = re.compile(r"^[A-Za-z0-9_./~^][A-Za-z0-9_./~^-]{0,127}\Z")
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|specs?)/|"
    r"(?:^|/)test_[^/]+$|"
    r"(?-i:(?:^|/)(?:tests\.py|tests?\.[cm]?[jt]sx?)$)|"  # tests.py of a Django app, test.js next to index.js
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
_SAFE_ENV_TEMPLATE_RE = re.compile(  # .env.example, and .env.local.example as Next.js projects name it
    r"\.env(?:\.[a-z0-9_-]+)*\.(?:example|sample|template|dist|schema|defaults)"
)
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
# A database password that is only a variable or a placeholder. A default, as in ${PW:-secret}, can be a real one,
# and people leave the brackets of a template around a real one: a digit inside <...> or [...] counts as real.
_NO_PASSWORD = (
    r"(?:\$\{(?:(?:[\w.$()\['\"\]!]|\?(?=\.)){1,200}|(?:env|ssm|self|opt|param):[\w./][\w./-]{0,200})\}|"
    r"\$?\{\{[^{}@\s,|]{1,200}\}\}|#?\{[^{}:@\s,|]{1,200}\}|\$\([^()@\s]{1,200}\)|"
    r"\$(?:[A-Za-z_]{1,200}|[A-Z_][A-Z0-9_]{1,200}|env:\w{1,200})|%\(\w{1,200}\)s|%[A-Z_][A-Z0-9_]{0,200}%|"
    r"<[^<>@\s0-9]{1,200}>|\[[^\[\]@\s0-9]{1,200}\]|"
    r"[A-Z_-]{0,40}PASSWORD[A-Z_-]{0,40}|\*{8,200})"
)
# re.ASCII, because Korean, Chinese and Japanese write the next word right after a token. (?a:...) does it for the
# border alone.
_CREDENTIAL_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key-header", _PEM_BEGIN_RE),
    # Without a known prefix there must be a digit or a capital letter. The long class names of scikit-learn, such as
    # sk-toggleable__label, have none. The range at the start holds letters with accents: a Polish or Swedish word can
    # end in "sk" after one.
    (
        "api-key-sk",
        re.compile(
            r"(?<![\w\u00c0-\u036f])sk-(?:proj-|ant-|live-|(?=[a-z_-]{0,60}[A-Z0-9]))[A-Za-z0-9_-]{20,}\b", re.ASCII
        ),
    ),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr|github_pat)_[A-Za-z0-9_]{20,}\b", re.ASCII)),
    ("adaptorch-token", re.compile(r"\bado_(?:live|prod)_[A-Za-z0-9_-]{12,}\b", re.ASCII)),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b", re.ASCII)),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35,}\b", re.ASCII)),
    ("slack-token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{16,}\b", re.ASCII)),
    ("stripe-key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{20,}\b", re.ASCII)),
    ("groq-api-key", re.compile(r"\bgsk_[0-9A-Za-z]{24,}\b", re.ASCII)),
    ("hf-token", re.compile(r"\bhf_[0-9A-Za-z]{24,}\b", re.ASCII)),
    ("npm-token", re.compile(r"\bnpm_[0-9A-Za-z]{24,}\b", re.ASCII)),
    ("pypi-token", re.compile(r"\bpypi-(?=[a-z_-]{0,60}[A-Z0-9])[0-9A-Za-z_-]{24,}\b", re.ASCII)),
    ("gitlab-token", re.compile(r"\bglpat-[0-9A-Za-z_-]{20,}\b", re.ASCII)),
    ("stripe-webhook-secret", re.compile(r"\bwhsec_[0-9A-Za-z]{24,}\b", re.ASCII)),
    ("supabase-token", re.compile(r"\bsbp_[0-9a-f]{40}\b", re.ASCII)),
    ("digitalocean-token", re.compile(r"\bdop_v1_[0-9a-f]{64}\b", re.ASCII)),
    ("xai-api-key", re.compile(r"\bxai-[A-Za-z0-9]{32,}\b", re.ASCII)),
    ("sendgrid-api-key", re.compile(r"\bSG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}\b", re.ASCII)),
    (
        "db-uri-password",
        re.compile(
            r"(?a:\b)(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^:\s/]+:"
            rf"(?!{_NO_PASSWORD}@)[^@\s]{{8,2048}}@"
        ),
    ),
)

_SECRET_ASSIGNMENT_RE = re.compile(
    r"""(?i)(?:^|[\s,{(])(?:[A-Za-z0-9_.-]*(?:secret|token|api[_-]?key|apikey|passwd|password|"""
    r"""private[_-]?key|access[_-]?key|client[_-]?secret|auth[_-]?key|signing[_-]?key))"""
    r"""\s*[:=]\s*(?:["']([^"'\s]{20,128})["']|([^\s"';,)}\](]{20,128}))"""
)
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_HEX_DIGEST_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
_SAFE_SECRET_SUBSTRINGS: tuple[str, ...] = (
    "placeholder",
    "example",
    "changeme",
    "your_",
    "your-",
    "xxxx",
    "0000",
    "123456",
    "${",
    "{{",
    "://",
)
_SAFE_SECRET_WORD_RE = re.compile(
    r"(?:^|[^a-z0-9])(?:test|tests|testing|dummy|sample|example|fake|mock|"
    r"placeholder|changeme|redacted)(?:$|[^a-z0-9])"
)
_PATH_EXT_RE = re.compile(
    r"\.(?:py|js|jsx|ts|tsx|mjs|cjs|go|rs|java|rb|php|json|ya?ml|toml|ini|cfg|"
    r"conf|txt|md|rst|sh|bash|pem|key|crt|cer|p12|pfx|env|sql|xml|csv|html|css|svg|png|jpg)$"
)

_UNTRUSTED_EVENT_EXPR = (
    r"\$\{\{\s*github\.event\.(?:"
    r"issue\.(?:title|body)|"
    r"pull_request\.(?:title|body|head\.ref|head\.label)|"
    r"comment\.body|"
    r"review\.body|"
    r"review_comment\.body|"
    r"discussion\.(?:title|body)|"
    r"head_commit\.(?:message|author\.name|author\.email)|"
    r"commits\[[^\]]*\]\.message"
    r")\b"
)
_UNSAFE_SCRIPT_KEYS = frozenset({"run", "script", "command", "shell", "args"})
_ENV_KEY_BINDING_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*['\"]?\$\{\{")
_YAML_KEY_LINE_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*:(.*)$")
_BROAD_WRITE_PERM_RE = re.compile(
    r"^\s*(?:contents|id-token|actions|packages|security-events|statuses|pull-requests)\s*:\s*write\b"
)
_CHECKOUT_USES_RE = re.compile(r"^\s*uses\s*:\s*['\"]?actions/checkout@", re.IGNORECASE)
_CHECKOUT_HEAD_REF_RE = re.compile(
    r"^\s*ref\s*:\s*['\"]?\$\{\{\s*github\.event\.pull_request\.head\.(?:sha|ref)\s*\}\}"
)
_CI_HAZARD_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "workflow-pull-request-target",
        re.compile(r"^\s*(?:on\s*:\s*(?:\[[^\]]*\b)?|-\s*)?pull_request_target\b"),
    ),
    ("workflow-write-all-permissions", re.compile(r"^\s*permissions\s*:\s*write-all\b")),
    (
        "workflow-unpinned-mutable-ref",
        re.compile(
            r"""^\s*(?:-\s*)?uses\s*:\s*["']?[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+"""
            r"""@(?:main|master|HEAD|latest|dev|develop)(?:["']|\s|#|$)"""
        ),
    ),
    ("workflow-script-injection", re.compile(_UNTRUSTED_EVENT_EXPR)),
)


def _shannon_entropy(text: str) -> float:
    if not text:
        return 0.0
    length = len(text)
    counts = Counter(text)
    return -sum((count / length) * math.log2(count / length) for count in counts.values())


def _is_path_like_candidate(candidate: str, lowered: str) -> bool:
    if candidate.startswith(("/", "./", "../", "~/")):
        return True
    return candidate.count("/") >= 2 and bool(_PATH_EXT_RE.search(lowered))


def _detect_high_entropy_secret(added_text: str) -> bool:
    for match in _SECRET_ASSIGNMENT_RE.finditer(added_text):
        candidate = match.group(1) or match.group(2)
        if not candidate:
            continue
        lowered = candidate.lower()
        if any(token in lowered for token in _SAFE_SECRET_SUBSTRINGS):
            continue
        if _SAFE_SECRET_WORD_RE.search(lowered):
            continue
        if _is_path_like_candidate(candidate, lowered):
            continue
        if _UUID_RE.fullmatch(candidate) or _HEX_DIGEST_RE.fullmatch(candidate):
            continue
        classes = (
            any(ch.islower() for ch in candidate)
            + any(ch.isupper() for ch in candidate)
            + any(ch.isdigit() for ch in candidate)
            + any(not ch.isalnum() for ch in candidate)
        )
        if classes >= 3 and _shannon_entropy(candidate) >= 3.8:
            return True
    return False


class _CiWorkflowAnalyzer:
    """Stateful indentation-aware YAML analyzer for CI supply-chain hazards."""

    def __init__(self) -> None:
        self._stack: list[tuple[int, str]] = []
        self._saw_pr_target = False
        self._checkout_step_indent: int | None = None

    def reset_hunk(self) -> None:
        self._stack.clear()
        self._checkout_step_indent = None

    def feed(self, text: str, *, is_added: bool) -> list[str]:
        stripped = text.lstrip()
        if not stripped or stripped.startswith("#"):
            return []

        raw_indent = len(text) - len(stripped)
        is_list_item = stripped.startswith("- ") or stripped == "-"
        body = (
            stripped[2:].lstrip()
            if stripped.startswith("- ")
            else ("" if stripped == "-" else stripped)
        )
        content_indent = raw_indent + (len(stripped) - len(body)) if is_list_item else raw_indent

        if is_list_item:
            while self._stack and self._stack[-1][0] >= raw_indent:
                self._stack.pop()
            if self._checkout_step_indent is not None and raw_indent < self._checkout_step_indent:
                self._checkout_step_indent = None
        else:
            while self._stack and self._stack[-1][0] >= content_indent:
                self._stack.pop()
            if self._checkout_step_indent is not None and content_indent < self._checkout_step_indent:
                self._checkout_step_indent = None

        enclosing_key = self._stack[-1][1] if self._stack else ""
        in_env_block = enclosing_key == "env"
        in_permissions_block = enclosing_key == "permissions"
        in_checkout_with = (
            enclosing_key == "with"
            and self._checkout_step_indent is not None
            and self._stack[-1][0] >= self._checkout_step_indent
        )

        if _CI_HAZARD_RULES[0][1].search(text):
            self._saw_pr_target = True

        hits: list[str] = []
        if is_added:
            for rule_name, pattern in _CI_HAZARD_RULES:
                if not pattern.search(text):
                    continue
                if rule_name == "workflow-script-injection":
                    env_match = _ENV_KEY_BINDING_RE.match(body)
                    if (
                        in_env_block
                        and env_match
                        and env_match.group(1).lower() not in _UNSAFE_SCRIPT_KEYS
                    ):
                        continue
                hits.append(rule_name)
            if in_permissions_block and _BROAD_WRITE_PERM_RE.match(body):
                hits.append("workflow-broad-write-permission")
            if self._saw_pr_target and in_checkout_with and _CHECKOUT_HEAD_REF_RE.match(body):
                hits.append("workflow-pr-target-head-checkout")

        if _CHECKOUT_USES_RE.match(body):
            self._checkout_step_indent = content_indent

        key_match = _YAML_KEY_LINE_RE.match(body)
        if key_match:
            key_name = key_match.group(1).lower()
            rest_val = key_match.group(2).strip()
            if rest_val.startswith("#"):
                rest_val = ""
            if rest_val in {"", "|", "|-", "|+", ">", ">-", ">+"}:
                self._stack.append((content_indent, key_name))
                if key_name == "uses" and _CHECKOUT_USES_RE.match(body):
                    self._checkout_step_indent = content_indent
        return hits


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
    version: str = ""  # "staged" or "committed", if the file on disk does not hold it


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
    flags = [*_FIND_RENAMES, "--no-color", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/"]
    cmd = ["git", *_GIT_SAFE_CONFIG, "diff", *_DIFF_FLAGS, *flags, *range_args, "--"]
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


def _is_secret_filename(rel_path: str) -> bool:
    # Some names only look different, such as ".env\r" from a script with Windows line ends.
    name = Path(rel_path).name.strip().strip("\"'").strip().lower()
    # A workflow such as secrets-scan.yml holds no secrets. The rules for keys still read its added lines.
    if _SAFE_ENV_TEMPLATE_RE.fullmatch(name) or _CI_PATH_RE.search(rel_path):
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


def _parse_numstat_z(data: bytes) -> list[tuple[str, str, int, int, bool]]:
    """Return for each file its name, its name before a rename, added and removed lines, and whether it is binary."""
    entries: list[tuple[str, str, int, int, bool]] = []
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
            rel_path = tokens[idx + 2].decode("utf-8", errors="replace")
            old_path = tokens[idx + 1].decode("utf-8", errors="replace")
            idx += 3
        else:
            rel_path = old_path = path_raw.decode("utf-8", errors="replace")
            idx += 1
        if add_raw == b"-" or del_raw == b"-":
            entries.append((rel_path, old_path, 0, 0, True))
        else:
            entries.append((rel_path, old_path, int(add_raw), int(del_raw), False))
    return entries


def _changed_files(root: Path, range_args: list[str]) -> list[tuple[str, int, int, bool]]:
    """Return for each file its name, added and removed lines, and whether it is binary.

    A moved file comes under both names: the old one with all its lines removed, the new one with the lines that
    differ. So a test file does not pass unnoticed under a name that no test runner collects.
    """

    def numstat(*renames: str) -> list[tuple[str, str, int, int, bool]]:
        proc = _run_git(root, ["diff", *_DIFF_FLAGS, *renames, "--numstat", "-z", *range_args, "--"])
        if proc.returncode not in (0, 1):
            raise GuardError("git_diff_failed")
        return _parse_numstat_z(proc.stdout)

    moved = {path: adds for path, old_path, adds, _, _ in numstat(*_FIND_RENAMES) if path != old_path}
    return [
        (path, moved.get(path, adds), 0 if path in moved else dels, is_binary)
        for path, _, adds, dels, is_binary in numstat("--no-renames")
    ]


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
            submodules.add(path_raw.decode("utf-8", errors="replace"))
    return submodules


def _unquote_git_path(text: str) -> str:
    """Undo the quotes that Git puts around a name with a quote, a backslash or a control character."""
    if len(text) < 2 or text[0] != '"' or text[-1] != '"':
        return text
    escapes = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, "\\": 92, '"': 34}
    out = bytearray()
    for octal, char, plain in re.findall(r'\\(?:([0-7]{3})|(.))|([^\\]+)', text[1:-1]):
        if octal:
            out.append(int(octal, 8))
        elif char in escapes:
            out.append(escapes[char])
        else:
            out += (plain or char).encode("utf-8")
    return out.decode("utf-8", errors="replace")


def _inspect_diff_hunks(
    raw_diff: bytes,
    secret_files: set[str],
    version: str,
) -> tuple[list[tuple[SecretFinding, str]], list[SecretFinding]]:
    """Return each finding with its line of text, and the CI hazards. The text never leaves this process."""
    findings: list[tuple[SecretFinding, str]] = []
    ci_hazards: list[SecretFinding] = []
    text = raw_diff.decode("utf-8", errors="replace")
    current_file = ""
    line_no = 0
    skip_current = False
    is_ci_file = False
    ci_analyzer = _CiWorkflowAnalyzer()
    in_hunk = False

    # splitlines() would also cut an added line at a form feed or a lone carriage return.
    for line in re.split(r"\r?\n", text):
        if line.startswith("diff --git "):
            current_file = ""
            line_no = 0
            skip_current = False
            is_ci_file = False
            ci_analyzer = _CiWorkflowAnalyzer()
            in_hunk = False
            continue
        # File headers end at the first hunk. After it, "+++ x" is an added line "++ x".
        if not in_hunk and line.startswith("+++ "):
            # Git ends a name that holds a space with a tab.
            target = _unquote_git_path(line[4:].removesuffix("\t"))
            if target == "/dev/null":
                current_file = ""
                skip_current = True
                is_ci_file = False
            else:
                current_file = target.removeprefix("b/")
                skip_current = current_file in secret_files
                is_ci_file = bool(_CI_PATH_RE.search(current_file))
            continue
        if line.startswith("@@ "):
            match = _HUNK_RE.match(line)
            line_no = int(match.group(1)) if match else 0
            ci_analyzer.reset_hunk()
            in_hunk = True
            continue
        if line.startswith("+"):
            added_text = line[1:]
            if not skip_current and current_file:
                matched_vendor = False
                for rule_name, pattern in _CREDENTIAL_RULES:
                    if pattern.search(added_text):
                        findings.append((SecretFinding(rule_name, current_file, line_no, version), added_text))
                        matched_vendor = True
                if not matched_vendor and _detect_high_entropy_secret(added_text):
                    finding = SecretFinding("generic-high-entropy-secret", current_file, line_no, version)
                    findings.append((finding, added_text))
            if is_ci_file and current_file:
                for hazard_rule in ci_analyzer.feed(added_text, is_added=True):
                    ci_hazards.append(SecretFinding(hazard_rule, current_file, max(1, line_no)))
            line_no += 1
        elif in_hunk and not line.startswith(("-", "\\")):  # a blank context line can lack its space
            if is_ci_file:
                ci_analyzer.feed(line[1:], is_added=False)
            line_no += 1
    return findings, ci_hazards


def _find_secrets(
    root: Path,
    versions: list[tuple[str, list[str]]],
) -> tuple[list[SecretFinding], list[SecretFinding], bool]:
    """Scan each version of the files, and report what one version adds to those before it."""
    findings: list[SecretFinding] = []
    ci_hazards: list[SecretFinding] = []
    seen: set[tuple[str, str, str]] = set()
    truncated = False
    for version, range_args in versions:
        secret_files = {path for path, *_ in _changed_files(root, range_args) if _is_secret_filename(path)}
        raw_diff, cut = _read_bounded_git_diff(root, range_args)
        truncated = truncated or cut
        found = [(SecretFinding("sensitive-file", path, 0, version), "") for path in sorted(secret_files)]
        added, hazards = _inspect_diff_hunks(raw_diff, secret_files, version)
        found.extend(added)
        if not version:  # the CI rules read the files under review, not the other versions
            ci_hazards = hazards
        findings.extend(item for item, text in found if (item.rule, item.file, text) not in seen)
        seen.update((item.rule, item.file, text) for item, text in found)
    return findings, ci_hazards, truncated


def _resolve_diff_range(
    workspace: Path,
    *,
    base_ref: str,
    working_tree: bool,
) -> tuple[str, list[str], bool]:
    shallow_proc = _run_git(workspace, ["rev-parse", "--is-shallow-repository"])
    shallow = shallow_proc.returncode == 0 and shallow_proc.stdout.strip() == b"true"

    # Git compares one commit with the working tree and a range with HEAD.
    if base_ref:
        validated = validate_git_ref(base_ref)
        verify = _run_git(workspace, ["rev-parse", "--verify", f"{validated}^{{commit}}"])
        if verify.returncode != 0:
            raise GuardError("unknown_base_ref")
        merge_base = _run_git(workspace, ["merge-base", validated, "HEAD"])
        if merge_base.returncode == 0:
            base_sha = merge_base.stdout.strip().decode("ascii", errors="ignore")
            if base_sha:
                return validated, [base_sha if working_tree else f"{base_sha}..HEAD"], shallow
        tip_sha = verify.stdout.strip().decode("ascii", errors="ignore")
        return validated, [tip_sha if working_tree else f"{tip_sha}..HEAD"], True

    if working_tree:
        return "HEAD", ["HEAD"], shallow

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
        except mod.Blocked:  # such as a file that was never added
            return None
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
    normalized_cap = max_pr_size.strip()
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
    changed = _changed_files(root, range_args)
    raw_proc = _run_git(
        root, ["diff", *_DIFF_FLAGS, "--no-renames", "--raw", "--no-abbrev", "-z", *range_args, "--"]
    )
    submodules = _parse_submodules_raw_z(raw_proc.stdout) if raw_proc.returncode in (0, 1) else set()
    untracked_count = 0
    if working_tree:
        untracked_proc = _run_git(root, ["ls-files", "--others", "--exclude-standard", "-z"])
        if untracked_proc.returncode == 0 and untracked_proc.stdout:
            untracked_count = sum(1 for item in untracked_proc.stdout.split(b"\0") if item)
    status_proc = _run_git(root, ["status", "--porcelain"])
    working_tree_dirty = status_proc.returncode == 0 and bool(status_proc.stdout.strip())

    raw_diff, _ = _read_bounded_git_diff(root, range_args)
    diff_sha256 = hashlib.sha256(raw_diff).hexdigest()

    files: list[FileEntry] = []
    for rel_path, adds, dels, is_binary in changed:
        is_submodule = rel_path in submodules
        role = _classify_file(rel_path, is_binary, is_submodule)
        is_secret = _is_secret_filename(rel_path)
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

    versions = [("", range_args)]
    if working_tree:  # the file on disk can be clean while the next commit or the last one holds a key
        if base_ref:
            versions.append(("committed", [f"{range_args[0]}..HEAD"]))
        versions.append(("staged", ["--cached", *range_args]))
    findings, ci_hazards, raw_truncated = _find_secrets(root, versions)
    not_on_disk = sum(1 for item in findings if item.version)
    secret_alert_counts = dict(sorted(Counter(item.rule for item in findings).items()))
    secret_count = len(findings)
    ci_hazard_counts = dict(sorted(Counter(item.rule for item in ci_hazards).items()))
    ci_hazards_count = len(ci_hazards)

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
    incomplete = shallow_clone or raw_truncated or untracked_count > 0
    last_commit_only = resolved_base == "HEAD~1" and not base_ref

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
                + (f", {not_on_disk} only in the staged or committed version" if not_on_disk else "")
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
            "status": "WARN" if (ci_files > 0 or ci_hazards_count > 0) else "PASS",
            "detail": (
                f"{ci_files} CI/workflow file(s) modified; {ci_hazards_count} supply-chain hazard(s)"
                if ci_hazards_count > 0
                else f"{ci_files} CI/workflow file(s) modified"
            ),
        },
        {
            "name": "module-blast-radius",
            "status": "WARN" if module_count >= 3 else "PASS",
            "detail": f"{module_count} distinct code module(s) touched",
        },
        {
            "name": "diff-integrity",
            "status": "WARN" if (incomplete or last_commit_only) else "PASS",
            "detail": (
                "Incomplete diff visibility (shallow, truncated, or untracked files present)"
                if incomplete
                else (
                    "Only the last commit scanned, no --base given"
                    if last_commit_only
                    else (
                        f"Text changes scanned, {binary_files} binary file(s) not read"
                        if binary_files
                        else "Full diff scanned"
                    )
                )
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
        risk = RISK_HIGH if (zero_test_source_edit or ci_files > 0 or ci_hazards_count > 0) else RISK_MEDIUM
        reason = "Multi-module or large change; review module boundaries then integrate."
    elif (
        size_label == "M"
        or zero_test_source_edit
        or ci_files > 0
        or ci_hazards_count > 0
        or len(files) > 3
        or test_net_deletions > 0
        or shallow_clone
        or raw_truncated
    ):
        topology = TOPOLOGY_SEQUENTIAL_CHECKLIST
        risk = RISK_HIGH if ci_hazards_count > 0 else RISK_MEDIUM
        reason = (
            f"{ci_hazards_count} CI supply-chain hazard(s) detected; audit triggers, permissions, and refs before approval."
            if ci_hazards_count > 0
            else "Run a sequential code, sensitive-path, and verification checklist review."
        )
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
            "ci_hazards": ci_hazards_count,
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
        "ci_hazard_counts": ci_hazard_counts,
    }
    if include_paths:
        body["modules_touched"] = modules
        body["paths"] = [item.path for item in files]
        body["sensitive_paths"] = [item.path for item in files if item.is_review_sensitive]
        body["secret_alerts"] = [
            {"rule": item.rule, "file": item.file, "line": item.line}
            | ({"version": item.version} if item.version else {})
            for item in findings[:50]
        ]
        body["ci_hazards"] = [
            {"rule": item.rule, "file": item.file, "line": item.line}
            for item in ci_hazards[:50]
        ]

    payload = {**body, "receipt_sha256": _canonical_digest(body)}
    return payload, 1 if blockers else 0


def _build_parser() -> _JsonArgParser:
    parser = _JsonArgParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="Git checkout path")
    parser.add_argument(
        "--base",
        default=None,
        help="Base Git ref for merge-base diff. Without it only the last commit is read",
    )
    parser.add_argument(
        "--working-tree",
        action="store_true",
        help="Include staged/unstaged changes: compare the working tree with HEAD, or with --base",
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
        help="Optional tools/evidence.py observation JSON file to compare with HEAD and your files",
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
            base_ref="" if parsed.base is None else validate_git_ref(parsed.base),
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
