---
name: adaptorch-dag-plan
description: Plan parallel tasks, file conflicts, dependency cycles and integration order before assigning agents. Use for migrations and refactors with shared outputs, 작업 분배, 병렬 계획. Skip standalone coding or DAG theory.
license: ClassicMate Installation and Use License. Copyright (c) 2026 ClassicMate. LICENSE.txt has complete terms
---

# Plan the work before splitting it

List each task's ID, input, output, dependencies, write set, owner and acceptance check.
Include a final integration task whenever outputs must be combined. Give one owner to
each shared file. Add an ordering edge if two tasks would change the same contract or
file, even if their business goals appear independent.

Use concrete prerequisites. Reject unknown IDs, repeated IDs, self-dependencies and
cycles. If no unblocked task remains, name the conflict and revise the plan.
Group ready tasks into waves of at most four workers, respecting any lower user limit.
A dependent starts only after its prerequisites have produced accepted outputs.

| Shape | Use |
| --- | --- |
| Parallel | Independent tasks with disjoint outputs |
| Sequential | A single dependency chain |
| Hierarchical | Independent outputs feeding one integration task |
| Hybrid | Multiple stages with a mix of dependent and independent work |

Example input for a small integration task:

```json
{"tasks":[{"id":"parser","depends_on":[]},{"id":"fixtures","depends_on":[]},{"id":"integration","depends_on":["parser","fixtures"]}]}
```

Here parser and fixtures may run in parallel if their outputs are disjoint. The
integration owner waits for both checks. The graph must already include write
conflicts. A schedule cannot infer them from task IDs. Return the waves, each
owner's acceptance check and any unresolved dependency. Planning does not authorize
dispatch, paid calls, merges or deployment.

## Optional schedule check

If a reviewed checkout of [AdaptOrch Skills](https://github.com/dmae97/adaptorch-skills)
is already available and local execution is authorized, use
`python /path/to/adaptorch-skills/tools/plan.py --input tasks.json`.
The helper is separate from the skills install. Provide `reads`, `writes` and
positive `duration` values in one consistent unit per task. Include generated paths.
Treat `ownership: unverified` as a request to review file overlap before assigning work.
The scheduler prioritizes remaining dependency length and separates conflicting
accesses. It also reports CPM slack and `critical_path`, `redundant_dependencies`,
conflict-clique `lower_bounds` (`dependency`, `work`, `conflict`, `combined`),
`contested_paths`, `topology` (`parallel`, `sequential`, `hierarchical`, `hybrid`),
`dag_metrics`, and an event-driven non-barrier `timeline` with `barrier_overhead`
and `worker_utilization`. A scheduling delay does not create a semantic dependency.

