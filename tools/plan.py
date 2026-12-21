"""Build deterministic dependency waves over declared inputs. Never execute tasks."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

MAX_BYTES = 256 * 1024
MAX_TASKS = 256
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")


class InvalidPlan(ValueError):
    """Input error with a fixed reason safe to print."""


def unique_object(items):
    result = dict(items)
    if len(result) != len(items):
        raise InvalidPlan("duplicate_key")
    return result


def integer(value, limit, reason):
    if type(value) is not int or not 1 <= value <= limit:
        raise InvalidPlan(reason)
    return value


def paths(values):
    if not isinstance(values, list) or len(values) > 64:
        raise InvalidPlan("invalid_paths")
    normalized = set()
    for value in values:
        if not isinstance(value, str) or not 1 <= len(value) <= 255:
            raise InvalidPlan("invalid_path")
        key = unicodedata.normalize("NFC", value.casefold().replace("\\", "/"))
        if (
            re.search(r'[:*?"<>|\[\]]', key)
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
    return normalized


@dataclass
class Footprint:
    exact: set[str]
    ancestors: set[str]

    @classmethod
    def build(cls, exact):
        ancestors = {p[:i] for p in exact for i, char in enumerate(p) if char == "/"}
        return cls(exact, ancestors)

    def overlaps(self, other):
        # Do not intersect ancestor sets: siblings may safely share a parent.
        return not (
            self.exact.isdisjoint(other.exact)
            and self.exact.isdisjoint(other.ancestors)
            and self.ancestors.isdisjoint(other.exact)
        )


@dataclass
class Task:
    deps: frozenset[str]
    duration: int
    writes: Footprint
    accesses: Footprint
    declared: bool

    def conflicts(self, other):
        return self.writes.overlaps(other.accesses) or other.writes.overlaps(
            self.accesses
        )


def parse(data):
    if not isinstance(data, dict) or data.keys() - {"tasks", "max_workers"}:
        raise InvalidPlan("invalid_request")
    workers = integer(data.get("max_workers", 4), 4, "invalid_max_workers")
    rows = data.get("tasks")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_TASKS:
        raise InvalidPlan("invalid_task_count")
    tasks = {}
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


def plan(data):
    tasks, workers = parse(data)
    dag = TopologicalSorter({name: sorted(tasks[name].deps) for name in sorted(tasks)})
    order = list(
        dag.static_order()
    )  # Includes every task or raises CycleError with a witness.
    rank = {name: task.duration for name, task in tasks.items()}
    for name in reversed(order):
        for parent in tasks[name].deps:
            rank[parent] = max(rank[parent], tasks[parent].duration + rank[name])

    priority = sorted(tasks, key=lambda key: (-rank[key], key))
    done, waves, delays = set(), [], []
    duration = 0
    while len(done) < len(tasks):
        wave = []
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

    missing = sorted(name for name, task in tasks.items() if not task.declared)
    return {
        "max_workers": workers,
        "waves": waves,
        "critical_path_lower_bound": max(rank.values()),
        "planned_duration": duration,
        "ownership": "unverified" if missing else "declared",
        "missing_declarations": missing,
        "conflict_delays": delays,
        "dispatched": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", required=True, help="UTF-8 JSON file or - for standard input"
    )
    args = parser.parse_args()
    try:
        if args.input == "-":
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with open(args.input, "rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise InvalidPlan("input_too_large")
        result = plan(
            json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object)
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
