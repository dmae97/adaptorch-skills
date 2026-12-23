"""Build deterministic dependency waves and schedules over declared inputs. Never execute tasks."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import Any, NoReturn

MAX_BYTES = 256 * 1024
MAX_TASKS = 256
MAX_CONTESTED_PATHS = 32
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_FORBIDDEN_PATH_CHARS = re.compile(r'[:*?"<>|\[\]]')


class InvalidPlan(ValueError):
    """Input error with a fixed reason safe to print."""


class _JsonArgParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise InvalidPlan("usage")


def unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(items)
    if len(result) != len(items):
        raise InvalidPlan("duplicate_key")
    return result


def reject_number(_value: str) -> Any:
    raise InvalidPlan("invalid_number")


def integer(value: Any, limit: int, reason: str) -> int:
    if type(value) is not int or not 1 <= value <= limit:
        raise InvalidPlan(reason)
    return value


def _ancestors_of(path: str) -> set[str]:
    return {path[:idx] for idx, char in enumerate(path) if char == "/"}


def paths(values: Any) -> frozenset[str]:
    if not isinstance(values, list) or len(values) > 64:
        raise InvalidPlan("invalid_paths")
    normalized: set[str] = set()
    for value in values:
        if not isinstance(value, str) or not 1 <= len(value) <= 255:
            raise InvalidPlan("invalid_path")
        # Canonical caseless matching: NFC before and after casefold.
        key = unicodedata.normalize(
            "NFC", unicodedata.normalize("NFC", value).casefold()
        ).replace("\\", "/")
        if (
            _FORBIDDEN_PATH_CHARS.search(key)
            or any(unicodedata.category(c).startswith("C") for c in key)
            or any(
                not part or part.strip() != part or part.endswith(".")
                for part in key.split("/")
            )
        ):
            raise InvalidPlan("invalid_path")
        if key in normalized:
            raise InvalidPlan("duplicate_path")
        normalized.add(key)
    return frozenset(normalized)


@dataclass(frozen=True, slots=True)
class Footprint:
    exact: frozenset[str]
    ancestors: frozenset[str]

    @classmethod
    def build(cls, exact: frozenset[str]) -> Footprint:
        ancestors = frozenset(
            anc for path in exact for anc in _ancestors_of(path)
        )
        return cls(exact, ancestors)

    def overlaps(self, other: Footprint) -> bool:
        # Do not intersect ancestor sets: siblings may safely share a parent.
        return not (
            self.exact.isdisjoint(other.exact)
            and self.exact.isdisjoint(other.ancestors)
            and self.ancestors.isdisjoint(other.exact)
        )


@dataclass(frozen=True, slots=True)
class Task:
    deps: frozenset[str]
    duration: int
    writes: Footprint
    accesses: Footprint
    declared: bool

    def conflicts(self, other: Task) -> bool:
        return self.writes.overlaps(other.accesses) or other.writes.overlaps(
            self.accesses
        )


def parse(data: Any) -> tuple[dict[str, Task], int]:
    if not isinstance(data, dict) or data.keys() - {"tasks", "max_workers"}:
        raise InvalidPlan("invalid_request")
    workers = integer(data.get("max_workers", 4), 4, "invalid_max_workers")
    rows = data.get("tasks")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_TASKS:
        raise InvalidPlan("invalid_task_count")
    tasks: dict[str, Task] = {}
    for row in rows:
        if not isinstance(row, dict) or row.keys() - {
            "id",
            "depends_on",
            "duration",
            "reads",
            "writes",
        }:
            raise InvalidPlan("invalid_task")
        name, deps = row.get("id"), row.get("depends_on")
        if not isinstance(name, str) or not LABEL.fullmatch(name) or name in tasks:
            raise InvalidPlan("invalid_or_duplicate_id")
        if (
            not isinstance(deps, list)
            or len(deps) > MAX_TASKS
            or any(not isinstance(dep, str) or not LABEL.fullmatch(dep) for dep in deps)
            or len(set(deps)) != len(deps)
        ):
            raise InvalidPlan("invalid_dependencies")
        reads, writes = paths(row.get("reads", [])), paths(row.get("writes", []))
        tasks[name] = Task(
            frozenset(deps),
            integer(row.get("duration", 1), 1_000_000, "invalid_duration"),
            Footprint.build(writes),
            Footprint.build(reads | writes),
            {"reads", "writes"} <= row.keys(),
        )
    if any(not task.deps.issubset(tasks) for task in tasks.values()):
        raise InvalidPlan("unknown_dependency")
    return tasks, workers


def _compute_cpm(
    tasks: dict[str, Task],
    order: list[str],
    children: dict[str, list[str]],
) -> tuple[int, list[str], list[str], dict[str, dict[str, int | bool]]]:
    earliest_start: dict[str, int] = {}
    earliest_finish: dict[str, int] = {}
    for name in order:
        es = max((earliest_finish[dep] for dep in tasks[name].deps), default=0)
        earliest_start[name] = es
        earliest_finish[name] = es + tasks[name].duration

    makespan_lb = max(earliest_finish.values())
    latest_start: dict[str, int] = {}
    latest_finish: dict[str, int] = {}
    for name in reversed(order):
        lf = min((latest_start[child] for child in children[name]), default=makespan_lb)
        latest_finish[name] = lf
        latest_start[name] = lf - tasks[name].duration

    slack = {name: latest_start[name] - earliest_start[name] for name in tasks}
    critical_tasks = sorted(name for name in tasks if slack[name] == 0)

    current = min(
        name for name in critical_tasks if earliest_start[name] == 0
    )
    critical_path = [current]
    while True:
        next_candidates = [
            child
            for child in children[current]
            if slack[child] == 0 and earliest_start[child] == earliest_finish[current]
        ]
        if not next_candidates:
            break
        current = min(next_candidates)
        critical_path.append(current)

    task_metrics: dict[str, dict[str, int | bool]] = {
        name: {
            "earliest_start": earliest_start[name],
            "earliest_finish": earliest_finish[name],
            "latest_start": latest_start[name],
            "latest_finish": latest_finish[name],
            "slack": slack[name],
            "critical": slack[name] == 0,
        }
        for name in sorted(tasks)
    }
    return makespan_lb, critical_tasks, critical_path, task_metrics


def _compute_closure_and_reduction(
    tasks: dict[str, Task],
    order: list[str],
    sorted_ids: list[str],
) -> tuple[dict[str, int], dict[str, int], list[dict[str, str]], dict[str, list[str]]]:
    bit = {name: 1 << idx for idx, name in enumerate(sorted_ids)}
    anc_mask: dict[str, int] = {}
    for name in order:
        mask = 0
        for parent in tasks[name].deps:
            mask |= bit[parent] | anc_mask[parent]
        anc_mask[name] = mask

    redundant_set: set[tuple[str, str]] = set()
    reduced_children: dict[str, list[str]] = {name: [] for name in sorted_ids}
    for name in sorted_ids:
        deps = sorted(tasks[name].deps)
        for parent in deps:
            if any(anc_mask[other] & bit[parent] for other in deps if other != parent):
                redundant_set.add((parent, name))
            else:
                reduced_children[parent].append(name)

    redundant_dependencies = [
        {"from": src, "to": dst} for src, dst in sorted(redundant_set)
    ]
    return bit, anc_mask, redundant_dependencies, reduced_children


def _max_conflict_clique_lb(
    tasks: dict[str, Task],
    sorted_ids: list[str],
) -> int:
    n = len(sorted_ids)
    if n <= 1:
        return sum(tasks[name].duration for name in sorted_ids)
    raw_weights = [tasks[name].duration for name in sorted_ids]
    raw_adj = [0] * n
    for i in range(n):
        ti = tasks[sorted_ids[i]]
        for j in range(i + 1, n):
            if ti.conflicts(tasks[sorted_ids[j]]):
                raw_adj[i] |= 1 << j
                raw_adj[j] |= 1 << i

    # Re-index by descending weight then degree so bit 0 is always heaviest.
    order_idx = sorted(
        range(n),
        key=lambda idx: (-raw_weights[idx], -raw_adj[idx].bit_count(), sorted_ids[idx]),
    )
    inv_pos = [0] * n
    for new_i, old_i in enumerate(order_idx):
        inv_pos[old_i] = new_i
    weights = [raw_weights[old_i] for old_i in order_idx]
    adj = [0] * n
    for new_i, old_i in enumerate(order_idx):
        rem = raw_adj[old_i]
        mapped = 0
        while rem:
            lsb = rem & -rem
            mapped |= 1 << inv_pos[lsb.bit_length() - 1]
            rem ^= lsb
        adj[new_i] = mapped

    best = max(weights)

    # Seed with deterministic greedy cliques from every vertex.
    for start in range(n):
        total = weights[start]
        cands = adj[start]
        while cands:
            pick = cands & -cands
            nxt = pick.bit_length() - 1
            total += weights[nxt]
            cands &= adj[nxt]
        best = max(best, total)

    steps = 0
    step_limit = 50_000

    def _color_upper_bound(cands: int) -> int:
        ub = 0
        rem = cands
        while rem:
            first = rem & -rem
            first_idx = first.bit_length() - 1
            # Vertices are weight-sorted descending, so first in each independent set is max-weight.
            ub += weights[first_idx]
            rem ^= first
            avail = rem & ~adj[first_idx]
            while avail:
                pick = avail & -avail
                idx = pick.bit_length() - 1
                rem ^= pick
                avail = (avail ^ pick) & ~adj[idx]
        return ub

    def _search(cands: int, current_weight: int) -> None:
        nonlocal best, steps
        best = max(best, current_weight)
        if not cands or steps >= step_limit:
            return
        if current_weight + _color_upper_bound(cands) <= best:
            return
        rem = cands
        while rem and steps < step_limit:
            steps += 1
            if current_weight + _color_upper_bound(rem) <= best:
                return
            pick = rem & -rem
            idx = pick.bit_length() - 1
            rem ^= pick
            _search(rem & adj[idx], current_weight + weights[idx])

    _search((1 << n) - 1, 0)
    return best


def _compute_conflict_bounds(
    tasks: dict[str, Task],
    sorted_ids: list[str],
) -> tuple[int, list[dict[str, Any]]]:
    all_paths = sorted({path for task in tasks.values() for path in task.accesses.exact})
    max_duration = max(task.duration for task in tasks.values())
    max_conflict_lb = max_duration
    contested: list[dict[str, Any]] = []

    for path in all_paths:
        chain = _ancestors_of(path) | {path}
        writers = [
            name for name in sorted_ids if not tasks[name].writes.exact.isdisjoint(chain)
        ]
        if not writers:
            continue
        writer_set = set(writers)
        readers = [
            name
            for name in sorted_ids
            if name not in writer_set and not tasks[name].accesses.exact.isdisjoint(chain)
        ]
        lb = sum(tasks[name].duration for name in writers) + max(
            (tasks[name].duration for name in readers),
            default=0,
        )
        max_conflict_lb = max(max_conflict_lb, lb)
        if len(writers) >= 2 or readers:
            contested.append(
                {
                    "path": path,
                    "writers": writers,
                    "readers": readers,
                    "min_duration": lb,
                }
            )

    clique_lb = _max_conflict_clique_lb(tasks, sorted_ids)
    max_conflict_lb = max(max_conflict_lb, clique_lb)
    contested.sort(key=lambda item: (-int(item["min_duration"]), str(item["path"])))
    return max_conflict_lb, contested[:MAX_CONTESTED_PATHS]


def _classify_topology(
    tasks: dict[str, Task],
    sorted_ids: list[str],
    reduced_children: dict[str, list[str]],
    structural_depth: int,
    edge_count: int,
) -> str:
    if structural_depth == len(tasks):
        return "sequential"
    if edge_count == 0:
        return "parallel"
    sinks = [name for name in sorted_ids if not reduced_children[name]]
    if len(sinks) == 1 and all(
        len(reduced_children[name]) == 1 for name in sorted_ids if name != sinks[0]
    ):
        return "hierarchical"
    return "hybrid"


def _schedule_timeline(
    tasks: dict[str, Task],
    workers: int,
    priority: list[str],
) -> tuple[list[dict[str, int | str]], int]:
    active: dict[int, tuple[str, int]] = {}
    completed: set[str] = set()
    started: set[str] = set()
    timeline: list[dict[str, int | str]] = []
    now = 0

    while len(completed) < len(tasks):
        finished_slots = [slot for slot, (_, end) in active.items() if end == now]
        for slot in finished_slots:
            name, _ = active.pop(slot)
            completed.add(name)
        if len(completed) == len(tasks):
            break

        free_slots = [slot for slot in range(1, workers + 1) if slot not in active]
        for name in priority:
            if not free_slots:
                break
            if name in started or not tasks[name].deps.issubset(completed):
                continue
            if any(tasks[name].conflicts(tasks[running]) for running, _ in active.values()):
                continue
            slot = free_slots.pop(0)
            end = now + tasks[name].duration
            active[slot] = (name, end)
            started.add(name)
            timeline.append({"task": name, "worker": slot, "start": now, "end": end})

        now = min(end for _, end in active.values())

    timeline.sort(key=lambda entry: (int(entry["start"]), int(entry["worker"]), str(entry["task"])))
    makespan = max(int(entry["end"]) for entry in timeline)
    return timeline, makespan


def _wave_timeline(
    tasks: dict[str, Task],
    waves: list[list[str]],
) -> tuple[list[dict[str, int | str]], int]:
    timeline: list[dict[str, int | str]] = []
    now = 0
    for wave in waves:
        for slot, name in enumerate(wave, start=1):
            timeline.append(
                {
                    "task": name,
                    "worker": slot,
                    "start": now,
                    "end": now + tasks[name].duration,
                }
            )
        now += max(tasks[name].duration for name in wave)
    timeline.sort(key=lambda entry: (int(entry["start"]), int(entry["worker"]), str(entry["task"])))
    return timeline, now


def _timeline_sort_key(
    candidate: tuple[int, int, list[dict[str, int | str]]],
) -> tuple[int, int, tuple[tuple[int, int, str, int], ...]]:
    makespan, is_barrier_fallback, entries = candidate
    sig = tuple(
        (int(e["start"]), int(e["worker"]), str(e["task"]), int(e["end"]))
        for e in entries
    )
    return (makespan, is_barrier_fallback, sig)


def _exact_schedule_bb(
    tasks: dict[str, Task],
    sorted_ids: list[str],
    workers: int,
    rank: dict[str, int],
    initial_best_ms: int,
    initial_timeline: list[dict[str, int | str]],
    combined_lb: int,
) -> tuple[int, list[dict[str, int | str]], bool]:
    """Bounded deterministic branch-and-bound schedule refiner for small DAGs (n <= 18)."""
    n = len(sorted_ids)
    full_mask = (1 << n) - 1
    id_to_idx = {name: i for i, name in enumerate(sorted_ids)}
    dur = [tasks[name].duration for name in sorted_ids]
    tail_after = [rank[name] - dur[i] for i, name in enumerate(sorted_ids)]
    tail_full = [rank[name] for name in sorted_ids]
    dep_mask = [0] * n
    conflict_mask = [0] * n
    for i, name in enumerate(sorted_ids):
        for dep in tasks[name].deps:
            dep_mask[i] |= 1 << id_to_idx[dep]
        for j in range(i + 1, n):
            if tasks[name].conflicts(tasks[sorted_ids[j]]):
                conflict_mask[i] |= 1 << j
                conflict_mask[j] |= 1 << i

    best_ms = initial_best_ms
    best_timeline = initial_timeline
    states = 0
    state_limit = 20_000
    hit_limit = False
    best_seen: dict[tuple[int, tuple[tuple[int, int], ...]], int] = {}

    def _enumerate_launches(
        ready: list[int],
        limit_k: int,
        max_subsets: int = 64,
    ) -> tuple[list[tuple[int, ...]], bool]:
        results: list[tuple[int, ...]] = []
        capped = False

        def _bt(pos: int, chosen: list[int], chosen_conflict: int) -> None:
            nonlocal capped
            if len(results) >= max_subsets:
                capped = True
                return
            if chosen:
                results.append(tuple(chosen))
            if len(chosen) >= limit_k or pos >= len(ready):
                return
            for idx in range(pos, len(ready)):
                task_i = ready[idx]
                if chosen_conflict & (1 << task_i):
                    continue
                chosen.append(task_i)
                _bt(idx + 1, chosen, chosen_conflict | conflict_mask[task_i])
                chosen.pop()
                if capped:
                    return

        _bt(0, [], 0)
        # Prefer larger, higher-rank launches first to tighten best_ms quickly.
        results.sort(
            key=lambda sub: (-len(sub), -sum(tail_full[i] for i in sub), sub)
        )
        return results, capped

    def _dfs(
        now: int,
        completed_mask: int,
        started_mask: int,
        active: tuple[tuple[int, int, int], ...],
        entries: list[dict[str, int | str]],
    ) -> None:
        nonlocal best_ms, best_timeline, states, hit_limit
        if best_ms == combined_lb:
            return
        if states >= state_limit:
            hit_limit = True
            return
        states += 1

        if active:
            fin_now = [item for item in active if item[0] == now]
            if fin_now:
                for _, task_i, _ in fin_now:
                    completed_mask |= 1 << task_i
                active = tuple(item for item in active if item[0] != now)

        if completed_mask == full_mask:
            if now < best_ms:
                best_ms = now
                best_timeline = sorted(
                    entries,
                    key=lambda e: (int(e["start"]), int(e["worker"]), str(e["task"])),
                )
            elif now == best_ms:
                cand_tl = sorted(
                    entries,
                    key=lambda e: (int(e["start"]), int(e["worker"]), str(e["task"])),
                )
                if _timeline_sort_key((now, 0, cand_tl)) < _timeline_sort_key(
                    (best_ms, 0, best_timeline)
                ):
                    best_timeline = cand_tl
            return

        active_canon = tuple(sorted((end, task_i) for end, task_i, _ in active))
        key = (completed_mask, active_canon)
        prev = best_seen.get(key)
        if prev is not None and prev <= now:
            return
        best_seen[key] = now

        rem_work = 0
        dep_lb = now
        active_task_mask = 0
        used_slots = 0
        for end, task_i, slot in active:
            active_task_mask |= 1 << task_i
            used_slots |= 1 << slot
            rem_work += end - now
            cand_lb = end + tail_after[task_i]
            dep_lb = max(dep_lb, cand_lb)
        unstarted = full_mask ^ started_mask
        rem = unstarted
        while rem:
            lsb = rem & -rem
            idx = lsb.bit_length() - 1
            rem ^= lsb
            rem_work += dur[idx]
            cand_lb = now + tail_full[idx]
            dep_lb = max(dep_lb, cand_lb)
        work_lb = now + (rem_work + workers - 1) // workers
        if dep_lb >= best_ms or work_lb >= best_ms:
            return

        free_slots = [s for s in range(1, workers + 1) if not (used_slots & (1 << s))]
        ready: list[int] = []
        if free_slots:
            rem = unstarted
            while rem:
                lsb = rem & -rem
                idx = lsb.bit_length() - 1
                rem ^= lsb
                if (dep_mask[idx] & completed_mask) == dep_mask[idx] and not (
                    conflict_mask[idx] & active_task_mask
                ):
                    ready.append(idx)

        if ready and free_slots:
            ready.sort(key=lambda idx: (-tail_full[idx], -dur[idx], idx))
            subsets, capped = _enumerate_launches(ready, len(free_slots))
            if capped:
                hit_limit = True
            for subset in subsets:
                new_active = list(active)
                new_started = started_mask
                added = 0
                for offset, task_i in enumerate(subset):
                    slot = free_slots[offset]
                    end = now + dur[task_i]
                    new_active.append((end, task_i, slot))
                    new_started |= 1 << task_i
                    entries.append(
                        {"task": sorted_ids[task_i], "worker": slot, "start": now, "end": end}
                    )
                    added += 1
                nxt_now = min(item[0] for item in new_active)
                _dfs(nxt_now, completed_mask, new_started, tuple(new_active), entries)
                for _ in range(added):
                    entries.pop()
                if best_ms == combined_lb or states >= state_limit:
                    if states >= state_limit:
                        hit_limit = True
                    return

        if active:
            nxt_now = min(item[0] for item in active)
            _dfs(nxt_now, completed_mask, started_mask, active, entries)

    _dfs(0, 0, 0, (), [])
    exhausted = (best_ms == combined_lb) or (not hit_limit)
    return best_ms, best_timeline, exhausted


def plan(data: Any) -> dict[str, Any]:
    tasks, workers = parse(data)
    sorted_ids = sorted(tasks)
    dag = TopologicalSorter({name: sorted(tasks[name].deps) for name in sorted_ids})
    order = list(
        dag.static_order()
    )  # Includes every task or raises CycleError with a witness.

    children: dict[str, list[str]] = {name: [] for name in sorted_ids}
    for name in sorted_ids:
        for parent in tasks[name].deps:
            children[parent].append(name)

    rank = {name: task.duration for name, task in tasks.items()}
    for name in reversed(order):
        for parent in tasks[name].deps:
            rank[parent] = max(rank[parent], tasks[parent].duration + rank[name])

    priority = sorted(sorted_ids, key=lambda key: (-rank[key], key))
    done: set[str] = set()
    waves: list[list[str]] = []
    delays: list[dict[str, int | str]] = []
    duration = 0
    while len(done) < len(tasks):
        wave: list[str] = []
        for name in priority:
            if name in done or not tasks[name].deps.issubset(done):
                continue
            blocker = next(
                (other for other in wave if tasks[name].conflicts(tasks[other])), None
            )
            if blocker is not None:
                delays.append(
                    {"wave": len(waves) + 1, "task": name, "blocked_by": blocker}
                )
                continue
            wave.append(name)
            if len(wave) == workers:
                break
        waves.append(wave)
        duration += max(tasks[name].duration for name in wave)
        done.update(wave)

    makespan_lb, critical_tasks, critical_path, task_metrics = _compute_cpm(
        tasks, order, children
    )
    bit, anc_mask, redundant_dependencies, reduced_children = _compute_closure_and_reduction(
        tasks, order, sorted_ids
    )
    conflict_lb, contested_paths = _compute_conflict_bounds(tasks, sorted_ids)

    depth: dict[str, int] = {}
    for name in order:
        depth[name] = 1 + max((depth[parent] for parent in tasks[name].deps), default=0)
    structural_depth = max(depth.values())
    asap_width = max(Counter(depth.values()).values())
    edge_count = sum(len(task.deps) for task in tasks.values())
    topology = _classify_topology(
        tasks, sorted_ids, reduced_children, structural_depth, edge_count
    )

    conflict_degree: dict[str, int] = {name: 0 for name in sorted_ids}
    conflict_weight: dict[str, int] = {name: 0 for name in sorted_ids}
    incomparable_conflict_pairs = 0
    for idx, left in enumerate(sorted_ids):
        for right in sorted_ids[idx + 1 :]:
            if (anc_mask[right] & bit[left]) or (anc_mask[left] & bit[right]):
                continue
            if tasks[left].conflicts(tasks[right]):
                incomparable_conflict_pairs += 1
                conflict_degree[left] += 1
                conflict_degree[right] += 1
                conflict_weight[left] += tasks[right].duration
                conflict_weight[right] += tasks[left].duration

    timeline_priority = sorted(
        sorted_ids, key=lambda key: (-rank[key], -conflict_degree[key], key)
    )
    edf_priority = sorted(
        sorted_ids, key=lambda key: (int(task_metrics[key]["latest_start"]), -tasks[key].duration, key)
    )
    lpt_priority = sorted(
        sorted_ids, key=lambda key: (-tasks[key].duration, -rank[key], key)
    )
    contention_priority = sorted(
        sorted_ids,
        key=lambda key: (-(rank[key] + conflict_weight[key]), -conflict_degree[key], key),
    )
    wave_order = [name for wave in waves for name in wave]
    candidates: list[tuple[int, int, list[dict[str, int | str]]]] = []
    seen_orders: set[tuple[str, ...]] = set()
    for order_cand in (
        timeline_priority,
        priority,
        edf_priority,
        lpt_priority,
        contention_priority,
        wave_order,
    ):
        key_order = tuple(order_cand)
        if key_order in seen_orders:
            continue
        seen_orders.add(key_order)
        cand_tl, cand_ms = _schedule_timeline(tasks, workers, order_cand)
        candidates.append((cand_ms, 0, cand_tl))
    wave_tl, wave_ms = _wave_timeline(tasks, waves)
    candidates.append((wave_ms, 1, wave_tl))
    timeline_makespan, _, timeline = min(candidates, key=_timeline_sort_key)

    total_work = sum(task.duration for task in tasks.values())
    work_lb = (total_work + workers - 1) // workers
    combined_lb = max(makespan_lb, work_lb, conflict_lb)
    schedule_optimal = timeline_makespan == combined_lb
    if len(tasks) <= 18 and not schedule_optimal:
        bb_ms, bb_tl, exhausted = _exact_schedule_bb(
            tasks,
            sorted_ids,
            workers,
            rank,
            timeline_makespan,
            timeline,
            combined_lb,
        )
        if bb_ms < timeline_makespan or (
            bb_ms == timeline_makespan
            and _timeline_sort_key((bb_ms, 0, bb_tl))
            < _timeline_sort_key((timeline_makespan, 0, timeline))
        ):
            timeline_makespan = bb_ms
            timeline = bb_tl
        schedule_optimal = (timeline_makespan == combined_lb) or exhausted
    optimality_gap = timeline_makespan - combined_lb
    missing = sorted(name for name, task in tasks.items() if not task.declared)

    return {
        "max_workers": workers,
        "waves": waves,
        "critical_path_lower_bound": makespan_lb,
        "planned_duration": duration,
        "ownership": "unverified" if missing else "declared",
        "missing_declarations": missing,
        "conflict_delays": delays,
        "dispatched": False,
        "topology": topology,
        "critical_tasks": critical_tasks,
        "critical_path": critical_path,
        "task_metrics": task_metrics,
        "redundant_dependencies": redundant_dependencies,
        "contested_paths": contested_paths,
        "lower_bounds": {
            "dependency": makespan_lb,
            "work": work_lb,
            "conflict": conflict_lb,
            "combined": combined_lb,
        },
        "dag_metrics": {
            "node_count": len(tasks),
            "edge_count": edge_count,
            "redundant_edge_count": len(redundant_dependencies),
            "structural_depth": structural_depth,
            "asap_width": asap_width,
            "planned_wave_width": max(len(wave) for wave in waves),
            "total_work": total_work,
            "parallelism_ratio": round(total_work / makespan_lb, 4),
            "incomparable_conflict_pairs": incomparable_conflict_pairs,
        },
        "timeline": timeline,
        "timeline_makespan": timeline_makespan,
        "barrier_overhead": duration - timeline_makespan,
        "worker_utilization": round(total_work / (workers * timeline_makespan), 4),
        "schedule_optimal": schedule_optimal,
        "optimality_gap": optimality_gap,
    }


def main(args: list[str] | None = None) -> int:
    parser = _JsonArgParser(description=__doc__)
    parser.add_argument(
        "--input", required=True, help="UTF-8 JSON file or - for standard input"
    )
    result: dict[str, Any]
    try:
        parsed = parser.parse_args(sys.argv[1:] if args is None else args)
        if parsed.input == "-":
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with open(parsed.input, "rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise InvalidPlan("input_too_large")
        result = plan(
            json.loads(
                raw.decode("utf-8-sig"),
                object_pairs_hook=unique_object,
                parse_float=reject_number,
                parse_constant=reject_number,
            )
        )
    except CycleError as exc:
        result = {"error": "dependency_cycle", "cycle": exc.args[1]}
    except InvalidPlan as exc:
        result = {"error": str(exc)}
    except OSError:
        result = {"error": "unreadable_input"}
    except (ValueError, RecursionError):
        result = {"error": "invalid_json"}
    print(json.dumps(result, sort_keys=True))
    return 2 if "error" in result else 0


if __name__ == "__main__":
    sys.exit(main())
