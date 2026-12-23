"""Tests for shared frontmatter parser and Markdown link validation."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from checks.frontmatter import parse_openai_yaml, parse_skill_frontmatter
from checks.verify import check_markdown_links


class ChecksHelpersTests(unittest.TestCase):
    def test_frontmatter_crlf_and_reordered_keys(self) -> None:
        doc = "---\r\ndescription: Verify a fix\r\nname: demo-skill\r\n---\r\n\r\n# Body\r\n"
        fields, body = parse_skill_frontmatter(doc)
        self.assertEqual(fields, {"name": "demo-skill", "description": "Verify a fix"})
        self.assertTrue(body.strip().startswith("# Body"))

    def test_frontmatter_bom_comments_and_trailing_delimiter_spaces(self) -> None:
        doc = "\ufeff---  \n# metadata comment\nname: demo-skill\ndescription: Verify a fix\n---\t \n\n# Body\n"
        fields, body = parse_skill_frontmatter(doc)
        self.assertEqual(fields, {"name": "demo-skill", "description": "Verify a fix"})
        self.assertTrue(body.strip().startswith("# Body"))
        yaml_raw = "\ufeffinterface:\n  display_name: \"Demo\"\n"
        self.assertEqual(parse_openai_yaml(yaml_raw)["display_name"], "Demo")

    def test_frontmatter_rejects_invalid_headers(self) -> None:
        for bad in (
            "no delimiter",
            "---\nname: a\n",
            "---\nname: a\nname: b\n---\nbody",
            "---\nname: \n---\nbody",
            "---\nmalformed\n---\nbody",
        ):
            with self.assertRaises(ValueError):
                parse_skill_frontmatter(bad)

    def test_openai_yaml_parser(self) -> None:
        raw = (
            "interface:\r\n"
            '  display_name: "Demo"\r\n'
            '  short_description: "A valid short description text"\r\n'
            '  default_prompt: "Use $demo to inspect."\r\n'
        )
        parsed = parse_openai_yaml(raw)
        self.assertEqual(parsed["display_name"], "Demo")
        self.assertTrue(parsed["default_prompt"].startswith("Use $demo "))

    def test_markdown_link_check_strips_fragments_and_ignores_fences(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "target.md").write_text("# Target\n", encoding="utf-8")
            doc = root / "index.md"
            doc.write_text(
                "[ok](target.md#section)\n```md\n[ignored](missing.md)\n```\n",
                encoding="utf-8",
            )
            check_markdown_links(doc, root)

            broken = root / "broken.md"
            broken.write_text("[bad](nope.md#frag)\n", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                check_markdown_links(broken, root)
