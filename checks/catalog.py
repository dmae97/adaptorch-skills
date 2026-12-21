"""Produce deterministic public pointers from the installable metadata."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = "https://github.com/dmae97/adaptorch-skills"


def render(root=ROOT):
    plugin = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    codex = json.loads((root / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
    if (plugin["name"], plugin["version"]) != (codex["name"], codex["version"]):
        raise ValueError("Plugin versions differ")
    groups = json.loads((root / "skills.sh.json").read_text(encoding="utf-8"))[
        "groupings"
    ]
    rows = []
    for group in groups:
        for name in group["skills"]:
            if name not in {d.name for d in (root / "skills").iterdir() if d.is_dir()}:
                raise ValueError("Unknown skill")
            file = root / "skills" / name / "SKILL.md"
            doc = file.read_bytes()
            header = doc.decode("utf-8").split("---\n", 2)[1]
            fields = dict(line.split(": ", 1) for line in header.strip().splitlines())
            if fields["name"] != name:
                raise ValueError("Skill directory and ID differ")
            rows.append(
                {
                    "name": name,
                    "description": fields["description"],
                    "group": group["title"],
                    "documentation": f"{URL}/blob/main/skills/{name}/SKILL.md",
                    "install": f"npx skills add dmae97/adaptorch-skills --skill {name}",
                    "skill_md_sha256": hashlib.sha256(doc).hexdigest(),
                }
            )
    info = {
        "project": "AdaptOrch Skills",
        "version": plugin["version"],
        "repository": URL,
        "license": f"{URL}/blob/main/LICENSE",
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
        f"- [Local unittest adapter]({URL}/blob/main/docs/check-run.md): Requires a trusted Git checkout.",
        f"- [Evidence contract]({URL}/blob/main/docs/evidence.md): Classify supplied observations.",
        f"- [Planning contract]({URL}/blob/main/docs/plan.md): Shared paths, dependencies and limits.",
        f"- [Selection evaluation]({URL}/blob/main/docs/selection.md): Sample and limitations.",
        f"- [License]({URL}/blob/main/LICENSE): Installation and use permitted. Redistribution restricted.",
    ]
    return {
        "catalog.json": json.dumps(info, ensure_ascii=False, indent=2) + "\n",
        "llms.txt": "\n".join(llms) + "\n",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Update checked-in files")
    args = parser.parse_args()
    for name, text in render().items():
        file = ROOT / name
        if args.write:
            file.write_bytes(text.encode())
        elif not file.is_file() or file.read_bytes() != text.encode():
            raise SystemExit(
                f"{name} has drifted. Run python checks/catalog.py --write"
            )
        print(f"{name} matches source metadata")


if __name__ == "__main__":
    main()
