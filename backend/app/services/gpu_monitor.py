"""GPU monitoring via NVML (``nvidia-ml-py``). Never raises; reports errors in the result.

NVML is used instead of importing torch so the API process stays light (no CUDA context).
Calls are serialized with a lock because diagnostics run in worker threads.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

MB = 1024 * 1024
_NVML_LOCK = threading.Lock()


@dataclass(frozen=True)
class GpuDevice:
    index: int
    name: str
    vram_total_mb: int
    vram_used_mb: int
    vram_free_mb: int
    utilization_percent: int
    temperature_c: int | None


@dataclass(frozen=True)
class GpuStats:
    available: bool
    driver_version: str | None = None
    devices: list[GpuDevice] = field(default_factory=list)
    error: str | None = None


def _load_nvml() -> Any:
    import pynvml  # provided by nvidia-ml-py

    return pynvml


def _text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


def _read_device(nvml: Any, index: int, nvml_error: type[Exception]) -> GpuDevice:
    h = nvml.nvmlDeviceGetHandleByIndex(index)
    mem = nvml.nvmlDeviceGetMemoryInfo(h)
    util = nvml.nvmlDeviceGetUtilizationRates(h)
    try:
        temp: int | None = int(nvml.nvmlDeviceGetTemperature(h, nvml.NVML_TEMPERATURE_GPU))
    except nvml_error:
        logger.debug("GPU %d temperature unavailable", index, exc_info=True)
        temp = None
    return GpuDevice(
        index=index,
        name=_text(nvml.nvmlDeviceGetName(h)),
        vram_total_mb=int(mem.total // MB),
        vram_used_mb=int(mem.used // MB),
        vram_free_mb=int(mem.free // MB),
        utilization_percent=int(util.gpu),
        temperature_c=temp,
    )


def read_gpu_stats(nvml: Any | None = None) -> GpuStats:
    with _NVML_LOCK:
        try:
            nvml = nvml or _load_nvml()
            nvml.nvmlInit()
        except Exception as exc:  # library missing, driver not loaded, import error
            logger.info("NVML unavailable: %s", exc)
            return GpuStats(available=False, error=f"NVML unavailable: {exc}")

        nvml_error: type[Exception] = getattr(nvml, "NVMLError", Exception)
        try:
            devices = [
                _read_device(nvml, i, nvml_error) for i in range(nvml.nvmlDeviceGetCount())
            ]
            driver = _text(nvml.nvmlSystemGetDriverVersion())
            return GpuStats(available=True, driver_version=driver, devices=devices)
        except nvml_error as exc:
            logger.warning("NVML query failed: %s", exc)
            return GpuStats(available=False, error=f"NVML query failed: {exc}")
        finally:
            try:
                nvml.nvmlShutdown()
            except nvml_error:
                logger.debug("nvmlShutdown failed", exc_info=True)
