r"""Inspect one user-supplied MT5 bar export (read-only; writes only the report).

    python scripts/inspect_history_export.py --file C:\exports\EURUSDc_H1.csv \
        --symbol EURUSDc --timeframe H1 --source-timezone UTC --server-label "Exness-MT5Real" \
        --out C:\exports\reports\EURUSDc_H1.inspection.json

    # H4/D1: timestamps are established only through the H1 report of the same server
    python scripts/inspect_history_export.py --file ...\EURUSDc_D1.csv --symbol EURUSDc \
        --timeframe D1 --source-timezone UTC --server-label "Exness-MT5Real" \
        --h1-evidence C:\exports\reports\EURUSDc_H1.inspection.json

``--symbol`` is the broker's exact symbol (``EURUSDc`` stays ``EURUSDc``; it is never mapped
to ``EURUSD``).

Without ``--source-timezone`` the timestamps are reported UNKNOWN (never assumed UTC). The
export is never modified, converted or imported, and any path inside the project's ``data/``
directory is refused before it is touched. Exit codes: 0 ready for a later conversion,
3 confirmation required, 4 rejected/inconsistent/incompatible, 5 insufficient history,
2 refused.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from johanna.persistence.replay_registry import inside_protected_data
from johanna.research.history_exports import EXIT_CODES, inspect_export


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")  # MT5 may write UTF-16 with a byte-order mark
    return raw.decode("utf-8-sig")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only MT5 bar export inspection")
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--symbol", required=True, help="exact broker symbol, e.g. EURUSDc")
    parser.add_argument("--timeframe", required=True)
    parser.add_argument("--source-timezone", help="IANA zone of the trade-server clock")
    parser.add_argument("--server-shift-hours", type=int, default=0)
    parser.add_argument("--server-label", help="trade server name, e.g. as shown in MT5")
    parser.add_argument("--h1-evidence", type=Path, help="established H1 report (H4/D1)")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    for path in (args.file, args.out, args.h1_evidence):
        if path is not None and inside_protected_data(path):
            print(f"refused: {path} is inside the protected data directory", file=sys.stderr)
            return 2
    if args.out is not None and args.out.resolve() == args.file.resolve():
        print("refused: the report would overwrite the export", file=sys.stderr)
        return 2
    raw = args.file.read_bytes()
    evidence = (
        json.loads(args.h1_evidence.read_text(encoding="utf-8")) if args.h1_evidence else None
    )
    try:
        report = inspect_export(
            _decode(raw),
            symbol=args.symbol,
            timeframe=args.timeframe,
            source_timezone=args.source_timezone,
            server_shift_hours=args.server_shift_hours,
            server_label=args.server_label,
            filename=args.file.name,
            file_sha256="sha256:" + hashlib.sha256(raw).hexdigest(),
            h1_evidence=evidence,
        )
    except (ValueError, UnicodeDecodeError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 4
    text = json.dumps(report, indent=2, allow_nan=False)
    if args.out is None:
        print(text)
    else:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(f"verdict: {report['verdict']}", file=sys.stderr)
    return EXIT_CODES[report["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
