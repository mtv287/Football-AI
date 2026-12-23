"""Benchmark the local Ollama LLM (default qwen3:1.7b) on the RTX 3050.

Usage (from repo root, Ollama must be running):
    backend\\.venv\\Scripts\\python.exe scripts\\bench_llm.py
    backend\\.venv\\Scripts\\python.exe scripts\\bench_llm.py --model qwen3:1.7b --num-ctx 2048

Measures cold-load time, generation speed (tokens/s), VRAM used by the model, and verifies
that unloading (keep_alive=0) frees VRAM. Results: benchmarks/results/llm_<timestamp>.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pynvml

REPO = Path(__file__).resolve().parents[1]
RESULTS_DIR = REPO / "benchmarks" / "results"
PROMPTS = [
    "In two sentences, explain the offside rule in football.",
    "List three key responsibilities of a defensive midfielder.",
    "What does a 4-3-3 formation mean? Answer briefly.",
]


def vram_used_mb() -> int:
    pynvml.nvmlInit()
    try:
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        return int(pynvml.nvmlDeviceGetMemoryInfo(h).used // 2**20)
    finally:
        pynvml.nvmlShutdown()


def unload(client: httpx.Client, model: str) -> None:
    """Ask Ollama to evict the model from VRAM immediately (keep_alive=0)."""
    client.post("/api/generate", json={"model": model, "keep_alive": 0}).raise_for_status()


def chat(client: httpx.Client, model: str, prompt: str, num_ctx: int, keep_alive: str) -> dict:
    resp = client.post(
        "/api/chat",
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "think": False,
            "keep_alive": keep_alive,
            "options": {"num_ctx": num_ctx},
        },
    )
    resp.raise_for_status()
    return resp.json()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--model", default="qwen3:1.7b")
    p.add_argument("--num-ctx", type=int, default=2048)
    p.add_argument("--base-url", default="http://127.0.0.1:11434")
    args = p.parse_args()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    with httpx.Client(base_url=args.base_url, timeout=300) as client:
        version_resp = client.get("/api/version")
        version_resp.raise_for_status()
        version = version_resp.json().get("version")
        # Make sure we start cold.
        unload(client, args.model)
        time.sleep(2)
        vram_before = vram_used_mb()

        runs = []
        for i, prompt in enumerate(PROMPTS):
            t0 = time.perf_counter()
            data = chat(client, args.model, prompt, args.num_ctx, keep_alive="5m")
            wall = time.perf_counter() - t0
            eval_ns = data.get("eval_duration") or 0
            tps = data["eval_count"] / (eval_ns / 1e9) if eval_ns > 0 else 0.0
            runs.append({
                "prompt": prompt,
                "cold": i == 0,
                "wall_s": round(wall, 2),
                "load_s": round(data.get("load_duration", 0) / 1e9, 2),
                "prompt_tokens": data.get("prompt_eval_count"),
                "completion_tokens": data["eval_count"],
                "tokens_per_second": round(tps, 1),
                "reply_preview": data["message"]["content"].strip()[:160],
            })

        ps_resp = client.get("/api/ps")
        ps_resp.raise_for_status()
        ps = ps_resp.json().get("models", [])
        loaded = next((m for m in ps if m.get("name") == args.model), {})
        vram_loaded = vram_used_mb()

        unload(client, args.model)
        time.sleep(3)
        vram_after_unload = vram_used_mb()

    warm_tps = [r["tokens_per_second"] for r in runs if not r["cold"]]
    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "ollama_version": version,
        "model": args.model,
        "num_ctx": args.num_ctx,
        "think": False,
        "cold_load_s": runs[0]["load_s"],
        "warm_tokens_per_second_mean": round(statistics.mean(warm_tps), 1),
        "model_size_vram_mb": round((loaded.get("size_vram") or 0) / 2**20),
        "model_size_total_mb": round((loaded.get("size") or 0) / 2**20),
        "gpu_vram_used_mb": {
            "before_load": vram_before,
            "model_loaded": vram_loaded,
            "after_unload": vram_after_unload,
        },
        "unload_frees_vram": vram_after_unload < vram_loaded - 300,
        "runs": runs,
    }
    out = RESULTS_DIR / f"llm_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"\nSaved: {out}")
    ok = all(r["completion_tokens"] > 0 for r in runs)
    print("RESULT:", "OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
