"""Capture the UI review set against a temporary fake MT5 test fixture."""

from __future__ import annotations

import base64
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))
from browser_harness import Browser
from risk_fixtures import make_fake
from test_browser_smoke import _serve

OUTPUT = Path("artifacts/ui-redesign-complete-review")
DESKTOP = [
    ("overview", "desktop-overview"),
    ("charts", "desktop-market-analysis-chart"),
    ("markets", "desktop-market-analysis-watchlist"),
    ("risk", "desktop-opportunities-candidate"),
    ("signals", "desktop-opportunities-decision-log"),
    ("positions", "desktop-positions"),
    ("history", "desktop-trade-history"),
    ("strategies", "desktop-strategies"),
    ("analytics", "desktop-performance"),
    ("configuration", "desktop-trading-profile"),
    ("config-risk", "desktop-risk-management"),
    ("config-sessions", "desktop-trading-sessions"),
    ("config-management", "desktop-trade-management"),
    ("config-restrictions", "desktop-restrictions-preferences"),
    ("control", "desktop-system-safeguards"),
    ("evidence", "desktop-costs-evidence"),
    ("settings", "desktop-workstation-preferences"),
]
MOBILE = [
    ("overview", "mobile-overview"),
    ("charts", "mobile-market-analysis"),
    ("risk", "mobile-current-candidate"),
    ("config-sessions", "mobile-trading-sessions"),
]
ROUTES = [page for page, _ in DESKTOP]
VIEWPORTS = (
    (1920, 1080, False),
    (1600, 1000, False),
    (1366, 900, False),
    (1024, 900, False),
    (768, 900, False),
    (390, 844, True),
    (360, 800, True),
)


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="johanna-review-data-") as data_dir:
        with _serve(Path(data_dir), fake=make_fake()) as (url, _app):
            browser = Browser(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
            browser.set_viewport(1600, 1000)
            browser.send("DOM.enable")
            browser.send("CSS.enable")
            frame_id = browser.send("Page.getFrameTree")["frameTree"]["frame"]["id"]
            stylesheet_id = browser.send("CSS.createStyleSheet", frameId=frame_id)["styleSheetId"]
            browser.send(
                "CSS.setStyleSheetText",
                styleSheetId=stylesheet_id,
                text="""
                .review-fixture-banner {
                  position: fixed; z-index: 2147483647; right: 14px; bottom: 12px;
                  padding: 7px 10px; border: 1px solid #e6b85e; border-radius: 5px;
                  color: #fff2cf; background: #302713;
                  font: 600 10px/1.3 Inter,Segoe UI,sans-serif; letter-spacing: .035em;
                  box-shadow: 0 3px 14px #0008;
                }
                """,
            )

            def add_fixture_label() -> None:
                browser.evaluate(
                    """(() => {
                    if (document.querySelector('.review-fixture-banner')) return;
                    const label = document.createElement('div');
                    label.className = 'review-fixture-banner';
                    label.textContent = 'TEST FIXTURE · FAKE MT5 · SYNTHETIC DATA · ' +
                      'TEMPORARY STORAGE';
                    document.body.appendChild(label);
                    })()"""
                )

            def capture(name: str) -> None:
                add_fixture_label()
                result = browser.send(
                    "Page.captureScreenshot",
                    format="png",
                    fromSurface=True,
                    captureBeyondViewport=True,
                )
                (OUTPUT / f"{name}.png").write_bytes(base64.b64decode(result["data"]))
                print(f"Captured {name}.png")

            def visit_public(route: str, name: str, selector: str) -> None:
                browser.open(f"{url}#{route}" if route else url)
                browser.wait_for(f"document.querySelector('{selector}') !== null", 20)
                time.sleep(0.25)
                capture(name)

            def visit(route: str, name: str) -> None:
                browser.set_viewport(1600, 1000)
                browser.open(f"{url}#{route}")
                browser.wait_for("document.querySelector('.page-heading h1') !== null", 30)
                browser.wait_for("!document.querySelector('.loading-screen')", 30)
                if route in ("charts", "overview", "strategies"):
                    try:
                        browser.wait_for("!!window.state?.bars", 18)
                    except AssertionError:
                        pass
                time.sleep(0.35)
                capture(name)

            try:
                browser.set_viewport(1600, 1000)
                visit_public("", "desktop-public-landing", ".landing-page")
                visit_public("signin", "desktop-sign-in", "#signin-form")
                visit_public("signup", "desktop-sign-up", "#signup-form")
                browser.set_viewport(390, 844, mobile=True)
                visit_public("", "mobile-public-landing", ".landing-page")

                # Dashboard captures use the temporary frontend demonstration credential.
                browser.set_viewport(1600, 1000)
                browser.open(f"{url}#signin")
                browser.evaluate(
                    "document.querySelector('[name=\"username\"]').value = 'johanna@admin.com';"
                    "document.querySelector('[name=\"password\"]').value = '@Thato2607#';"
                    "document.querySelector('#signin-form').requestSubmit();"
                )
                browser.wait_for("location.hash === '#overview'", 20)
                for route, name in DESKTOP:
                    visit(route, name)
                visit("overview", "desktop-overview-expanded-sidebar")
                browser.click("#nav-collapse")
                time.sleep(0.2)
                capture("desktop-overview-collapsed-sidebar")

                for route, name in MOBILE:
                    browser.set_viewport(390, 844, mobile=True)
                    browser.open(f"{url}#{route}")
                    browser.wait_for("document.querySelector('.page-heading h1') !== null", 30)
                    browser.wait_for("!document.querySelector('.loading-screen')", 30)
                    time.sleep(0.25)
                    capture(name)
                browser.open(f"{url}#overview")
                browser.wait_for("document.querySelector('.page-heading h1') !== null", 30)
                browser.click("#mobile-menu")
                time.sleep(0.2)
                capture("mobile-navigation-drawer")

                overflow: list[dict[str, int | str]] = []
                for route in ROUTES:
                    browser.set_viewport(1600, 1000)
                    browser.open(f"{url}#{route}")
                    browser.wait_for("document.querySelector('.page-heading h1') !== null", 30)
                    for width, height, is_mobile in VIEWPORTS:
                        browser.set_viewport(width, height, mobile=is_mobile)
                        amount = browser.evaluate(
                            "document.documentElement.scrollWidth - innerWidth"
                        )
                        if amount > 0:
                            overflow.append({"route": route, "viewport": width, "overflow": amount})
                (OUTPUT / "responsive-overflow.json").write_text(
                    json.dumps(overflow, indent=2), encoding="utf-8"
                )
                print(f"Responsive overflow findings: {json.dumps(overflow)}")
            finally:
                browser.close()


if __name__ == "__main__":
    main()
