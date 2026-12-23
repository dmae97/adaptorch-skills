"""Unit and CLI tests for the local claim-vs-evidence provenance analyzer."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

from tools.synthesize import MAX_BYTES, InvalidSynthesis, synthesize

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "synthesize.py"


def _cli(raw: bytes, *, expected: int = 2) -> dict[str, object]:
    proc = subprocess.run(
        [sys.executable, "-I", "-B", str(SCRIPT), "--input", "-"],
        input=raw,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if proc.returncode != expected or proc.stderr:
        raise AssertionError((proc.returncode, proc.stderr, proc.stdout))
    return json.loads(proc.stdout)


class SynthesizeTests(unittest.TestCase):
    def test_documented_example(self) -> None:
        doc = (ROOT / "docs" / "synthesize.md").read_text(encoding="utf-8")
        match = re.search(r"```json\n(.*?)\n```", doc, re.DOTALL)
        self.assertIsNotNone(match)
        assert match is not None
        result = _cli(match.group(1).encode("utf-8"), expected=0)
        by_id = {row["id"]: row for row in result["claims"]}
        self.assertEqual(by_id["db_pool"]["verdict"], "single_source_supported")
        self.assertEqual(by_id["db_pool"]["supporting"]["independent_count"], 1)
        self.assertTrue(by_id["db_pool"]["echo_chamber_detected"])
        self.assertEqual(by_id["dns_blip"]["verdict"], "model_only_unverified")
        self.assertEqual(by_id["dns_blip"]["supporting"]["raw_count"], 2)
        self.assertEqual(by_id["dns_blip"]["supporting"]["independent_count"], 1)
        self.assertTrue(result["competing_groups"][0]["needs_deciding_experiment"])
        self.assertEqual(
            result["claim_boundary"],
            {"is_truth_proof": False, "release_authorized": False, "agreement_is_proof": False},
        )

    def test_verdict_categories_and_discriminating_source(self) -> None:
        data = {
            "decision": "Select cache fix",
            "sources": [
                {"id": "log1", "kind": "primary_log"},
                {"id": "test1", "kind": "test_run"},
                {"id": "doc1", "kind": "doc"},
                {"id": "m1", "kind": "model_output", "origin": "Model-A"},
                {"id": "m2", "kind": "model_output", "origin": "model-a"},
                {"id": "m3", "kind": "model_output", "origin": "model-a"},
            ],
            "claims": [
                {
                    "id": "corrob",
                    "summary": "Two independent primary sources agree",
                    "evidence": [
                        {"source": "log1", "stance": "supports"},
                        {"source": "test1", "stance": "supports"},
                    ],
                },
                {
                    "id": "refuted",
                    "summary": "Primary test refutes claim",
                    "evidence": [{"source": "test1", "stance": "conflicts"}],
                },
                {
                    "id": "contested",
                    "summary": "Mixed support and conflict",
                    "evidence": [
                        {"source": "log1", "stance": "supports"},
                        {"source": "test1", "stance": "conflicts"},
                    ],
                },
                {
                    "id": "sec_only",
                    "summary": "Only secondary doc",
                    "evidence": [{"source": "doc1", "stance": "supports"}],
                },
                {
                    "id": "models_only",
                    "summary": "Three outputs from one model",
                    "evidence": [
                        {"source": "m1", "stance": "supports"},
                        {"source": "m2", "stance": "supports"},
                        {"source": "m3", "stance": "supports"},
                    ],
                },
                {
                    "id": "empty",
                    "summary": "No evidence",
                    "evidence": [],
                },
            ],
            "competing_groups": [["corrob", "refuted"]],
        }
        result = synthesize(data)
        by_id = {row["id"]: row for row in result["claims"]}
        self.assertEqual(by_id["corrob"]["verdict"], "corroborated")
        self.assertEqual(by_id["refuted"]["verdict"], "refuted_by_primary")
        self.assertEqual(by_id["contested"]["verdict"], "contested")
        self.assertEqual(by_id["sec_only"]["verdict"], "secondary_only")
        self.assertEqual(by_id["models_only"]["verdict"], "model_only_unverified")
        self.assertEqual(by_id["models_only"]["supporting"]["independent_count"], 1)
        self.assertEqual(by_id["empty"]["verdict"], "unsupported")
        group = result["competing_groups"][0]
        self.assertFalse(group["needs_deciding_experiment"])
        self.assertEqual(group["discriminating_primary_sources"], ["test1"])
        self.assertEqual(group["uniquely_grounded_claim"], "corrob")

    def test_provenance_cycle_and_invalid_inputs(self) -> None:
        cycle_doc = {
            "decision": "cycle",
            "sources": [
                {"id": "a", "kind": "doc", "derived_from": ["b"]},
                {"id": "b", "kind": "doc", "derived_from": ["a"]},
            ],
            "claims": [{"id": "c1", "summary": "x", "evidence": []}],
        }
        res = _cli(json.dumps(cycle_doc).encode("utf-8"))
        self.assertEqual(res["error"], "provenance_cycle")

        for bad in (
            b'{"decision":"d","decision":"d","sources":[],"claims":[]}',
            b'{"decision":"d","sources":[{"id":"a","kind":"doc"}],"claims":[{"id":"c","summary":"s","evidence":[]}],"extra":1.0}',
            b'{"decision":"d","sources":[{"id":"a","kind":"doc"}],"claims":[{"id":"c","summary":"s","evidence":[]}],"extra":NaN}',
            b"x" * (MAX_BYTES + 1),
        ):
            self.assertIn("error", _cli(bad))

        with self.assertRaises(InvalidSynthesis):
            synthesize(
                {
                    "decision": "d",
                    "sources": [{"id": "a", "kind": "unknown"}],
                    "claims": [{"id": "c", "summary": "s", "evidence": []}],
                }
            )

    def test_s3_s4_s5_model_exclusion_three_way_groups_and_conflicting_stance(self) -> None:
        # S3: 1 primary_log + 1 model_output must not become corroborated.
        s3 = synthesize(
            {
                "decision": "d",
                "sources": [
                    {"id": "p1", "kind": "primary_log"},
                    {"id": "m1", "kind": "model_output", "origin": "alpha"},
                ],
                "claims": [
                    {
                        "id": "c1",
                        "summary": "s",
                        "evidence": [
                            {"source": "p1", "stance": "supports"},
                            {"source": "m1", "stance": "supports"},
                        ],
                    }
                ],
            }
        )
        self.assertEqual(s3["claims"][0]["verdict"], "single_source_supported")

        # S4: 3-way competing group stays unresolved while two claims lack refutation.
        s4 = synthesize(
            {
                "decision": "d",
                "sources": [
                    {"id": "p1", "kind": "primary_log"},
                    {"id": "p2", "kind": "test_run"},
                ],
                "claims": [
                    {"id": "c1", "summary": "s1", "evidence": [{"source": "p1", "stance": "supports"}]},
                    {"id": "c2", "summary": "s2", "evidence": [{"source": "p1", "stance": "conflicts"}]},
                    {"id": "c3", "summary": "s3", "evidence": [{"source": "p2", "stance": "supports"}]},
                ],
                "competing_groups": [["c1", "c2", "c3"]],
            }
        )
        grp = s4["competing_groups"][0]
        self.assertTrue(grp["needs_deciding_experiment"])
        self.assertIsNone(grp["uniquely_grounded_claim"])
        self.assertEqual(grp["unresolved_claims"], ["c1", "c3"])

        # S5: same source cannot both support and conflict with one claim.
        with self.assertRaisesRegex(InvalidSynthesis, "conflicting_source_stance"):
            synthesize(
                {
                    "decision": "d",
                    "sources": [{"id": "p1", "kind": "primary_log"}],
                    "claims": [
                        {
                            "id": "c1",
                            "summary": "s1",
                            "evidence": [
                                {"source": "p1", "stance": "supports"},
                                {"source": "p1", "stance": "conflicts"},
                            ],
                        }
                    ],
                }
            )

    def test_s10_provenance_laundering_conflict_echo_unsupported_group_and_spof(self) -> None:
        launder = synthesize(
            {
                "decision": "d",
                "sources": [
                    {"id": "m1", "kind": "model_output", "origin": "alpha"},
                    {"id": "c1", "kind": "code", "derived_from": ["m1"]},
                ],
                "claims": [{"id": "h1", "summary": "s", "evidence": [{"source": "c1", "stance": "supports"}]}],
            }
        )
        self.assertEqual(launder["claims"][0]["verdict"], "model_only_unverified")

        con_echo = synthesize(
            {
                "decision": "d",
                "sources": [
                    {"id": "m1", "kind": "model_output", "origin": "alpha"},
                    {"id": "m2", "kind": "model_output", "origin": "alpha"},
                ],
                "claims": [
                    {
                        "id": "h1",
                        "summary": "s",
                        "evidence": [
                            {"source": "m1", "stance": "conflicts"},
                            {"source": "m2", "stance": "conflicts"},
                        ],
                    }
                ],
            }
        )
        self.assertTrue(con_echo["claims"][0]["echo_chamber_detected"])

        unsup_grp = synthesize(
            {
                "decision": "d",
                "sources": [{"id": "p1", "kind": "primary_log"}],
                "claims": [
                    {"id": "h1", "summary": "s1", "evidence": [{"source": "p1", "stance": "supports"}]},
                    {"id": "h2", "summary": "s2", "evidence": []},
                ],
                "competing_groups": [["h1", "h2"]],
            }
        )
        self.assertTrue(unsup_grp["competing_groups"][0]["needs_deciding_experiment"])
        self.assertIsNone(unsup_grp["competing_groups"][0]["uniquely_grounded_claim"])

        spof = synthesize(
            {
                "decision": "d",
                "sources": [
                    {"id": "p1", "kind": "primary_log"},
                    {"id": "p2", "kind": "test_run"},
                ],
                "claims": [
                    {
                        "id": "h1",
                        "summary": "s1",
                        "evidence": [
                            {"source": "p1", "stance": "supports"},
                            {"source": "p2", "stance": "supports"},
                        ],
                    }
                ],
            }
        )
        self.assertEqual(spof["claims"][0]["single_point_of_failure_roots"], ["source:p1", "source:p2"])
