"""Run ``scripts/run_replay.py`` in-process (tests only).

The command line has no registry option; the canonical registry is redirected to an isolated
temporary location for every test by ``tests/conftest.py``. Running the script's ``main`` in
the test process keeps that redirection in force (a subprocess would not inherit it).
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
from pathlib import Path
from types import SimpleNamespace

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "run_replay.py"


def run_cli(*args) -> SimpleNamespace:
    spec = importlib.util.spec_from_file_location("run_replay_cli", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = module.main([str(a) for a in args])
        except SystemExit as exc:  # argparse errors
            code = exc.code
    return SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())
