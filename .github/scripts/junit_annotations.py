"""Turn pytest JUnit failures into GitHub annotations (CI only; standard library only).

Annotations are visible on the check run without downloading the log, so a failing test can
be identified from the run page or the public API. Prints at most 40 failures.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET


def _clean(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")


def _prop(text: str) -> str:
    return _clean(text).replace(":", "%3A").replace(",", "%2C")


def main(path: str) -> int:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        print(f"::error title=pytest report unreadable::{exc}")
        return 0
    shown = 0
    for case in root.iter("testcase"):
        for kind in ("failure", "error"):
            node = case.find(kind)
            if node is None:
                continue
            name = f"{case.get('classname', '')}::{case.get('name', '')}"
            detail = (node.get("message") or "") + "\n" + (node.text or "")[-1500:]
            print(f"::error title={_prop(kind + ' ' + name)}::{_clean(detail.strip())}")
            shown += 1
            if shown >= 40:
                return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
