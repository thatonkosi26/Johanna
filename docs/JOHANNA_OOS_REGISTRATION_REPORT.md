# Johanna — Out-of-Sample Registration Report (Fix B, 2026-11-20)

| Item | State |
|---|---|
| Experiment identity, immutable registration, single-run claim, run-time guard (defect F-2) | **Implemented and tested** (temporary registries, synthetic data) |
| Out-of-sample replay on real data | **Not executed** (not authorised; no real dataset exists) |
| Production database or journal changes | **None.** Registration is a local file artifact |

## 1. Design

The configuration fingerprint alone does not identify an experiment. The new **experiment identity** adds the data, the period plan, the validation rules, the protocol and the code. `experiment_id` is the SHA-256 of the canonical identity.

| Identity field | Contents |
|---|---|
| `combination` | Symbol and timeframe |
| `role`, `run_policy` | `development` (repeatable) or `out_of_sample` (`single_run`) |
| `protocol` | `FROZEN_PROTOCOL`: data from 2016-01-01; development and out-of-sample dates; 30-trade rule; 5% gap flag |
| `experiment.config` | `ExperimentConfig.describe()`:<br>• strategy id and decision version;<br>• all `DecisionParameters` (TC1–TC6 configuration);<br>• read-only `RISK_POLICY` and risk-engine version (Phase 4 risk and target policy);<br>• instrument scale;<br>• costs;<br>• entry, intrabar and holding rules;<br>• label |
| `experiment.config_fingerprint` | The existing configuration SHA-256 |
| `period` | Start, end, warm-up candles (660), first readable, first decision and last readable candle times, whether the input reaches the period end, censor reason |
| `data.source_file_sha256` | SHA-256 of the exact dataset file bytes |
| `data.readable_slice_fingerprint` | SHA-256 of exactly the candles the run may read |
| `data.provenance`, `data.timestamps` | From the dataset's `metadata`: source, broker, server; source time zone, conversion method, `convention_status` |
| `validation` | Supported timeframes, required keys, window, "never repair", "gaps reported, never filled" |
| `implementation` | `REPLAY_VERSION` and a **code fingerprint**: SHA-256 over `replay/*.py`, `analysis/*.py` (T0–T6, TC1–TC6, the structural-target contract), `risk_engine.py` (Phase 4) and `cost_evidence.py`, line endings normalised. **Since 2026-11-21 it also covers `replay_registry.py` and `scripts/run_replay.py`** (see the update below) |
| `costs` | `complete` and the list of unknown components |
| `coverage_complete`, `labels` | Whether the data cover the whole period; `gross_only_cost_incomplete`; `COVERAGE_INCOMPLETE_not_a_baseline` when applicable |

**Code:**
- `src/johanna/replay/identity.py` (pure): identity, `experiment_id`, `RegisteredRun`, `ProtectedPeriodError`, `check_authorisation`.
- `src/johanna/replay_registry.py` (file I/O; outside the pure package): `identity_for`, `register`, `load_registration`, `claim_run`, `record_result`, `implementation_fingerprint`, `inside_protected_data`.
- `scripts/run_replay.py`: `--role`, `--registry`, `--register`, `--supersedes/--reason`.

## 2. Protection rules (all fail closed)

1. **Run-time guard.** `run_replay` refuses any run with a decision inside the frozen out-of-sample window [2023-09-01, 2026-11-01) unless it receives a claimed `RegisteredRun` that matches this run exactly. It checks:
   - the id against the identity;
   - the role;
   - the configuration;
   - the readable-slice fingerprint;
   - the period plan.

   It raises `ProtectedPeriodError` **before** any evaluation. Exploratory runs that stray into the window are refused too.
2. **Immutable registration.**
   - Files are created exclusively (`open(..., "x")`) and never overwritten.
   - Every load verifies the format and version, an integrity SHA-256 over the content, `experiment_id` against the identity, and the file name.
3. **Distinct identities.**
   - Any change of settings, data, provenance, timestamp metadata, period plan or code gives a new `experiment_id`.
   - Registering it for a combination and role that already has one requires `supersedes=(current id, reason)`. The superseded registration stays on disk.
   - A superseded experiment can no longer run.
