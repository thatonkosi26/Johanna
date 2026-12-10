"""A-1 design-system rules (2026-12-09), checked statically over the shipped stylesheets.

1. Colour literals live only in tokens.css (every other sheet uses tokens).
2. No text is smaller than 12px.
3. Every var(--token) used is defined.
4. Body and secondary text tokens reach WCAG AA (4.5:1) on every surface token.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

STYLES = Path(__file__).resolve().parents[1] / "src" / "johanna" / "web" / "styles"
SHEETS = sorted(p for p in STYLES.glob("*.css"))
TOKENS = (STYLES / "tokens.css").read_text(encoding="utf-8")
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")


def _strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def _defined() -> dict[str, str]:
    return dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", _strip_comments(TOKENS)))


def test_stylesheets_exist() -> None:
    names = {p.stem for p in SHEETS}
    assert {"tokens", "base", "pages", "components", "shell", "public", "workspace"} <= names


@pytest.mark.parametrize(
    "sheet", [p for p in SHEETS if p.name != "tokens.css"], ids=lambda p: p.name
)
def test_no_colour_literals_outside_tokens(sheet: Path) -> None:
    hits = [
        (n, line.strip())
        for n, line in enumerate(_strip_comments(sheet.read_text(encoding="utf-8")).splitlines(), 1)
        if COLOUR.search(line)
    ]
    assert hits == [], hits[:5]


@pytest.mark.parametrize("sheet", SHEETS, ids=lambda p: p.name)
def test_no_text_smaller_than_12px(sheet: Path) -> None:
    text = _strip_comments(sheet.read_text(encoding="utf-8"))
    sizes = [float(v) for v in re.findall(r"font-size:\s*([0-9.]+)px", text)]
    sizes += [float(v) for v in re.findall(r"--fs-[a-z0-9-]+:\s*([0-9.]+)px", text)]
    assert all(size >= 12 for size in sizes), sorted(s for s in sizes if s < 12)
    rems = [float(v) for v in re.findall(r"font-size:\s*([0-9.]+)r?em", text)]
    assert all(r >= 0.75 for r in rems), rems  # 0.75rem = 12px at the 16px root


def test_every_token_used_is_defined() -> None:
    defined = set(_defined())
    for sheet in SHEETS:
        text = _strip_comments(sheet.read_text(encoding="utf-8"))
        local = set(re.findall(r"(--[a-z0-9-]+)\s*:", text))
        used = set(re.findall(r"var\((--[a-z0-9-]+)", text))
        assert used <= defined | local, (sheet.name, sorted(used - defined - local))


def _luminance(hex_: str) -> float:
    h = hex_.lstrip("#")
    channels = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("text_token", ["--text", "--muted", "--dim"])
def test_text_tokens_reach_aa_on_every_surface(text_token: str) -> None:
    tokens = _defined()
    surfaces = ["--bg", "--surface-1", "--panel", "--surface-3", "--surface-4"]
    for surface in surfaces:
        ratio = _contrast(tokens[text_token].strip(), tokens[surface].strip())
        assert ratio >= 4.5, (text_token, surface, round(ratio, 2))
