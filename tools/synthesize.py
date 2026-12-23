"""Analyze competing claims against declared sources and provenance locally."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import Any, NoReturn

MAX_BYTES = 256 * 1024
MAX_SOURCES = 256
MAX_CLAIMS = 128
MAX_EVIDENCE_PER_CLAIM = 64
MAX_GROUPS = 64

LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
SOURCE_KINDS: frozenset[str] = frozenset({
    "primary_log",
    "test_run",
    "code",
    "metric",
    "doc",
    "model_output",
})
PRIMARY_KINDS: frozenset[str] = frozenset({
    "primary_log",
    "test_run",
    "code",
    "metric",
})
STANCES: frozenset[str] = frozenset({"supports", "conflicts", "inconclusive"})


class InvalidSynthesis(ValueError):
    """Fixed error code safe to print without leaking claim text."""


class _JsonArgParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise InvalidSynthesis("usage")


def unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(items)
    if len(result) != len(items):
        raise InvalidSynthesis("duplicate_key")
    return result


def reject_number(_value: str) -> Any:
    raise InvalidSynthesis("invalid_number")


def _require_text(value: Any, max_len: int, reason: str) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= max_len
        or not value.strip()
        or any(unicodedata.category(ch).startswith("C") for ch in value)
    ):
        raise InvalidSynthesis(reason)
    return value.strip()


def _require_label(value: Any, reason: str) -> str:
    if not isinstance(value, str) or not LABEL_RE.fullmatch(value):
        raise InvalidSynthesis(reason)
    return value


@dataclass(frozen=True, slots=True)
class Source:
    id: str
    kind: str
    origin: str
    derived_from: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    source: str
    stance: str
    location: str | None


@dataclass(frozen=True, slots=True)
class Claim:
    id: str
    summary: str
    evidence: tuple[EvidenceRef, ...]


def _parse_input(
    data: Any,
) -> tuple[str, dict[str, Source], dict[str, Claim], list[tuple[str, ...]]]:
    if not isinstance(data, dict) or data.keys() - {
        "decision",
        "sources",
        "claims",
        "competing_groups",
    }:
        raise InvalidSynthesis("invalid_request")
    if not {"decision", "sources", "claims"} <= data.keys():
        raise InvalidSynthesis("invalid_request")

    decision = _require_text(data["decision"], 512, "invalid_decision")
    raw_sources = data["sources"]
    if not isinstance(raw_sources, list) or not 1 <= len(raw_sources) <= MAX_SOURCES:
        raise InvalidSynthesis("invalid_sources")

    sources: dict[str, Source] = {}
    for row in raw_sources:
        if (
            not isinstance(row, dict)
            or row.keys() - {"id", "kind", "origin", "derived_from"}
            or not {"id", "kind"} <= row.keys()
        ):
            raise InvalidSynthesis("invalid_source")
        src_id = _require_label(row["id"], "invalid_source_id")
        if src_id in sources:
            raise InvalidSynthesis("duplicate_source_id")
        kind = row["kind"]
        if not isinstance(kind, str) or kind not in SOURCE_KINDS:
            raise InvalidSynthesis("invalid_source_kind")
        origin = (
            _require_text(row["origin"], 128, "invalid_origin")
            if "origin" in row
            else src_id
        )
        raw_derived = row.get("derived_from", [])
        if not isinstance(raw_derived, list) or len(raw_derived) > MAX_SOURCES:
            raise InvalidSynthesis("invalid_derived_from")
        derived = tuple(_require_label(item, "invalid_derived_from") for item in raw_derived)
        if len(set(derived)) != len(derived):
            raise InvalidSynthesis("duplicate_derived_from")
        sources[src_id] = Source(id=src_id, kind=kind, origin=origin, derived_from=derived)

    for src in sources.values():
        if any(parent not in sources for parent in src.derived_from):
            raise InvalidSynthesis("unknown_source")

    raw_claims = data["claims"]
    if not isinstance(raw_claims, list) or not 1 <= len(raw_claims) <= MAX_CLAIMS:
        raise InvalidSynthesis("invalid_claims")

    claims: dict[str, Claim] = {}
    for row in raw_claims:
        if (
            not isinstance(row, dict)
            or row.keys() - {"id", "summary", "evidence"}
            or not {"id", "summary", "evidence"} <= row.keys()
        ):
            raise InvalidSynthesis("invalid_claim")
        claim_id = _require_label(row["id"], "invalid_claim_id")
        if claim_id in claims:
            raise InvalidSynthesis("duplicate_claim_id")
        summary = _require_text(row["summary"], 512, "invalid_summary")
        raw_evidence = row["evidence"]
        if (
            not isinstance(raw_evidence, list)
            or len(raw_evidence) > MAX_EVIDENCE_PER_CLAIM
        ):
            raise InvalidSynthesis("invalid_evidence")
        refs: list[EvidenceRef] = []
        seen_sources: dict[str, str] = {}
        for item in raw_evidence:
            if (
                not isinstance(item, dict)
                or item.keys() - {"source", "stance", "location"}
                or not {"source", "stance"} <= item.keys()
            ):
                raise InvalidSynthesis("invalid_evidence")
            src_id = _require_label(item["source"], "unknown_source")
            if src_id not in sources:
                raise InvalidSynthesis("unknown_source")
            stance = item["stance"]
            if not isinstance(stance, str) or stance not in STANCES:
                raise InvalidSynthesis("invalid_stance")
            prev_stance = seen_sources.get(src_id)
            if prev_stance is not None:
                if prev_stance == stance:
                    raise InvalidSynthesis("duplicate_evidence")
                raise InvalidSynthesis("conflicting_source_stance")
            seen_sources[src_id] = stance
            location = (
                _require_text(item["location"], 256, "invalid_location")
                if "location" in item
                else None
            )
            refs.append(EvidenceRef(source=src_id, stance=stance, location=location))
        claims[claim_id] = Claim(id=claim_id, summary=summary, evidence=tuple(refs))

    raw_groups = data.get("competing_groups", [])
    if not isinstance(raw_groups, list) or len(raw_groups) > MAX_GROUPS:
        raise InvalidSynthesis("invalid_competing_groups")
    groups: list[tuple[str, ...]] = []
    for raw_group in raw_groups:
        if not isinstance(raw_group, list) or len(raw_group) < 2:
            raise InvalidSynthesis("invalid_competing_group")
        group = tuple(_require_label(cid, "invalid_competing_group") for cid in raw_group)
        if len(set(group)) != len(group) or any(cid not in claims for cid in group):
            raise InvalidSynthesis("invalid_competing_group")
        groups.append(group)

    return decision, sources, claims, groups


def _provenance_roots(sources: dict[str, Source]) -> dict[str, frozenset[str]]:
    sorted_ids = sorted(sources)
    sorter: TopologicalSorter[str] = TopologicalSorter(
        {src_id: sorted(sources[src_id].derived_from) for src_id in sorted_ids}
    )
    order = list(sorter.static_order())
    roots: dict[str, frozenset[str]] = {}
    for src_id in order:
        src = sources[src_id]
        if not src.derived_from:
            key = (
                f"model:{src.origin.casefold()}"
                if src.kind == "model_output"
                else f"source:{src.id}"
            )
            roots[src_id] = frozenset({key})
        else:
            merged: set[str] = set()
            for parent in src.derived_from:
                merged.update(roots[parent])
            roots[src_id] = frozenset(merged)
    return roots


def _cluster_counts(
    src_ids: list[str],
    roots: dict[str, frozenset[str]],
) -> tuple[int, int, list[dict[str, Any]]]:
    cluster_members: dict[str, list[str]] = defaultdict(list)
    all_roots: set[str] = set()
    for src_id in src_ids:
        for root_key in roots[src_id]:
            all_roots.add(root_key)
            cluster_members[root_key].append(src_id)
    shared = [
        {"provenance": key, "sources": sorted(members)}
        for key, members in sorted(cluster_members.items())
        if len(members) >= 2
    ]
    return len(src_ids), len(all_roots), shared


def _claim_verdict(
    supporting: list[Source],
    conflicting: list[Source],
    non_model_support_roots: int,
    effective_primary_support: int,
    effective_primary_conflict: int,
) -> str:
    if supporting and conflicting:
        return "contested"
    if conflicting and effective_primary_conflict >= 1:
        return "refuted_by_primary"
    if not supporting:
        return "unsupported"
    if non_model_support_roots == 0:
        return "model_only_unverified"
    if non_model_support_roots >= 2 and effective_primary_support >= 1:
        return "corroborated"
    if effective_primary_support >= 1:
        return "single_source_supported"
    return "secondary_only"


def _non_model_roots(src_id: str, roots: dict[str, frozenset[str]]) -> frozenset[str]:
    return frozenset(key for key in roots[src_id] if not key.startswith("model:"))


def _single_point_of_failure_roots(
    supporting: list[Source],
    conflicting: list[Source],
    roots: dict[str, frozenset[str]],
    base_verdict: str,
    effective_primary_conflict: int,
) -> list[str]:
    if base_verdict not in {"corroborated", "single_source_supported", "secondary_only"}:
        return []
    candidate_roots = sorted({key for src in supporting for key in roots[src.id]})
    spofs: list[str] = []
    for removed in candidate_roots:
        rem_sup = [src for src in supporting if any(k != removed for k in roots[src.id])]
        rem_non_model = {
            k for src in rem_sup for k in roots[src.id] if k != removed and not k.startswith("model:")
        }
        rem_eff_primary = sum(
            1
            for src in rem_sup
            if src.kind in PRIMARY_KINDS
            and any(k != removed and not k.startswith("model:") for k in roots[src.id])
        )
        degraded = _claim_verdict(
            rem_sup,
            conflicting,
            len(rem_non_model),
            rem_eff_primary,
            effective_primary_conflict,
        )
        if degraded != base_verdict:
            spofs.append(removed)
    return spofs


def synthesize(data: Any) -> dict[str, Any]:
    """Evaluate claim support, provenance independence, and competing hypotheses."""
    decision, sources, claims, groups = _parse_input(data)
    roots = _provenance_roots(sources)

    claim_reports: list[dict[str, Any]] = []
    claim_verdicts: dict[str, str] = {}
    claim_support_primary: dict[str, set[str]] = {}
    claim_conflict_primary: dict[str, set[str]] = {}

    contested_claims: list[str] = []
    model_only_claims: list[str] = []
    echo_chamber_claims: list[str] = []
    secondary_only_claims: list[str] = []

    for claim_id in sorted(claims):
        claim = claims[claim_id]
        supporting_ids = sorted({ref.source for ref in claim.evidence if ref.stance == "supports"})
        conflicting_ids = sorted({ref.source for ref in claim.evidence if ref.stance == "conflicts"})
        inconclusive_ids = sorted(
            {ref.source for ref in claim.evidence if ref.stance == "inconclusive"}
        )

        supporting = [sources[sid] for sid in supporting_ids]
        conflicting = [sources[sid] for sid in conflicting_ids]

        raw_sup, ind_sup, shared_sup = _cluster_counts(supporting_ids, roots)
        raw_con, ind_con, shared_con = _cluster_counts(conflicting_ids, roots)
        non_model_sup_roots = len(
            {root_key for sid in supporting_ids for root_key in _non_model_roots(sid, roots)}
        )
        primary_sup = sorted(
            src.id
            for src in supporting
            if src.kind in PRIMARY_KINDS and _non_model_roots(src.id, roots)
        )
        primary_con = sorted(
            src.id
            for src in conflicting
            if src.kind in PRIMARY_KINDS and _non_model_roots(src.id, roots)
        )
        verdict = _claim_verdict(
            supporting,
            conflicting,
            non_model_sup_roots,
            len(primary_sup),
            len(primary_con),
        )
        spof_roots = _single_point_of_failure_roots(
            supporting, conflicting, roots, verdict, len(primary_con)
        )
        echo_detected = bool(shared_sup) or bool(shared_con)

        claim_verdicts[claim_id] = verdict
        claim_support_primary[claim_id] = set(primary_sup)
        claim_conflict_primary[claim_id] = set(primary_con)

        if verdict == "contested":
            contested_claims.append(claim_id)
        elif verdict == "model_only_unverified":
            model_only_claims.append(claim_id)
        elif verdict == "secondary_only":
            secondary_only_claims.append(claim_id)
        if echo_detected:
            echo_chamber_claims.append(claim_id)

        evidence_table = [
            {
                "source": ref.source,
                "kind": sources[ref.source].kind,
                "origin": sources[ref.source].origin,
                "stance": ref.stance,
                "location": ref.location,
                "provenance_roots": sorted(roots[ref.source]),
            }
            for ref in sorted(
                claim.evidence,
                key=lambda item: (item.source, item.stance, item.location or ""),
            )
        ]

        claim_reports.append({
            "id": claim_id,
            "summary": claim.summary,
            "verdict": verdict,
            "supporting": {
                "raw_count": raw_sup,
                "independent_count": ind_sup,
                "primary_count": len(primary_sup),
                "shared_provenance_clusters": shared_sup,
            },
            "conflicting": {
                "raw_count": raw_con,
                "independent_count": ind_con,
                "primary_count": len(primary_con),
                "shared_provenance_clusters": shared_con,
            },
            "inconclusive_sources": inconclusive_ids,
            "echo_chamber_detected": echo_detected,
            "single_point_of_failure_roots": spof_roots,
            "evidence": evidence_table,
        })

    group_reports: list[dict[str, Any]] = []
    undecided_groups = 0
    for idx, group in enumerate(groups, start=1):
        ordered = sorted(group)
        sup_union: set[str] = set()
        con_union: set[str] = set()
        for cid in ordered:
            sup_union.update(claim_support_primary[cid])
            con_union.update(claim_conflict_primary[cid])
        discriminating = sorted(sup_union & con_union)
        grounded = [
            cid
            for cid in ordered
            if claim_verdicts[cid] in {"corroborated", "single_source_supported"}
        ]
        resolved = len(grounded) == 1 and all(
            claim_verdicts[cid] == "refuted_by_primary"
            or bool(claim_support_primary[grounded[0]] & claim_conflict_primary[cid])
            for cid in ordered
            if cid != grounded[0]
        )
        needs_experiment = not resolved
        if needs_experiment:
            undecided_groups += 1
        unresolved = (
            [cid for cid in ordered if claim_verdicts[cid] != "refuted_by_primary"]
            if needs_experiment
            else []
        )
        group_reports.append({
            "group": idx,
            "claims": ordered,
            "discriminating_primary_sources": discriminating,
            "uniquely_grounded_claim": grounded[0] if resolved else None,
            "needs_deciding_experiment": needs_experiment,
            "unresolved_claims": unresolved,
        })

    unresolved_risks: list[str] = []
    if contested_claims:
        unresolved_risks.append(f"contested_claims:{','.join(contested_claims)}")
    if model_only_claims:
        unresolved_risks.append(f"model_only_unverified:{','.join(model_only_claims)}")
    if echo_chamber_claims:
        unresolved_risks.append(f"shared_provenance:{','.join(echo_chamber_claims)}")
    if secondary_only_claims:
        unresolved_risks.append(f"secondary_only:{','.join(secondary_only_claims)}")
    if undecided_groups:
        unresolved_risks.append(f"undecided_competing_groups:{undecided_groups}")

    contributing_origins = sorted({src.origin for src in sources.values()})
    contributing_models = sorted(
        {src.origin for src in sources.values() if src.kind == "model_output"}
    )

    return {
        "decision": decision,
        "contributing_origins": contributing_origins,
        "contributing_models": contributing_models,
        "claims": claim_reports,
        "competing_groups": group_reports,
        "unresolved_risks": unresolved_risks,
        "claim_boundary": {
            "is_truth_proof": False,
            "release_authorized": False,
            "agreement_is_proof": False,
        },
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
            raise InvalidSynthesis("input_too_large")
        result = synthesize(
            json.loads(
                raw.decode("utf-8-sig"),
                object_pairs_hook=unique_object,
                parse_float=reject_number,
                parse_constant=reject_number,
            )
        )
    except CycleError as exc:
        result = {"error": "provenance_cycle", "cycle": exc.args[1]}
    except InvalidSynthesis as exc:
        result = {"error": str(exc)}
    except OSError:
        result = {"error": "unreadable_input"}
    except (ValueError, RecursionError):
        result = {"error": "invalid_json"}
    print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    return 2 if "error" in result else 0


if __name__ == "__main__":
    sys.exit(main())
