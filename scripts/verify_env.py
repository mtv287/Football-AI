"""Verify the FOOTBALL AI Phase 1 environment (Python, PyTorch, CUDA, GPU).

Usage (from repo root):
    backend\\.venv\\Scripts\\python.exe scripts\\verify_env.py [--json]

Exit code 0 = all required checks passed, 1 = at least one failed.
"""

from __future__ import annotations

import argparse
import importlib
import json
import platform
import shutil
import sys
import time
from dataclasses import asdict, dataclass, field
from typing import Any

MIN_PY = (3, 11)
MAX_PY_EXCLUSIVE = (3, 15)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    required: bool = True
    data: dict[str, Any] = field(default_factory=dict)


def check_python() -> Check:
    v = sys.version_info
    ok = MIN_PY <= (v.major, v.minor) < MAX_PY_EXCLUSIVE
    return Check("python", ok, f"{platform.python_version()} at {sys.executable}")


def check_torch_cuda() -> Check:
    try:
        import torch
    except ImportError as exc:
        return Check("torch_cuda", False, f"torch not importable: {exc}")
    if not torch.cuda.is_available():
        return Check("torch_cuda", False,
                     f"torch {torch.__version__} has no CUDA (build cuda={torch.version.cuda})")
    props = torch.cuda.get_device_properties(0)
    # FP16 matmul smoke test on the GPU.
    a = torch.randn(1024, 1024, device="cuda", dtype=torch.float16)
    b = torch.randn(1024, 1024, device="cuda", dtype=torch.float16)
    for _ in range(3):  # warm-up: cuBLAS handle creation / kernel selection
        c = a @ b
    torch.cuda.synchronize()
    t0 = time.perf_counter()
    for _ in range(20):
        c = a @ b
    torch.cuda.synchronize()
    ms = (time.perf_counter() - t0) * 1000 / 20
    finite = bool(torch.isfinite(c).all().item())
    free_b, total_b = torch.cuda.mem_get_info()
    data = {
        "torch": torch.__version__,
        "cuda_build": torch.version.cuda,
        "cudnn": torch.backends.cudnn.version(),
        "device": props.name,
        "capability": f"{props.major}.{props.minor}",
        "vram_total_mb": round(total_b / 2**20),
        "vram_free_mb": round(free_b / 2**20),
        "fp16_matmul_1024_ms": round(ms, 3),
    }
    del a, b, c
    torch.cuda.empty_cache()
    return Check("torch_cuda", finite,
                 f"{props.name} | torch {torch.__version__} | CUDA {torch.version.cuda} | "
                 f"FP16 1024x1024 matmul {ms:.2f} ms", data=data)


def check_binary(name: str, required: bool) -> Check:
    path = shutil.which(name)
    return Check(name, path is not None, path or "not found on PATH", required=required)


def check_import(module: str, required: bool) -> Check:
    try:
        mod = importlib.import_module(module)
    except ImportError as exc:
        return Check(module, False, f"not importable: {exc}", required=required)
    return Check(module, True, f"version {getattr(mod, '__version__', '?')}", required=required)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args()

    checks = [
        check_python(),
        check_torch_cuda(),
        check_import("cv2", required=False),
        check_import("ultralytics", required=False),
        check_binary("ffmpeg", required=False),
        check_binary("ollama", required=False),
        check_binary("git", required=False),
    ]
    all_ok = all(c.ok for c in checks if c.required)

    if args.json:
        print(json.dumps({"ok": all_ok, "checks": [asdict(c) for c in checks]}, indent=2))
    else:
        for c in checks:
            tag = "PASS" if c.ok else ("FAIL" if c.required else "WARN")
            print(f"[{tag}] {c.name:<12} {c.detail}")
        print("\nRESULT:", "OK" if all_ok else "FAILED")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
