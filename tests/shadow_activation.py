"""Test-only helper for the shadow scheduler activation lock (roadmap RD-12).

The application always builds ``ShadowEvaluationService`` with activation locked, and no
configuration, preference or API route can unlock it. Tests that exercise the *built* scheduler
capability (windows, dedup, recovery, the background thread) simulate a future, separately
approved activation with this helper. Production code never imports it.
"""

from __future__ import annotations

from typing import Any


def authorised(service: Any) -> Any:
    """Return ``service`` with activation simulated as authorised (tests only)."""
    service._activation_authorised = True
    return service
