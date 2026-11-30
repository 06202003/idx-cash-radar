"""Workspace path configuration for idx-trading-os."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OSPaths:
    """Resolved paths to sibling repositories and local OS state."""

    os_root: Path
    workspace_root: Path
    cash_radar_db: Path
    alert_bot_root: Path
    ohlcv_cache_dir: Path
    ohlcv_snapshot_dir: Path
    memory_db: Path


def get_default_paths() -> OSPaths:
    """Returns default paths anchored to the idx-trading-os repository location."""
    os_root = Path(__file__).resolve().parent.parent
    workspace_root = os_root.parent
    alert_bot_root = workspace_root / "idx-alert-bot"
    return OSPaths(
        os_root=os_root,
        workspace_root=workspace_root,
        cash_radar_db=workspace_root / "idx-cash-radar" / "idx_cash_radar.db",
        alert_bot_root=alert_bot_root,
        ohlcv_cache_dir=alert_bot_root / "experiments" / "cache",
        ohlcv_snapshot_dir=alert_bot_root / "data_snapshot",
        memory_db=os_root / "data" / "trade_memory.db",
    )
