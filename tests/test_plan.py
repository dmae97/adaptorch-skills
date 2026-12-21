"""Behavioral and boundary tests for the offline DAG planner."""

import itertools
import json
import subprocess
import sys
import tempfile
import unittest
from graphlib import CycleError
from pathlib import Path

from tools.plan import MAX_BYTES, MAX_TASKS, InvalidPlan, plan

ROOT = Path(__file__).resolve().parents[1]


def task(name, *deps, **fields):
    return {"id": name, "depends_on": list(deps), **fields}


def cli(raw, *, file=False, expected=2):
    with tempfile.TemporaryDirectory() as folder:
        source = "-"
        if file:
            source = str(Path(folder) / "tasks.json")
            Path(source).write_bytes(raw)
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "plan.py"), "--input", source],
            cwd=folder,
            input=b"" if file else raw,
            capture_output=True,
            timeout=15,
            check=False,
        )
    if proc.returncode != expected or proc.stderr:
        raise AssertionError((proc.returncode, proc.stderr, proc.stdout))
    return json.loads(proc.stdout)


class ScheduleTests(unittest.TestCase):
    def test_original_unannotated_example_is_tentative(self):
        rows = [
            task("parser"),
            task("fixtures"),
            task("integration", "parser", "fixtures"),
        ]
        result = plan({"tasks": rows})
        self.assertEqual(result["waves"], [["fixtures", "parser"], ["integration"]])
        self.assertEqual(result["ownership"], "unverified")
        self.assertEqual(
            result["missing_declarations"], ["fixtures", "integration", "parser"]
        )
        self.assertEqual(result["critical_path_lower_bound"], 2)
        self.assertFalse(result["dispatched"])

    def test_every_forward_dag_on_four_nodes(self):
        # Each unlabeled DAG has a topological renaming in this family.
        ids = "badc"
        edges = list(itertools.combinations(ids, 2))
        durations = dict(zip(ids, (2, 1, 4, 3)))
        for mask in range(1 << len(edges)):
            links = {edge for idx, edge in enumerate(edges) if mask & (1 << idx)}
            rows = [
                task(
                    n, *(src for src in ids if (src, n) in links), duration=durations[n]
                )
                for n in ids
            ]
            # Enumerate paths independently from the planner's longest-path recurrence.
            longest = max(
                sum(durations[v] for v in path)
                for size in range(1, len(ids) + 1)
                for path in itertools.combinations(ids, size)
                if all(edge in links for edge in itertools.pairwise(path))
            )
            for workers in range(1, 5):
                with self.subTest(mask=mask, workers=workers):
                    result = plan({"tasks": rows, "max_workers": workers})
                    self.assertEqual(
                        result, plan({"tasks": rows[::-1], "max_workers": workers})
                    )
                    waves = result["waves"]
                    self.assertTrue(all(1 <= len(w) <= workers for w in waves))
                    self.assertCountEqual(itertools.chain.from_iterable(waves), ids)
                    at = {n: i for i, wave in enumerate(waves) for n in wave}
                    self.assertTrue(all(at[src] < at[dst] for src, dst in links))
                    self.assertEqual(longest, result["critical_path_lower_bound"])
                    cost = sum(max(durations[n] for n in wave) for wave in waves)
                    self.assertEqual(cost, result["planned_duration"])
                    self.assertGreaterEqual(cost, longest)

    def test_priority_and_reconsidering_newly_ready_tasks(self):
        rows = [
            task("a"),
            task("b"),
            task("c"),
            task("z", duration=3),
            task("x", "z", duration=5),
        ]
        result = plan({"tasks": rows, "max_workers": 2})
        self.assertEqual(result["waves"], [["z", "a"], ["x", "b"], ["c"]])
        self.assertEqual(result["critical_path_lower_bound"], 8)
        self.assertEqual(result["planned_duration"], 9)

    def test_aliases_and_write_conflicts(self):
        for left, right in [
            ({"writes": ["src"]}, {"reads": ["SRC/file.py"]}),
            ({"reads": ["src"]}, {"writes": ["src/file.py"]}),
            ({"writes": ["src/a"]}, {"writes": ["src\\a"]}),
            ({"writes": ["café"]}, {"reads": ["cafe\u0301"]}),
            ({"writes": ["src/코드.py"]}, {"writes": ["src"]}),
        ]:
            with self.subTest(left=left, right=right):
                result = plan(
                    {"tasks": [task("b", **right), task("a", **left), task("c")]}
                )
                self.assertEqual(result["waves"], [["a", "c"], ["b"]])
                self.assertEqual(
                    result["conflict_delays"],
                    [{"wave": 1, "task": "b", "blocked_by": "a"}],
                )
                self.assertEqual(result["ownership"], "unverified")

    def test_siblings_and_read_sharing(self):
        rows = [
            task("a", reads=["shared"], writes=["src/a"]),
            task("b", reads=["shared/table"], writes=["src/b"]),
            task("c", reads=[], writes=["src/ab"]),
            task("d", reads=[], writes=["src2"]),
        ]
        result = plan({"tasks": rows})
        self.assertEqual(result["waves"], [["a", "b", "c", "d"]])
        self.assertEqual(result["ownership"], "declared")

    def test_reject_cycles_and_show_actual_witness(self):
        rows = [task("a", "c"), task("b", "a"), task("c", "b"), task("unrelated")]
        result = cli(json.dumps({"tasks": rows}).encode())
        self.assertEqual(result["error"], "dependency_cycle")
        cycle = result["cycle"]
        self.assertEqual(cycle[0], cycle[-1])
        self.assertEqual(
            set(itertools.pairwise(cycle)), {("a", "b"), ("b", "c"), ("c", "a")}
        )
        with self.assertRaises(CycleError):
            plan({"tasks": [task("self", "self")]})

    def test_invalid_structure(self):
        for value in (None, False, 0, 5, 1.5, "2"):
            with self.assertRaises(InvalidPlan):
                plan({"tasks": [task("t")], "max_workers": value})
        for rows in [
            [],
            "t",
            [task("a", "missing")],
            [task("a"), task("a")],
            [{"id": "missing_deps"}],
            [task("a", "b", "b"), task("b")],
            [task("a", {})],
            [task("1", unknown=True)],
            [task("a", duration=True)],
            [task("a", duration=0)],
            [task("a", duration=1_000_001)],
            [task("a", reads=None)],
            [task("a", writes=["x", "X"])],
            [task("a", reads=[""] * 65)],
            [task("no spaces")],
            [task("x" * 65)],
            [task(None)],
            [task(str(i)) for i in range(MAX_TASKS + 1)],
        ]:
            with self.assertRaises(InvalidPlan):
                plan({"tasks": rows})
        for path in (
            1,
            "",
            ".",
            "..",
            "../a",
            "/src",
            "a//b",
            "a/",
            "x.",
            "a ",
            "C:\\x",
            "a*",
            "bad\n",
            "x" * 256,
        ):
            with self.assertRaises(InvalidPlan):
                plan({"tasks": [task("a", writes=[path])]})

    def test_size_boundaries(self):
        rows = [task("n0", duration=1_000_000)]
        rows.extend(task(f"n{i}", f"n{i - 1}") for i in range(1, MAX_TASKS))
        self.assertEqual(
            plan({"tasks": rows})["planned_duration"], 1_000_000 + MAX_TASKS - 1
        )
        raw = json.dumps({"tasks": [task("a")]}).encode().ljust(MAX_BYTES)
        self.assertEqual(cli(raw, expected=0)["waves"], [["a"]])
        self.assertEqual(cli(raw + b" ")["error"], "input_too_large")

    def test_input_errors_are_json(self):
        for raw in (
            b"{",
            b"\xff",
            b"[" * 2000,
            b'{"tasks":[{"id":"x","id":"y","depends_on":[]}]}',
        ):
            self.assertEqual(set(cli(raw)), {"error"})

    def test_documented_example_runs_from_file(self):
        md = (ROOT / "docs" / "plan.md").read_text(encoding="utf-8")
        raw = md.split("```json\n")[1].split("```")[0].encode()
        result = cli(raw, file=True, expected=0)
        self.assertEqual(
            result["waves"], [["parser", "fixtures"], ["audit", "integration"]]
        )
        self.assertEqual(result["critical_path_lower_bound"], 5)
        self.assertEqual(result["planned_duration"], 5)
        self.assertEqual(result["ownership"], "declared")
        self.assertEqual(
            result["conflict_delays"],
            [{"wave": 1, "task": "audit", "blocked_by": "parser"}],
        )


if __name__ == "__main__":
    unittest.main()
