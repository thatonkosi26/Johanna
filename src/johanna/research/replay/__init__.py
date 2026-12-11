"""Offline historical replay framework (trend continuation first). See
``docs/JOHANNA_HISTORICAL_REPLAY_FRAMEWORK.md``. Pure, deterministic, no I/O: candles are
passed in explicitly; nothing reads the production ``data/`` directory, MT5 or the journal."""

from johanna.research.replay.config import (
    DEFAULT_INSTRUMENTS,
    FROZEN_PROTOCOL,
    CostAssumptions,
    ExperimentConfig,
    InstrumentAssumptions,
    SimulationAssumptions,
)
from johanna.research.replay.dataset import DatasetError, validate_candles
from johanna.research.replay.identity import ProtectedPeriodError, RegisteredRun
from johanna.research.replay.metrics import aggregate
from johanna.research.replay.periods import plan_period
from johanna.research.replay.runner import run_replay

__all__ = [
    "DEFAULT_INSTRUMENTS",
    "FROZEN_PROTOCOL",
    "CostAssumptions",
    "DatasetError",
    "ExperimentConfig",
    "InstrumentAssumptions",
    "ProtectedPeriodError",
    "RegisteredRun",
    "SimulationAssumptions",
    "aggregate",
    "plan_period",
    "run_replay",
    "validate_candles",
]