4. **Single run.** Claiming an out-of-sample experiment creates `<prefix>.run-claim.json` exclusively. A second claim raises `DuplicateRunError`, including after a crash between the claim and the run.
5. **Exact match at claim time.** `claim_run` recomputes the identity from the actual dataset file and the current code. Any difference is refused, naming the differing fields (e.g. `experiment.config.costs.spread`, `data.source_file_sha256`, `implementation.code_fingerprint`).
6. **Prerequisites.**
   - Out-of-sample registration requires timestamp metadata with `convention_status: "established"`.
   - Each role must use its frozen protocol period.
   - The data must contain at least one decision inside the period.
7. **Location.**
   - Registries, datasets and outputs inside the project `data/` directory are refused, by a lexical check before any filesystem access.
   - The registry directory must already exist; nothing is created implicitly.
8. **Result record.** `record_result` writes an immutable `<prefix>.result.json` holding the SHA-256 of the full result and its labels.

**No bypass:** there is no override flag. The only way to change a registered experiment is an explicit, recorded supersession.

## 3. Tests (`tests/test_replay_registration.py`, 16 tests)

| Required case | Test |
|---|---|
| Matching fingerprints | `test_identity_is_complete_and_deterministic`; `test_registered_run_end_to_end_and_duplicate_refused` (register, claim, run, result record) |
| Changed settings | `test_changed_settings_need_their_own_registration`; run-time guard in `test_out_of_sample_decisions_need_a_matching_registered_run` |
| Changed dataset hash | `test_changed_dataset_hash_is_refused` (file edit); guard on changed data in the run-time test |
| Changed implementation fingerprint | `test_changed_implementation_fingerprint_is_refused`; `test_implementation_fingerprint_covers_strategy_and_risk_sources` |
| Duplicate out-of-sample execution | `test_registered_run_end_to_end_and_duplicate_refused`; the script test (second run: exit 3) |
| Missing or malformed registration | `test_missing_and_malformed_registrations_fail_closed` |
| Tampered registration | `test_tampered_registrations_are_detected` (integrity failure; hand-resealed identity gives an id mismatch) |
| Combinations independent | `test_combinations_register_independently` |
| Other | Immutability and explicit supersession; established timestamps required; roles bound to protocol periods; development repeatable; registry in `data/` refused; script end-to-end (unregistered refused, register, one run, second run refused, exploratory overlap refused, protocol dates fixed) |

The "out-of-sample runs" in these tests use synthetic candles in temporary directories. They exercise the guard; no real out-of-sample data exists or was used.

## 4. Results

| Suite | Python 3.13 | Python 3.11 |
|---|---|---|
| `test_replay_registration.py` | 16 passed | 16 passed |

## 5. Limitations

- **Unkeyed integrity:** the hash detects accidental edits and naive tampering, but not someone who recomputes it. HMAC would need a key, and keys are deliberately not touched.
- **Python-level forgery:** a person can construct a `RegisteredRun` in their own Python process. The guard prevents accidental or procedural misuse, not deliberate fraud. The registry's claim and result records are the audit trail.
- **Local files:** the registry is not replicated or backed up automatically. Keep it with the reports, outside `data/`, and archive it together with the results.
- **Supersession is allowed, with a record, only before the out-of-sample claim.** Reports must list every registration and claim for a combination, so a superseded run cannot be hidden. Since 2026-11-21 a **claimed** out-of-sample registration can no longer be superseded through the ordinary flow (see the update below).
- **The 5% unexplained-gap flag** is a protocol reporting rule. It is not computed by the replay yet; it needs gap-caused R1 attribution in the baseline report.
- **Earlier fingerprints are superseded.** The pre-registered configuration fingerprints in the protocol (§5, computed with `REPLAY_VERSION` 1) no longer apply. The identity is fixed at registration, once the real dataset exists.

## 6. Validation summary (all categories)

See the final section of `JOHANNA_EXNESS_HISTORICAL_DATA_GUIDE.md` (§9), which records every suite run for this task.

## Update 2026-11-21: replay safeguards (B-1, B-3, Q-3 to Q-5)

These were implemented after the independent boundary audit of the EURUSDc H1 baseline (`C:\Users\thato\JohannaResearch\history\reports\EURUSDc_H1_baseline_v1_independent_boundary_audit.md`). No real registration was created and no real replay was run. All tests use synthetic data and a per-test isolated registry.

