"""Fail if this public skills repository leaks proprietary logic, binaries, or secrets."""

from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SKIP_DIRS: frozenset[str] = frozenset({
    ".git",
    "__pycache__",
    ".ruff_cache",
    ".mypy_cache",
    ".venv",
})

ALLOWED_INTERNAL_IMPORTS: frozenset[str] = frozenset({
    "tools",
    "checks",
    "examples",
    "frontmatter",
    "boundary",
    "evidence",
    "check_run",
    "plan",
    "junit_evidence",
    "pr_guard",
    "synthesize",
})

FORBIDDEN_SUFFIXES: frozenset[str] = frozenset({
    ".so",
    ".pyd",
    ".pyc",
    ".pyo",
    ".whl",
    ".wasm",
    ".rs",
    ".dll",
    ".dylib",
})

SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "provider key": re.compile(r"\bsk-(?:proj-|ant-|live-)?[A-Za-z0-9_-]{20,}\b"),
    "github token": re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr|github_pat)_[A-Za-z0-9_]{20,}\b"),
    "adaptorch key": re.compile(r"\bado_(?:live|prod)_[A-Za-z0-9_-]{12,}\b"),
    "aws access key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "local absolute path": re.compile(r"(?:/home/[A-Za-z0-9_-]+|/mnt/[a-zA-Z]/Users/)"),
}

# Anti-reversing guard: reject proprietary engine identifiers or local tampering
# heuristics from ever shipping in the public skills repository.
FORBIDDEN_IP_PATTERNS: dict[str, re.Pattern[str]] = {
    "engine internal symbol": re.compile(
        r"\b(?:pareto_raw_weight|cek_secret_margin|pesco_rsi|pesco_scm|aeg_te|vault/|"
        r"evaluate_execution_receipt|attestation_signer|DEFAULT_LOCAL_ATTESTATION_KEY|"
        r"scm_core|scm_pesco|scm_curriculum|scm_meta|scm_verify|scm_causal|scm_experience|"
        r"scm_runtime_bridge|scm\s+agi|classiccore|cc_core|cc_replay|lean4export|"
        r"classicmate[- ]h1|h1-rs|Horn\.lean|ClassicCoreHorn|classiccore_bridge|"
        r"everlink1?|betting_cs|saffron_alpha|conformal_gate|verification_posterior|"
        r"selective_risk|switch_dr|empirical_bernstein|cse_ncmh|vera_engine|"
        r"AdaptOrchSelfInvariants|AdaptOrchActionSelfInvariants)\b",
        re.IGNORECASE,
    ),
    "local tampering heuristic": re.compile(
        r"\b(?:TRIVIAL_ASSERTION_RE|SKIP_ADDED_RE|REAL_ASSERTION_RE|"
        r"TEST_TAMPERING_TRIVIAL_ASSERTION|TEST_TAMPERING_SKIP_ADDED|"
        r"TEST_TAMPERING_ASSERTION_DELETED|scan_unified_diff|local_audit)\b"
    ),
    "zero-byok header emission": re.compile(r'["\']X-Provider-Key["\']'),
}

TEXT_CHECK_SKIP_FILES: frozenset[str] = frozenset({
    "checks/boundary.py",
})


def _should_skip_dir(rel_dir: str, name: str) -> bool:
    if name in SKIP_DIRS:
        return True
    return name == "node_modules" and rel_dir in {"checks/installer", "."}


def inspect_tree(root: Path = ROOT) -> list[str]:
    """Inspect *root* for symlinks, binaries, secrets, IP patterns, and non-stdlib imports."""
    errors: list[str] = []
    for directory, subdirectories, filenames in os.walk(root, followlinks=False):
        directory_path = Path(directory)
        rel_dir = directory_path.relative_to(root).as_posix()
        for name in list(subdirectories):
            path = directory_path / name
            if path.is_symlink():
                errors.append(f"symlink directory: {path.relative_to(root).as_posix()}")
                subdirectories.remove(name)
            elif _should_skip_dir(rel_dir, name):
                subdirectories.remove(name)
        for name in filenames:
            path = directory_path / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                errors.append(f"symlink file: {relative}")
                continue
            if path.suffix.lower() in FORBIDDEN_SUFFIXES:
                errors.append(f"forbidden binary or compiled artifact: {relative}")
                continue
            if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".ico", ".gif"}:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                errors.append(f"unreadable or non-text file: {relative}")
                continue
            if relative not in TEXT_CHECK_SKIP_FILES:
                for label, pattern in SECRET_PATTERNS.items():
                    if pattern.search(text):
                        errors.append(f"possible {label}: {relative}")
                for label, pattern in FORBIDDEN_IP_PATTERNS.items():
                    if pattern.search(text):
                        errors.append(f"anti-reversing violation ({label}): {relative}")
            if path.suffix != ".py":
                continue
            try:
                tree = ast.parse(text, filename=relative)
            except SyntaxError:
                errors.append(f"invalid Python: {relative}")
                continue
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                for module in names:
                    module_root = module.split(".", 1)[0]
                    if (
                        module_root not in ALLOWED_INTERNAL_IMPORTS
                        and module_root not in sys.stdlib_module_names
                    ):
                        errors.append(f"non-stdlib import ({module_root}): {relative}")
    return sorted(set(errors))


def main() -> int:
    errors = inspect_tree(ROOT)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("Public distribution boundary passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
