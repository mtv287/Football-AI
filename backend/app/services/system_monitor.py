"""CPU / RAM monitoring via psutil."""

from __future__ import annotations

import os
from dataclasses import dataclass

import psutil

MB = 1024 * 1024


@dataclass(frozen=True)
class SystemStats:
    cpu_percent: float
    cpu_logical_cores: int
    ram_total_mb: int
    ram_used_mb: int
    ram_available_mb: int
    ram_percent: float
    process_rss_mb: float


def read_system_stats() -> SystemStats:
    """Non-blocking snapshot. ``cpu_percent`` is measured since the previous call."""
    vm = psutil.virtual_memory()
    rss = psutil.Process(os.getpid()).memory_info().rss
    return SystemStats(
        cpu_percent=float(psutil.cpu_percent(interval=None)),
        cpu_logical_cores=psutil.cpu_count(logical=True) or 1,
        ram_total_mb=vm.total // MB,
        ram_used_mb=(vm.total - vm.available) // MB,
        ram_available_mb=vm.available // MB,
        ram_percent=float(vm.percent),
        process_rss_mb=round(rss / MB, 1),
    )
