"""Compare GPU and CPU results: python scripts/check_gpu.py [--device cuda:2] [--llm]

A GPU build can load, run and still compute nonsense, above all on cards that the vendor no longer
supports. Small differences are normal, because the GPU uses half precision and other kernels.
"""

import argparse
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import numpy as np
import torch

from agent_ops.config import load_settings
from agent_ops.models import BgeEmbedder, BgeReranker

TEXTS = [
    "Der Netzbetreiber veröffentlicht die Tarife bis zum 31. August.",
    "Le gestionnaire de réseau publie les tarifs au plus tard le 31 août.",
    "End consumers must use smart meters.",
]
PROMPT = "The capital of Switzerland is Bern. The capital of France is"


def report(name: str, difference: float, limit: float) -> bool:
    good = difference <= limit
    print(
        f"{'ok  ' if good else 'FAIL'} {name}: largest difference {difference:.2g}, limit {limit:g}"
    )
    return good


def check_torch(device: str) -> bool:
    print(f"torch {torch.__version__}, {device}: {torch.cuda.get_device_name(device)}")
    generator = torch.Generator().manual_seed(0)
    a = torch.randn(2000, 2000, generator=generator)
    b = torch.randn(2000, 2000, generator=generator)
    product = (a.to(device) @ b.to(device)).cpu()
    good = report("matrix product, float32", float((product - a @ b).abs().max()), 1e-2)

    settings = load_settings()
    embed = {
        d: BgeEmbedder(settings.embedding_model, settings.embedding_revision, d).embed(TEXTS)
        for d in ("cpu", device)
    }
    good &= report("embeddings", float(np.abs(embed["cpu"] - embed[device]).max()), 5e-3)
    score = {
        d: BgeReranker(settings.reranker_model, settings.reranker_revision, d).score(
            "Bis wann erscheinen die Tarife?", TEXTS
        )
        for d in ("cpu", device)
    }
    worst = max(abs(x - y) for x, y in zip(score["cpu"], score[device], strict=True))
    return report("re-ranker scores", worst, 1e-2) and good


def top_tokens(server: Path, model: Path, gpu: str | None, port: int) -> dict[str, float]:
    """Log-probabilities of the likeliest next words, from a server started for this only."""
    environment = os.environ | {
        "HIP_VISIBLE_DEVICES": gpu if gpu is not None else "-1",
        "LD_LIBRARY_PATH": f"{os.environ.get('ROCM_PATH', '/opt/rocm')}/lib",
    }
    command = [str(server), "--model", str(model), "--host", "127.0.0.1", "--port", str(port)]
    command += ["--n-gpu-layers", "0" if gpu is None else "99", "--ctx-size", "512"]
    command += ["--parallel", "1", "--threads", "32", "--no-warmup"]
    process = subprocess.Popen(  # noqa: S603 - our own paths, no shell
        command, env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(300):
            if process.poll() is not None:
                raise SystemExit("llama-server stopped, start it by hand to see why")
            try:
                if httpx.get(f"{url}/health").status_code == httpx.codes.OK:
                    break
            except httpx.TransportError:
                pass
            time.sleep(1)
        body = {"prompt": PROMPT, "n_predict": 1, "n_probs": 5, "temperature": 0}
        reply = httpx.post(f"{url}/completion", json=body, timeout=300).raise_for_status().json()
        return {
            t["token"]: t["logprob"] for t in reply["completion_probabilities"][0]["top_logprobs"]
        }
    finally:
        process.terminate()
        process.wait()


def check_llm(server: Path, model: Path, gpu: str, port: int) -> bool:
    print(f"llama.cpp, HIP device {gpu}: {model.name}")
    cpu, card = top_tokens(server, model, None, port), top_tokens(server, model, gpu, port)
    print("     next word on the CPU:", {k: round(v, 3) for k, v in cpu.items()})
    print("     next word on the GPU:", {k: round(v, 3) for k, v in card.items()})
    # Only words with a real chance: far down the list tiny differences become large logarithms.
    likely = [token for token, logprob in cpu.items() if logprob > math.log(0.01)]
    worst = max(abs(math.exp(cpu[t]) - math.exp(card.get(t, -math.inf))) for t in likely)
    return report("probability of the next word", worst, 0.05)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="cuda:0", help="for torch")
    parser.add_argument("--llm", type=Path, help="GGUF file; also check llama.cpp")
    parser.add_argument(
        "--server", type=Path, default=Path("data/downloads/llama-build/bin/llama-server")
    )
    parser.add_argument("--gpu", default="0", help="HIP device number for llama.cpp")
    parser.add_argument("--port", type=int, default=58082)
    args = parser.parse_args()
    good = check_torch(args.device)
    if args.llm:
        good &= check_llm(args.server, args.llm, args.gpu, args.port)
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
