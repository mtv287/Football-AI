"""Tests for CPU/RAM and GPU (NVML) monitors."""

from __future__ import annotations

from types import SimpleNamespace

from app.services.gpu_monitor import read_gpu_stats
from app.services.system_monitor import read_system_stats


def test_system_stats_have_plausible_values() -> None:
    stats = read_system_stats()
    assert 0.0 <= stats.cpu_percent <= 100.0
    assert stats.cpu_logical_cores >= 1
    assert stats.ram_total_mb > 0
    assert 0 <= stats.ram_used_mb <= stats.ram_total_mb
    assert 0.0 <= stats.ram_percent <= 100.0
    assert stats.process_rss_mb > 0


class FakeNvml:
    """Minimal pynvml-compatible fake."""

    def __init__(self, fail_init: bool = False) -> None:
        self.fail_init = fail_init
        self.shutdown_called = False

    def nvmlInit(self) -> None:
        if self.fail_init:
            raise RuntimeError("NVML Shared Library Not Found")

    def nvmlShutdown(self) -> None:
        self.shutdown_called = True

    def nvmlSystemGetDriverVersion(self) -> str:
        return "621.24"

    def nvmlDeviceGetCount(self) -> int:
        return 1

    def nvmlDeviceGetHandleByIndex(self, index: int) -> int:
        return index

    def nvmlDeviceGetName(self, handle: int) -> bytes:
        return b"NVIDIA GeForce RTX 3050"

    def nvmlDeviceGetMemoryInfo(self, handle: int) -> SimpleNamespace:
        mib = 1024 * 1024
        return SimpleNamespace(total=6144 * mib, used=1184 * mib, free=4960 * mib)

    def nvmlDeviceGetUtilizationRates(self, handle: int) -> SimpleNamespace:
        return SimpleNamespace(gpu=13, memory=5)

    def nvmlDeviceGetTemperature(self, handle: int, sensor: int) -> int:
        return 46

    NVML_TEMPERATURE_GPU = 0


def test_gpu_stats_from_nvml() -> None:
    nvml = FakeNvml()
    stats = read_gpu_stats(nvml=nvml)
    assert stats.available is True
    assert stats.driver_version == "621.24"
    assert len(stats.devices) == 1
    dev = stats.devices[0]
    assert dev.name == "NVIDIA GeForce RTX 3050"
    assert dev.vram_total_mb == 6144
    assert dev.vram_used_mb == 1184
    assert dev.vram_free_mb == 4960
    assert dev.utilization_percent == 13
    assert dev.temperature_c == 46
    assert nvml.shutdown_called is True


def test_gpu_stats_when_nvml_unavailable() -> None:
    stats = read_gpu_stats(nvml=FakeNvml(fail_init=True))
    assert stats.available is False
    assert stats.devices == []
    assert stats.error is not None and "NVML" in stats.error
