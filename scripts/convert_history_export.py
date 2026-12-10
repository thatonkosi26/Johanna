r"""Controlled conversion of one approved MT5 H1 export into an immutable replay dataset.

    python scripts/convert_history_export.py ^
        --file C:\Users\<you>\Downloads\Johanna\EURUSDc_H1_201601030000_202611202100.csv ^
        --rules C:\Users\<you>\JohannaResearch\history\rules\EURUSDc_H1_baseline_v1.rules.json ^
        --out-root C:\Users\<you>\JohannaResearch\history\converted\EURUSDc

Reads the export and the approved rules file; writes a new versioned directory under
``--out-root`` (created exclusively, files read-only) and a validation report next to it. The
export is never modified. Any path inside the project's ``data/`` directory is refused before
it is touched. The protocol is always the frozen protocol. No replay is run and nothing is
registered. Exit codes: 0 converted and verified, 2 refused path, 3 blocked by the rules,
4 written but verification failed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from johanna.persistence.replay_registry import inside_protected_data
from johanna.research.history_conversion import (
    ApprovedRules,
    ConversionBlocked,
    code_fingerprint,
    convert,
    verify_output,
    write_output,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Controlled MT5 export conversion")
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--rules", required=True, type=Path)
    parser.add_argument("--out-root", required=True, type=Path)
    args = parser.parse_args(argv)
    for path in (args.file, args.rules, args.out_root):
        if inside_protected_data(path):
            print(f"refused: {path} is inside the protected data directory", file=sys.stderr)
            return 2
    raw = args.file.read_bytes()
    stat = args.file.stat()
    mtime = datetime.fromtimestamp(stat.st_mtime, UTC).isoformat().replace("+00:00", "Z")
    rules_bytes = args.rules.read_bytes()
    rules = ApprovedRules.from_mapping(json.loads(rules_bytes.decode("utf-8")))
    rules_sha = hashlib.sha256(rules_bytes).hexdigest()
    fingerprint = code_fingerprint()
    common = {
        "file_name": args.file.name,
        "source_mtime_utc": mtime,
        "rules": rules,
        "code_fingerprint": fingerprint,
        "rules_sha256": rules_sha,
    }
    try:
        result = convert(raw, **common)
        target = write_output(args.out_root, result, rules.broker_symbol)
    except ConversionBlocked as exc:
        print("BLOCKED:\n  " + "\n  ".join(exc.problems), file=sys.stderr)
        return 3
    report = verify_output(target, raw, **common)
    after = args.file.stat()
    report["source_unchanged"] = (
        hashlib.sha256(args.file.read_bytes()).hexdigest() == rules.source_sha256
        and after.st_size == stat.st_size
        and after.st_mtime_ns == stat.st_mtime_ns
    )
    report["passed"] = report["passed"] and report["source_unchanged"]
    report["summary"] = result.summary
    report["output_directory"] = str(target)
    out = args.out_root / f"{target.name}.validation.json"
    with out.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n")
    print(
        json.dumps(
            {
                "output": str(target),
                "validation": str(out),
                "passed": report["passed"],
                "dataset_sha256": result.manifest["dataset_sha256"],
            },
            indent=2,
        )
    )
    return 0 if report["passed"] else 4


if __name__ == "__main__":
    raise SystemExit(main())
