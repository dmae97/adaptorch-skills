# Plan work against declared files

Use this local helper when several changes may touch the same files. It reads a JSON
plan and prints a proposed schedule. It has no network calls or task execution.
Run it from a checkout of this repository with Python 3.10 or later. The Markdown
skills work independently and their installer does not install this helper.

## Try a conflict

Save the following as `tasks.json`. Durations here are estimated minutes.

```json
{
  "max_workers": 3,
  "tasks": [
    {"id":"parser", "depends_on":[], "duration":3, "reads":["spec.md"], "writes":["src/parser.py"]},
    {"id":"fixtures", "depends_on":[], "duration":1, "reads":["spec.md"], "writes":["tests/data"]},
    {"id":"audit", "depends_on":[], "duration":2, "reads":["src"], "writes":["reports/audit"]},
    {"id":"integration", "depends_on":["parser","fixtures"], "duration":2, "reads":["src","tests"], "writes":[]}
  ]
}
```

```sh
python tools/plan.py --input tasks.json
```

| Wave | Tasks | Estimated minutes | Reason |
| --- | --- | ---: | --- |
| 1 | parser, fixtures | 3 | The two tasks can share a read of spec.md. Audit must wait while the parser writes under src. |
| 2 | audit, integration | 2 | Both read src. Only audit writes a report. |

The schedule takes five estimated minutes under these assumptions. The dependency
chain from parser to integration also requires five, so this example attains the
dependency bound. If audit must examine the new parser, add parser to its
`depends_on` list. File conflicts alone do not determine which task runs first.

## Input and output

- `--input -` reads standard input. Use a UTF-8 JSON object up to 256 KiB.
  Unknown fields and duplicate keys are errors.
- `max_workers` is an integer from 1 to 4, default 4. Provide 1–256 tasks, each
  with a unique `id` matching `[A-Za-z0-9][A-Za-z0-9_.-]{0,63}` and a
  `depends_on` array of distinct task IDs. Use `[]` for a root.
- `duration` is a positive integer up to 1,000,000, default 1. Choose one
  time unit for the entire plan. Each task occupies one worker.
- Optional `reads` and `writes` each hold up to 64 distinct repository-relative
  paths of 1–255 characters. Use a directory name without a trailing slash
  to cover its whole subtree. No globs, absolute paths, empty components,
  dot segments, trailing periods, control characters or surrounding whitespace.
  The comparison normalizes Unicode to NFC before and after case folding and
  converts backslashes to slashes. A parent path overlaps descendants. Siblings
  may run together.
- Non-integer JSON numbers (`NaN`, `Infinity`, floats) are rejected at parse time.
- Use `[]` to explicitly declare no accesses of that kind. Omitting either field
  sets `ownership` to `unverified` and lists affected IDs in `missing_declarations`.
  The planner checks the paths supplied and treats missing sets as empty for the
  tentative schedule. Resolve gaps before assigning work. Even `declared` reflects
  only the input. The helper cannot inspect symlinks, generated files, external
  resources or implicit ordering constraints.
- A valid input returns exit 0 with `waves`, `max_workers`, `ownership`,
  `missing_declarations`, `conflict_delays`, `critical_path_lower_bound`,
  `planned_duration`, `dispatched` set to false, plus:
  - `topology`: `parallel`, `sequential`, `hierarchical`, or `hybrid`
  - `critical_tasks`, `critical_path`, and per-task CPM `task_metrics` (`earliest_start`, `earliest_finish`, `latest_start`, `latest_finish`, `slack`, `critical`)
  - `redundant_dependencies`: edges already implied transitively by other prerequisites
  - `contested_paths` (up to 32) and `lower_bounds` (`dependency`, `work`, `conflict`, `combined`)
  - `dag_metrics`: `node_count`, `edge_count`, `redundant_edge_count`, `structural_depth`, `asap_width`, `planned_wave_width`, `total_work`, `parallelism_ratio`, `incomparable_conflict_pairs`
  - `timeline`, `timeline_makespan`, `barrier_overhead`, `worker_utilization`, `schedule_optimal`, and `optimality_gap` from a 6-heuristic conflict-aware event-driven list schedule portfolio plus bounded exact branch-and-bound refinement (`n <= 18`)
- Each delay names the first blocker seen for a candidate and its one-based wave.
  Capacity limits can stop consideration early, so the list does not enumerate every conflict.
- Invalid plan data or CLI usage returns exit 2 and a JSON `error` without a partial
  schedule. A dependency cycle includes a `cycle` witness from prerequisite to
  dependent, repeating the first ID at the end. No source paths are included in errors.

## Scheduling rule

For each task, add its duration to the maximum downstream rank among its immediate
dependents, using zero at a leaf. Compute this in reverse topological order.
The highest rank is a lower bound on completion time because those prerequisites
must run in sequence, even with unlimited workers.

At each wave, consider tasks whose prerequisites finished in earlier waves.
Prefer higher ranks, breaking ties by ascending ID. Skip conflicts whenever
one task writes a path that overlaps another task's reads or writes. Stop filling
the wave at the worker limit. The wave takes the maximum duration of its members.
Sum those maxima to get the barrier schedule estimate.

The planner also computes an event-driven non-barrier `timeline` across 6 deterministic priorities (`(-rank, -conflict_degree, id)`, `(-rank, id)`, CPM earliest-`latest_start`/EDF, LPT, contention-weighted criticality, and wave order) plus the barrier wave schedule fallback, choosing the minimum makespan so `timeline_makespan <= planned_duration` (`barrier_overhead >= 0`). When `n <= 18` and that portfolio has a positive gap above `lower_bounds.combined`, a bounded deterministic branch-and-bound refiner (20,000-state cap, symmetry-broken worker slots, dominance memoization) searches for a tighter schedule and sets `schedule_optimal: true` only when `timeline_makespan == combined` or the search completed without hitting any cap.

For every normalized path touched by a write, all writers on that path or its
ancestors form a mutual-exclusion clique, and every pure reader on that chain
conflicts with every writer in that clique. `lower_bounds.conflict` takes the
maximum of per-chain bounds and a weighted-coloring branch-and-bound maximum-weight clique
bound over the pairwise conflict graph (capturing cross-path conflict triangles).
`lower_bounds.combined` is `max(dependency, work, conflict)`.

These greedy schedules do not guarantee an optimal makespan or actual runtime.
Confirm each prerequisite's output and acceptance check before starting a dependent.

Run the checks with `python -m unittest discover -s tests -p test_plan.py`.
