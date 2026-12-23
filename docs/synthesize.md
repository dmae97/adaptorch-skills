# Compare competing claims with provenance checks

Use `tools/synthesize.py` to audit competing explanations or design alternatives locally
against declared sources and provenance links. Python 3.10+ stdlib only; no network calls.

## Example

Save the following as `claims.json` and run `python tools/synthesize.py --input claims.json`.

```json
{
  "decision": "Identify the checkout latency root cause",
  "sources": [
    {"id": "trace_01", "kind": "primary_log", "origin": "prod-checkout-logs"},
    {"id": "model_a", "kind": "model_output", "origin": "model-alpha"},
    {"id": "model_b", "kind": "model_output", "origin": "model-alpha"},
    {"id": "summary_a", "kind": "model_output", "origin": "model-beta", "derived_from": ["trace_01"]}
  ],
  "claims": [
    {
      "id": "db_pool",
      "summary": "Database connection pool exhaustion caused timeouts",
      "evidence": [
        {"source": "trace_01", "stance": "supports", "location": "line 42"},
        {"source": "summary_a", "stance": "supports", "location": "para 1"}
      ]
    },
    {
      "id": "dns_blip",
      "summary": "Transient DNS failures caused timeouts",
      "evidence": [
        {"source": "model_a", "stance": "supports"},
        {"source": "model_b", "stance": "supports"}
      ]
    }
  ],
  "competing_groups": [["db_pool", "dns_blip"]]
}
```

In this example:

- `model_a` and `model_b` share the same model origin (`model-alpha`), so `dns_blip` has
  `raw_count: 2`, `independent_count: 1`, `echo_chamber_detected: true`, and verdict
  `model_only_unverified`.
- `summary_a` is derived from `trace_01`, so `db_pool` also has `independent_count: 1`
  (`single_source_supported`, not `corroborated`).
- Neither claim is refuted by a primary source and no single primary source discriminates
  between them, so `needs_deciding_experiment` is `true`.

## Schema and verdicts

- Input is a UTF-8 JSON object (optional BOM accepted) up to 256 KiB. Duplicate keys,
  unknown fields, control characters, and non-integer numbers are rejected (exit 2).
- `sources` (1–256): unique `id`, `kind` (`primary_log`, `test_run`, `code`, `metric`,
  `doc`, `model_output`), optional `origin`, optional acyclic `derived_from` list.
  Cycles return `{"error": "provenance_cycle", "cycle": [...]}`.
- `claims` (1–128): unique `id`, `summary`, `evidence` list referencing declared sources
  with `stance` (`supports`, `conflicts`, `inconclusive`) and optional `location`. A
  single source may not declare conflicting stances on the same claim
  (`conflicting_source_stance`).
- `competing_groups` (optional, up to 64): lists of 2+ distinct claim IDs representing
  mutually exclusive hypotheses.

Claim verdicts (only sources with at least one non-model provenance root count as primary support or refutation):

| Verdict | Condition |
| --- | --- |
| `contested` | Both supporting and conflicting evidence exist |
| `refuted_by_primary` | Zero support and at least one primary conflict with a non-model root |
| `unsupported` | Zero supporting evidence and no primary refutation |
| `model_only_unverified` | Support exists, all provenance roots are `model:*` (blocks laundering via `code`/`doc`) |
| `corroborated` | Zero conflict, 2+ independent non-model provenance roots, and 1+ effective primary support |
| `single_source_supported` | Zero conflict, 1+ effective primary support, fewer than 2 independent non-model roots |
| `secondary_only` | Zero conflict, non-model secondary (`doc`) support only |

Each claim also reports `echo_chamber_detected` (shared provenance across either supporting or conflicting evidence) and `single_point_of_failure_roots` (roots whose removal degrades the claim's verdict). Competing groups remain unresolved (`needs_deciding_experiment: true`) when any alternative claim is `unsupported` instead of refuted by a primary source.

Outputs always carry `claim_boundary` with `is_truth_proof: false`,
`release_authorized: false`, and `agreement_is_proof: false`.

Run the checks with `python -m unittest discover -s tests -p test_synthesize.py`.
