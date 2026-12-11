"""Transaction-cost evidence for research (inert; not used by trading, risk or replay).

This package records cost evidence with provenance, validates it, and calculates trade costs
that are explicitly complete, partial or unknown. It is **research-only and inactive**:

- nothing in the trading pipeline, the risk engine, the application or the replay framework
  imports it (tests enforce this), so production ``COST_TERMS`` and replay results are
  unchanged;
- it holds no broker evidence: every value comes from records a user supplies later;
- missing, unknown, expired, invalid or conflicting evidence is never treated as zero.

Relation to existing cost code: ``johanna.cost_evidence`` / ``johanna.cost_policy`` remain the
production gate (commission and slippage for the risk engine). This package is the research
evidence layer and reuses ``cost_evidence.rollover_charges`` for the broker rollover schedule.

Modules: ``models`` (evidence records, provenance, statuses, instrument specifications),
``validation`` (assessment, selection, conflicts, quality), ``spread``, ``commission``,
``swap``, ``slippage``, ``conversion``, ``calculator``, ``repository`` (immutable file store),
``reporting`` and ``research`` (opt-in cost-aware view of replay results).
See ``docs/JOHANNA_TRANSACTION_COST_EVIDENCE_MODULE.md``.
"""