**1. Exact broker symbol for every role (B-1).**
- `scripts/run_replay.py` requires `--broker-symbol` for exploratory, development and out-of-sample runs and for registration.
- `replay_registry.dataset_instrument` checks it against the dataset's `metadata.instrument.broker_symbol` (exact, case-sensitive) and its `price_family` against `--symbol`.
- Missing, malformed or inconsistent instrument metadata is refused, and so is a bare candle list.
- The symbol is never inferred, defaulted or overridden: `EURUSDc` ≠ `EURUSD` ≠ `EURUSDm` ≠ `eurusdc`.

**2. Development runs need a matching registration (B-1).**
- `--role development` recomputes the identity from the actual dataset, configuration and code (`identity_for`) and requires `claim_run` to find an equal, current registration.
- For a repeatable run no claim file is written.
- Stale registrations (other code fingerprint, costs or settings), superseded registrations and modified datasets are refused, naming the differing fields.
- The result's `authorisation` field carries the development `experiment_id`.

**3. One canonical registry (B-3, C1).**
- `replay_registry.CANONICAL_REGISTRY` = `<home>\JohannaResearch\replay_registry` (on this machine `C:\Users\thato\JohannaResearch\replay_registry`), outside the project and `data/`.
- `register`, `claim_run` and `record_result` refuse any other directory, so a fresh directory can no longer hold a second registration or claim.
- The CLI's `--registry` option is refused (exit 2).
- The directory is **never created by code**. It does not exist yet; creating it is part of a future, separately approved registration step.
- Tests redirect the location in-process only, through an autouse fixture in `tests/conftest.py` that gives every test its own absent temporary location. The command line has no override, and no environment variable is read.

**4. A claimed out-of-sample run is final (Q-3, C2).**
- Once any out-of-sample run of a combination (exact broker symbol + timeframe) is claimed, `register` refuses every further out-of-sample registration, new or superseding, whatever the data, settings or code.
- `claim_run` refuses any further claim (`DuplicateRunError`).
- Before the claim, supersession with a recorded reason is still possible.
- `register` now also refuses an identity whose `run_policy` does not match its role, or whose `identity_version` is not the current one.
- **No administrative override exists in code.** A genuine exception would need a deliberate code change approved by you. That change would alter the implementation fingerprint, and therefore every identity, and must be recorded with its reason in the baseline report. It cannot be reached through ordinary CLI arguments.

**5. Exploratory runs exclude out-of-sample data (Q-4, C3).** See `JOHANNA_REPLAY_PERIOD_BOUNDARY_REPORT.md` §Update 2026-11-21: an unauthorised run may not read any candle closing after 2023-09-01T00:00Z.

**6. Implementation fingerprint scope (Q-5, C4).** `replay_registry.implementation_fingerprint()` hashes, with line endings normalised and in a deterministic order:

| Covered | Why |
|---|---|
| `src/johanna/replay/*.py` (`__init__`, `assessment`, `config`, `dataset`, `identity`, `metrics`, `periods`, `runner`, `simulation`) | Dataset validation, period planning, the out-of-sample guard, identity construction, simulation, metrics and result production |
| `src/johanna/analysis/*.py` | T0–T6 and TC1–TC6 decisions, including the structural-target contract (`targets.py`) |
| `src/johanna/risk_engine.py` | Phase 4 construction and `RISK_POLICY` |
| `src/johanna/cost_evidence.py` | Rollover schedule used for net results |
| `src/johanna/replay_registry.py` (new) | Dataset loader, registration, claims, canonical registry, out-of-sample lock |
| `scripts/run_replay.py` (new) | Role, symbol and registration enforcement on the command line |

- Not circular: source files are hashed, and no source file stores a hash.
- A missing script source fails closed.
- `IDENTITY_VERSION` is now **3**.

**Limits:**
- Not covered: the Python interpreter and third-party libraries, the converter (`history_conversion.py` and `history_exports.py`; the dataset hash covers its output), `tests/`, and documentation.
- The fingerprint is unkeyed and says nothing about who changed a file.
- Protection remains **procedural and code-level**. Deleting or editing registry files, constructing `RegisteredRun` objects, or patching module attributes in a Python process is not prevented.

**Tests:**
- `tests/test_replay_enforcement.py` (new): symbol identity for all roles, development registration, exploratory bypass attempts, the canonical registry, the claimed out-of-sample lock, missing identity fields, distinct roles, fingerprint coverage and change detection.
- `tests/test_replay_registration.py`: moved onto the isolated canonical registry; the script test now runs in-process.
- Results: `EURUSDc_H1_baseline_v1_c2_test_results.md` in the history reports directory.
