"""Validate the skill package, links, boundary, and four shipping outcomes offline."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
_SKILL_NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_FENCE_RE = re.compile(r"(```.*?```|~~~.*?~~~)", re.DOTALL)
_LINK_RE = re.compile(r"\]\(([^)]+)\)")


def _load_frontmatter() -> Any:
    path = Path(__file__).resolve().with_name("frontmatter.py")
    spec = importlib.util.spec_from_file_location("_adaptorch_frontmatter_verify", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("frontmatter_unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_FRONTMATTER = _load_frontmatter()


def require(ok: object, reason: object) -> None:
    if not ok:
        raise RuntimeError(str(reason))


def check_markdown_links(doc_path: Path, root: Path = ROOT) -> None:
    """Verify every relative Markdown link (ignoring #fragments and code fences) resolves inside root."""
    text = doc_path.read_text(encoding="utf-8")
    stripped = _FENCE_RE.sub("", text)
    resolved_root = root.resolve()
    for raw_target in _LINK_RE.findall(stripped):
        target = raw_target.strip()
        if not target or target.startswith(("https://", "http://", "mailto:", "#")):
            continue
        relative_part = target.split("#", 1)[0]
        if not relative_part:
            continue
        candidate = (doc_path.parent / relative_part).resolve()
        require(
            candidate.is_relative_to(resolved_root) and candidate.exists(),
            f"{doc_path.relative_to(root)} -> {raw_target}",
        )


def main() -> None:
    names: set[str] = set()
    terms = (ROOT / "LICENSE").read_bytes()
    for file in sorted((ROOT / "skills").glob("*/SKILL.md")):
        doc = file.read_text(encoding="utf-8")
        fields, body = _FRONTMATTER.parse_skill_frontmatter(doc)
        name = fields["name"]
        require(name == file.parent.name, file)
        require(_SKILL_NAME_RE.fullmatch(name), name)
        require(0 < len(fields["description"]) <= 1024, name)
        require(0 < len(body.strip().splitlines()) <= 500, name)
        # Installers copy one skill folder, and ClassicMate Installation and Use License asks every copy to carry its notice.
        require(fields.get("license") == "ClassicMate Installation and Use License. Copyright (c) 2026 ClassicMate. LICENSE.txt has complete terms", f"{name}: license")
        notice = file.parent / "LICENSE.txt"
        require(notice.is_file() and notice.read_bytes() == terms, f"{name}: LICENSE.txt")
        card_path = file.parent / "agents" / "openai.yaml"
        require(card_path.is_file(), card_path)
        card = _FRONTMATTER.parse_openai_yaml(card_path.read_text(encoding="utf-8"))
        require(bool(card.get("display_name")), card_path)
        short_desc = card.get("short_description", "")
        require(25 <= len(short_desc) <= 64, card_path)
        default_prompt = card.get("default_prompt", "")
        require(default_prompt.startswith(f"Use ${name} "), card_path)
        names.add(name)

    index = json.loads((ROOT / "skills.sh.json").read_text(encoding="utf-8"))
    grouped = [name for group in index["groupings"] for name in group["skills"]]
    require(len(grouped) == len(names) >= 1 and set(grouped) == names, "skill index")

    plugin = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    version = plugin.get("version")
    require(isinstance(version, str) and _SEMVER_RE.fullmatch(version), "plugin.json version")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    require(f'\nversion = "{version}"\n' in pyproject, "pyproject.toml version")
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    require([entry["name"] for entry in market["plugins"]] == [plugin["name"]], "marketplace entry")
    for path in ["plugin.json", ".codex-plugin/plugin.json", ".claude-plugin/plugin.json"]:
        meta = json.loads((ROOT / path).read_text(encoding="utf-8"))
        require(meta["name"] == "adaptorch-skills" and meta["version"] == version, path)

    # A command in the docs names the release and the installer that were checked, never whatever is newest.
    installer = json.loads((ROOT / "checks/installer/package.json").read_text(encoding="utf-8"))["dependencies"]["skills"]
    for doc in [ROOT / "README.md", ROOT / "README.ko.md", *sorted((ROOT / "docs").glob("*.md"))]:
        text = doc.read_text(encoding="utf-8")
        require(set(re.findall(r"adaptorch-skills(@v[\d.]*\d|(?= adaptorch-gate))", text)) <= {f"@v{version}"}, f"{doc.name}: release")
        require(set(re.findall(r"npx (\S+) add", text)) <= {f"skills@{installer}"}, f"{doc.name}: installer")

    for path in ["README.md", "README.ko.md"]:
        readme_path = ROOT / path
        check_markdown_links(readme_path, ROOT)
        readme = readme_path.read_text(encoding="utf-8")
        for skill in names:
            require("skills/" + skill + "/SKILL.md" in readme, skill)

    check_markdown_links(ROOT / "CONTRIBUTING.md", ROOT)
    for doc_file in sorted((ROOT / "docs").glob("*.md")):
        check_markdown_links(doc_file, ROOT)
    for skill_file in sorted((ROOT / "skills").glob("*/SKILL.md")):
        check_markdown_links(skill_file, ROOT)

    for file in (ROOT / "skills").glob("*/*"):
        allowed = {"SKILL.md", "LICENSE.txt", "agents"} | ({"scripts"} if file.parent.name == "adaptorch-verify" else set())
        require(file.name in allowed and not file.is_symlink(), file)
    scripts = [file.name for file in (ROOT / "skills/adaptorch-verify/scripts").iterdir()]
    require(scripts == ["test_gate.py"], "bundled scripts")

    subprocess.run([sys.executable, "checks/boundary.py"], cwd=ROOT, check=True)
    subprocess.run([sys.executable, "checks/catalog.py"], cwd=ROOT, check=True)
    for module, test, expected in [
        ("unittest", "examples.test_shipping.MissingRates", "skip"),
        ("unittest", "examples.test_shipping.WithRates", "pass"),
        ("examples.one_cent", "MissingRates", "skip"),
        ("examples.one_cent", "WithRates", "failure"),
    ]:
        result = subprocess.run(
            [sys.executable, "-m", module, "-v", test],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        output = result.stderr + result.stdout
        print(f"{module} {test}: expected {expected}, exit {result.returncode}")
        require("Ran 1 test" in output, test)
        require(result.returncode == (1 if expected == "failure" else 0), test)
        if expected == "skip":
            require("rate table missing" in output and "OK (skipped=1)" in output, test)
        elif expected == "pass":
            require("... ok" in output and output.strip().endswith("OK"), test)
        else:
            require("AssertionError: 501 != 500" in output, test)
            require("FAILED (failures=1)" in output, test)
    print(f"Validated {len(names)} skills, links, boundary and four shipping outcomes.")


if __name__ == "__main__":
    main()
