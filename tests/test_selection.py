import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SelectionTests(unittest.TestCase):
    def test_recorded_observations(self):
        import tempfile

        doc = (ROOT / "docs/selection.md").read_text(encoding="utf-8")
        samples = re.findall(r"```json\n(.*?)\n```", doc)
        self.assertEqual(len(samples), 3)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "answers.json"
            for text, misses in zip(samples, [[5, 11, 17], [], []], strict=True):
                path.write_text(text, encoding="utf-8")
                output = subprocess.check_output(
                    [sys.executable, "checks/selection.py", "--score", path], cwd=ROOT
                )
                result = json.loads(output)
                self.assertEqual(result["missed"], misses)
                self.assertEqual(result["false_triggers"], 0)
                self.assertEqual(result["expected"]["none"], 8)

    def test_exports_no_answers(self):
        for opts in [[], ["--names-only"]]:
            output = subprocess.check_output(
                [sys.executable, "-X", "utf8", "checks/selection.py", *opts], cwd=ROOT
            ).decode()
            self.assertNotIn("expected", output)
            self.assertEqual(output.count("description:"), 0 if opts else 5)
            self.assertEqual(
                len(output.split("USER REQUESTS")[1].strip().splitlines()), 30
            )
