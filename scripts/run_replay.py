"""Run or register one offline replay over an explicitly supplied candle file.

    # exploratory (development-period data only; any read of out-of-sample candles is refused)
    python scripts/run_replay.py --candles F --symbol EURUSD --broker-symbol EURUSDc \
        --timeframe H1 --start 2021-01-04T00:00:00Z --end 2021-06-01T00:00:00Z

    # register an experiment in the canonical registry (no replay is run)
    python scripts/run_replay.py --candles F --symbol EURUSD --broker-symbol EURUSDc \
        --timeframe H1 --role development --register

    # a registered development run (repeatable) / the single out-of-sample run
    python scripts/run_replay.py --candles F --symbol EURUSD --broker-symbol EURUSDc \
        --timeframe H1 --role development --out result.json

The dataset file must be ``{"metadata": {"instrument": {...}, ...}, "candles": [...]}``: for
**every** role the exact broker symbol given with ``--broker-symbol`` must equal the dataset's
``metadata.instrument.broker_symbol`` (case-sensitive) and its price family ``--symbol``; it is
never inferred, defaulted or overridden. ``--role development|out_of_sample`` fixes the period to
the frozen protocol (``--start/--end`` refused) and requires a matching registration in the
canonical registry (``johanna.replay_registry.CANONICAL_REGISTRY``): the identity is recomputed
from the actual dataset, configuration and code and must equal a current registration exactly.
There is no ``--registry`` option. Exploratory runs need no registration but may not read any
candle closing after the out-of-sample start (``johanna.replay.runner``).

Safety: reads only the given dataset and the canonical registry and writes only ``--out`` and
registry records. Any path inside the project's ``data/`` directory is refused before it is
touched. No MT5, no journal, no network, no backend. Costs default to unknown (gross-only).
Exit codes: 0 done, 2 refused arguments, 3 refused by identity, registration or the guard.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from johanna.persistence.replay_registry import (
    RegistrationError,
    canonical_registry,
    claim_run,
    dataset_instrument,
    identity_for,
    inside_protected_data,
    load_dataset,
    record_result,
    register,
)
from johanna.research.replay import (
    FROZEN_PROTOCOL,
    CostAssumptions,
    ExperimentConfig,
    ProtectedPeriodError,
    SimulationAssumptions,
    run_replay,
)
from johanna.research.replay.config import DEFAULT_INSTRUMENTS
from johanna.research.replay.identity import experiment_id


def protected(path: Path) -> bool:
    return inside_protected_data(path)


def _label(args: argparse.Namespace) -> str:
    """The baseline keeps its registered label; a variant says what it changes."""
    if args.role == "exploratory":
        return ""
    changes = []
    if args.entry != "next_candle_open":
        changes.append(f"{args.entry} expiry {args.limit_expiry}")
    if args.min_stop_atr is not None:
        changes.append(f"min stop {args.min_stop_atr:g} ATR14")
    if not changes:
        return f"TC-I2 baseline {args.role}"
    return f"TC-I2 variant {args.role}: " + ", ".join(changes)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline Johanna replay (synthetic or approved)")
    parser.add_argument("--candles", required=True, type=Path)
    parser.add_argument("--symbol", required=True, help="price family, e.g. EURUSD")
    parser.add_argument("--broker-symbol", help="exact broker symbol, e.g. EURUSDc")
    parser.add_argument("--timeframe", required=True)
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument(
        "--role", choices=("exploratory", "development", "out_of_sample"), default="exploratory"
    )
    parser.add_argument("--registry", help=argparse.SUPPRESS)  # refused: location is fixed
    parser.add_argument("--register", action="store_true", help="register only; no replay")
    parser.add_argument("--supersedes", help="experiment id of the registration replaced")
    parser.add_argument("--reason", help="why the superseded registration is replaced")
    parser.add_argument("--spread", type=float)
    parser.add_argument("--commission", type=float, help="round trip, price units")
    parser.add_argument("--slippage", type=float, help="per side, price units")
    parser.add_argument("--swap", type=float, help="per rollover unit, price units")
    parser.add_argument("--triple-swap-weekday", type=int)
    parser.add_argument("--max-holding", type=int)
    parser.add_argument(
        "--entry",
        choices=("next_candle_open", "limit_at_min_reward_risk"),
        default="next_candle_open",
        help="limit_at_min_reward_risk: pre-registered 2:1 limit-entry variant",
    )
    parser.add_argument("--limit-expiry", type=int, help="limit entry: candles the order waits")
    parser.add_argument("--min-stop-atr", type=float, help="minimum stop distance x ATR14")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.registry is not None:
        print(
            "refused: --registry is not accepted; registrations and claims live only in the "
            f"canonical registry {canonical_registry()}",
            file=sys.stderr,
        )
        return 2
    for path in (args.candles, args.out):
        if path is not None and protected(path):
            print(f"refused: {path} is inside the protected data directory", file=sys.stderr)
            return 2
    start, end = args.start, args.end
    if args.role != "exploratory":
        if start or end:
            print("refused: --start/--end are fixed by the protocol for this role", file=sys.stderr)
            return 2
        start, end = FROZEN_PROTOCOL.period(args.role)
    if not args.broker_symbol:
        print(
            "refused: --broker-symbol (the exact broker symbol, e.g. EURUSDc) is required for "
            "every role",
            file=sys.stderr,
        )
        return 2
    if args.register and args.role == "exploratory":
        print("refused: only development or out_of_sample experiments register", file=sys.stderr)
        return 2
    if args.symbol not in DEFAULT_INSTRUMENTS or not args.broker_symbol.startswith(args.symbol):
        print("refused: --broker-symbol must belong to the --symbol family", file=sys.stderr)
        return 2
    # the family's price-scale assumption, labelled with the exact broker symbol
    instrument = replace(DEFAULT_INSTRUMENTS[args.symbol], broker_symbol=args.broker_symbol)
    config = ExperimentConfig(
        symbol=args.symbol,
        timeframe=args.timeframe,
        instrument=instrument,
        start_utc=start,
        end_utc=end,
        label=_label(args),
        costs=CostAssumptions(
            spread=args.spread,
            commission_round_trip=args.commission,
            slippage_per_side=args.slippage,
            swap_per_rollover=args.swap,
            triple_swap_weekday=args.triple_swap_weekday,
            source="command-line experiment assumption (not production evidence)",
        ),
        simulation=SimulationAssumptions(
            max_holding_candles=args.max_holding,
            entry=args.entry,
            entry_expiry_candles=args.limit_expiry,
            min_stop_atr=args.min_stop_atr,
        ),
    )
    registry = canonical_registry()
    try:
        dataset_instrument(args.candles, config)  # exact symbol identity, every role
        if args.register:
            identity, _ = identity_for(args.candles, config, args.role)
            supersedes = (args.supersedes, args.reason or "") if args.supersedes else None
            path = register(registry, identity, supersedes=supersedes)
            print(json.dumps({"registered": str(path), "experiment_id": experiment_id(identity)}))
            return 0
        run = None
        if args.role in ("development", "out_of_sample"):
            # identity recomputed from the actual dataset, configuration and code; it must equal
            # a current registration (out-of-sample: the single claim is written here)
            identity, candles = identity_for(args.candles, config, args.role)
            run = claim_run(registry, identity)
        else:
            candles, _ = load_dataset(args.candles)
        result = run_replay(candles, config, authorisation=run)
        if args.role == "out_of_sample":
            record_result(registry, run, result)
    except (RegistrationError, ProtectedPeriodError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 3
    text = json.dumps(result, indent=2, allow_nan=False)
    if args.out is None:
        print(text)
    else:
        args.out.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
