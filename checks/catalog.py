"""Produce deterministic public pointers from the installable metadata."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
URL = "https://github.com/dmae97/adaptorch-skills"


def _load_frontmatter() -> Any:
    path = Path(__file__).resolve().with_name("frontmatter.py")
    spec = importlib.util.spec_from_file_location("_adaptorch_frontmatter_catalog", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("frontmatter_unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_FRONTMATTER = _load_frontmatter()


def render(root: Path = ROOT) -> dict[str, str]:
    plugin = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    codex = json.loads((root / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
    if (plugin["name"], plugin["version"]) != (codex["name"], codex["version"]):
        raise ValueError("Plugin versions differ")
    version = plugin["version"]
    installer = json.loads((root / "checks/installer/package.json").read_text(encoding="utf-8"))["dependencies"]["skills"]
    groups = json.loads((root / "skills.sh.json").read_text(encoding="utf-8"))["groupings"]
    available = {d.name for d in (root / "skills").iterdir() if d.is_dir()}
    rows: list[dict[str, str]] = []
    for group in groups:
        for name in group["skills"]:
            if name not in available:
                raise ValueError("Unknown skill")
            file = root / "skills" / name / "SKILL.md"
            doc = file.read_bytes()
            fields, _body = _FRONTMATTER.parse_skill_frontmatter(doc.decode("utf-8"))
            if fields["name"] != name:
                raise ValueError("Skill directory and ID differ")
            rows.append(
                {
                    "name": name,
                    "description": fields["description"],
                    "group": group["title"],
                    "documentation": f"{URL}/blob/main/skills/{name}/SKILL.md",
                    "install": f"npx skills@{installer} add dmae97/adaptorch-skills --skill {name}",
                    "skill_md_sha256": hashlib.sha256(doc).hexdigest(),
                }
            )
    info = {
        "project": "AdaptOrch Skills",
        "version": plugin["version"],
        "repository": URL,
        "license": f"{URL}/blob/main/LICENSE",
        "license_spdx": "LicenseRef-ClassicMate-Installation-and-Use",
        "skills": rows,
    }
    llms = [
        "# AdaptOrch Skills",
        "",
        "> Check what a coding agent tested, review pull requests and schedule dependent changes. Local checks need no AdaptOrch account.",
        "",
        "## Skills",
        "",
        *[f"- [{r['name']}]({r['documentation']}): {r['description']}" for r in rows],
        "",
        "## Reproduce and inspect",
        "",
        f"- [Install and test]({URL}#reproduce-it): A skipped test can hide a one-cent error.",
        f"- [한국어]({URL}/blob/main/README.ko.md): 설치, 재현 예제와 권한.",
        f"- [Test gate]({URL}/blob/main/docs/test-gate.md): Find tests that a change hid, rewrote or never ran, and new tests that show nothing.",
        f"- [Stop hook]({URL}/blob/main/docs/stop-hook.md): Send Claude Code back when a test went missing.",
        f"- [Local unittest adapter]({URL}/blob/main/docs/check-run.md): Requires a trusted Git checkout.",
        f"- [Evidence contract]({URL}/blob/main/docs/evidence.md): Classify supplied observations.",
        f"- [JUnit XML adapter]({URL}/blob/main/docs/junit-evidence.md): Verify pytest, vitest, jest, Go, or Cargo JUnit reports.",
        f"- [Planning contract]({URL}/blob/main/docs/plan.md): Shared paths, CPM, lower bounds, and timeline schedules.",
        f"- [Local PR guard]({URL}/blob/main/docs/pr-guard.md): Read-only diff checks and Zero-Source digest.",
        f"- [Claim synthesis]({URL}/blob/main/docs/synthesize.md): Provenance deduplication and competing claims.",
        f"- [Selection evaluation]({URL}/blob/main/docs/selection.md): Sample and limitations.",
        f"- [License]({URL}/blob/main/LICENSE): ClassicMate Installation and Use License (Copyright (c) 2026 ClassicMate).",
        "",
        "## Install and ecosystem",
        "",
        f"- Install all skills: `npx skills@{installer} add dmae97/adaptorch-skills`",
        f"- Install one skill: `npx skills@{installer} add dmae97/adaptorch-skills --skill adaptorch-verify`",
        "- Install as a Claude Code plugin (2.1.275 or later, in VS Code 2.1.353 or later): `/plugin install adaptorch-skills --marketplace dmae97/adaptorch-skills`",
        f"- Try the test gate without installing: `uvx --from git+https://github.com/dmae97/adaptorch-skills@v{version} adaptorch-gate --demo`",
        "- Bundled with adaptorch-verify: `scripts/test_gate.py --base origin/main -- <test command>` runs the tests on the change, again with the test files of the base, and the new tests on the old code (exit 0 pass, 1 fail, 2 hold or review, 3 could not start)",
        "- Offline Python 3.10+ stdlib tools: `tools/check_run.py`, `tools/junit_evidence.py`, `tools/evidence.py`, `tools/pr_guard.py`, `tools/plan.py`, `tools/synthesize.py` (exit 0 pass, 1 fail/blocked, 2 inconclusive/invalid)",
        "- Companion GitHub Action: [dmae97/adaptorch-action](https://github.com/dmae97/adaptorch-action)",
        "- Companion MCP server & CLI: [dmae97/Adaptorch-MCP](https://github.com/dmae97/Adaptorch-MCP)",
        "- Platform llms.txt: [adaptorch.com/llms.txt](https://adaptorch.com/llms.txt)",
    ]
    return {
        "catalog.json": json.dumps(info, ensure_ascii=False, indent=2) + "\n",
        "llms.txt": "\n".join(llms) + "\n",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Update checked-in files")
    args = parser.parse_args()
    for name, text in render().items():
        file = ROOT / name
        if args.write:
            file.write_bytes(text.encode("utf-8"))
        elif not file.is_file() or file.read_bytes() != text.encode("utf-8"):
            raise SystemExit(
                f"{name} has drifted. Run python checks/catalog.py --write"
            )
        print(f"{name} matches source metadata")


if __name__ == "__main__":
    main()
