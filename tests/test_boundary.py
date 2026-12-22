"""Verify checks/boundary.py passes on this repo and blocks synthetic violations."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from checks.boundary import ROOT, inspect_tree


class BoundaryTests(unittest.TestCase):
    def test_repository_passes_boundary(self) -> None:
        self.assertEqual(inspect_tree(ROOT), [])

    def test_catches_synthetic_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            forbidden_symbol = "pareto" + "_" + "raw_weight"
            synthetic_secret = "ghp" + "_" + ("Z" * 24)
            bad_header = "X-Provider" + "-Key"
            (base / "leak.md").write_text(
                f"{forbidden_symbol}\n{synthetic_secret}\n'{bad_header}'\n",
                encoding="utf-8",
            )
            (base / "ext.py").write_text("import requests\n", encoding="utf-8")
            (base / "bin.whl").write_bytes(b"zip")
            target = base / "real.txt"
            target.write_text("ok", encoding="utf-8")
            os.symlink(target, base / "link.txt")

            errors = inspect_tree(base)
            joined = "\n".join(errors)
            self.assertIn("engine internal symbol", joined)
            self.assertIn("github token", joined)
            self.assertIn("zero-byok header emission", joined)
            self.assertIn("non-stdlib import (requests)", joined)
            self.assertIn("forbidden binary or compiled artifact", joined)
            self.assertIn("symlink file", joined)
