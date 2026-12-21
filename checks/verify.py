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
    for test, skipped in [("MissingRates", True), ("WithRates", False)]:
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "-v", "examples.test_shipping." + test],
            cwd=ROOT, capture_output=True, text=True, timeout=15, check=False,
        )
        output = result.stderr + result.stdout
        print(test, result.returncode, output, sep="\n")
        require(result.returncode == 0 and "Ran 1 test" in output, test)
        require(("OK (skipped=1)" in output) == skipped, test)
        require(("rate table missing" in output) == skipped, test)
        require(skipped or ("... ok" in output and output.strip().endswith("OK")), test)
    print("Validated five skills, both READMEs and both shipping outcomes.")


if __name__ == "__main__":
    main()
