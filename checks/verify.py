"""Validate published metadata and exercise the two README commands offline."""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def main():
    names = set()
    for file in sorted((ROOT / "skills").glob("*/SKILL.md")):
        doc = file.read_text(encoding="utf-8")
        start, header, body = doc.split("---\n", 2)
        fields = dict(line.split(": ", 1) for line in header.strip().splitlines())
        name = fields["name"]
        require(not start and name == file.parent.name, file)
        require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name), name)
        require(0 < len(fields["description"]) <= 1024, name)
        require(0 < len(body.strip().splitlines()) <= 500, name)
        names.add(name)
    index = json.loads((ROOT / "skills.sh.json").read_text(encoding="utf-8"))
    grouped = [name for group in index["groupings"] for name in group["skills"]]
    require(len(grouped) == len(names) == 5 and set(grouped) == names, "skill index")
    for path in ["plugin.json", ".codex-plugin/plugin.json"]:
        meta = json.loads((ROOT / path).read_text(encoding="utf-8"))
        require(meta["name"] == "adaptorch-skills" and meta["version"] == "1.0.0", path)
    for path in ["README.md", "README.ko.md"]:
        readme = (ROOT / path).read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)]+)\)", readme):
            if not target.startswith(("https://", "#")):
                require((ROOT / target).is_file(), target)
        for skill in names:
            require("skills/" + skill + "/SKILL.md" in readme, skill)
    for module, test, expected in [
        ("unittest", "examples.test_shipping.MissingRates", "skip"),
        ("unittest", "examples.test_shipping.WithRates", "pass"),
        ("examples.one_cent", "MissingRates", "skip"),
        ("examples.one_cent", "WithRates", "failure"),
    ]:
        result = subprocess.run(
            [sys.executable, "-m", module, "-v", test],
            cwd=ROOT, capture_output=True, text=True, timeout=15, check=False,
        )
        output = result.stderr + result.stdout
        print(module, test, expected, result.returncode, output, sep="\n")
        require("Ran 1 test" in output, test)
        require(result.returncode == (1 if expected == "failure" else 0), test)
        if expected == "skip":
            require("rate table missing" in output and "OK (skipped=1)" in output, test)
        elif expected == "pass":
            require("... ok" in output and output.strip().endswith("OK"), test)
        else:
            require("AssertionError: 501 != 500" in output, test)
            require("FAILED (failures=1)" in output, test)
    print("Validated five skills, both READMEs and four shipping outcomes.")


if __name__ == "__main__":
    main()
