"""Compare complete cross-split review jobs against immutable source trees."""

import argparse
from collections import Counter
import contextlib
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import resource
import signal
import statistics
import subprocess
import sys
import tempfile
import time

CHECKSUM = "fcb655bfb7c3e0989dd7bf0866805ee8e093b196e698fe121bb9ff015a96da55"


def review(fixture, profile):
    from corpus_release.near_duplicates import cross_split_candidates

    if (
        Path(cross_split_candidates.__code__.co_filename).resolve()
        != Path.cwd() / "src/corpus_release/near_duplicates.py"
    ):
        raise RuntimeError("wrong source import")
    raw = fixture.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CHECKSUM:
        raise ValueError("PAWS sample changed")
    records = [
        dict(id=f"{name}:{pair['id']}:{i}", text=pair["sentence" + str(i)], split=str(i))
        for name, rows in json.loads(raw)["splits"].items()
        for pair in rows
        for i in (1, 2)
    ]
    if len(records) != 800:
        raise AssertionError("incomplete input")
    original = json.dumps(records)
    counts = Counter()

    def sample(signum, frame):
        while frame:
            if frame.f_globals.get("__name__", "").startswith("corpus_release."):
                counts[frame.f_code.co_name] += 1
                return
            frame = frame.f_back
        counts["other"] += 1

    warm = cross_split_candidates(records[:80])
    if profile:
        signal.signal(signal.SIGALRM, sample)
        signal.setitimer(signal.ITIMER_REAL, 0.0005, 0.0005)
    cpu = time.process_time()
    t0 = time.perf_counter()
    result = cross_split_candidates(records)
    elapsed = time.perf_counter() - t0
    cpu = time.process_time() - cpu
    if profile:
        signal.setitimer(signal.ITIMER_REAL, 0)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if (
        json.dumps(records) != original
        or cross_split_candidates(records[:80]) != warm
        or not result
        or any(r["action"] != "review_only" for r in result)
    ):
        raise AssertionError("invalid or stateful review")
    return dict(
        seconds=elapsed,
        cpu_s=cpu,
        peak_rss_bytes=peak * (1 if sys.platform == "darwin" else 1024),
        results=len(result),
        samples=counts,
        digest=hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest(),
    )


def summarize(rows):
    times = sorted(r["seconds"] for r in rows)
    return dict(
        median_s=statistics.median(times),
        sample_sd_s=statistics.stdev(times) if len(rows) > 1 else None,
        seconds={str(p): times[math.ceil(p * len(rows) / 100) - 1] for p in (50, 95, 99, 99.9)},
        records_s=800 * len(times) / sum(times),
        median_peak_rss=statistics.median(r["peak_rss_bytes"] for r in rows),
        median_cpu_s=statistics.median(r["cpu_s"] for r in rows),
    )


def replay(args):
    if args.output.exists():
        raise FileExistsError(args.output)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result = dict(
        host=platform.platform(),
        python=sys.version,
        fixture=CHECKSUM,
        revisions=[],
        profiles=[],
        runs=[],
    )
    proof = None
    with tempfile.TemporaryDirectory() as tmp:
        for i, name in enumerate(args.refs):
            sha = subprocess.check_output(
                ["git", "rev-parse", "--verify", name + "^{commit}"], text=True
            ).strip()
            result["revisions"].append(sha)
            src = Path(tmp) / str(i)
            src.mkdir()
            subprocess.run(
                ["tar", "-xf", "-", "-C", str(src)],
                check=True,
                input=subprocess.check_output(["git", "archive", sha, "src"]),
            )
        # One lock per run group, released on every exit.
        with open(args.lock, "a") if args.lock else contextlib.nullcontext() as guard:
            if guard:
                fcntl.flock(guard, fcntl.LOCK_EX)
            for j in range(-1, args.pairs):
                order = range(len(args.refs))
                for i in order if j % 2 == 0 else reversed(order):
                    source = Path(tmp) / str(i)
                    command = [
                        sys.executable,
                        str(Path(__file__).resolve()),
                        "--worker",
                        str(Path("fixtures/near-duplicates/paws-sample.json").resolve()),
                        *(["--profile"] if j < 0 else []),
                    ]
                    row = json.loads(
                        subprocess.check_output(
                            command,
                            text=True,
                            cwd=source,
                            env=os.environ | {"PYTHONPATH": str(source / "src"), "PYTHONHASHSEED": "0"},
                        )
                    )
                    proof = proof or row["digest"]
                    if row["digest"] != proof:
                        raise AssertionError("review identities, scores or order differ")
                    print(j, i, row["seconds"], row["samples"], flush=True)
                    result["profiles" if j < 0 else "runs"].append(dict(arm=i, pair=j, **row))
                    args.output.write_text(json.dumps(result, indent=2) + "\n")
        if args.pairs:
            result["summary"] = [
                summarize([r for r in result["runs"] if r["arm"] == i]) for i in range(len(args.refs))
            ]
            args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("refs", nargs="*")
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--profile", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--lock", type=Path)
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--output", type=Path, default=Path(".run/review.json"))
    opts = parser.parse_args()
    if opts.worker:
        print(json.dumps(review(opts.worker, opts.profile)))
    elif len(opts.refs) in (1, 2) and opts.pairs >= 0:
        replay(opts)
    else:
        parser.error("expected one or two git revisions")
