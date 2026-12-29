#!/usr/bin/env python3
"""physcache.py - physics-inspired build cache wrapper for FTLC.

  bubble radius r = sqrt(size/pi) | drag D = exp(-0.15*deps)
  oxygen S = (used+size)/budget   | benefit B = compile_ns * D * (1-S)^2
  density rho = B/size            | admit: B >= 5 ms, S < 0.92, entries <= max
  evict lowest rho first.
"""
from __future__ import annotations
import argparse, hashlib, json, math, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

MIN_BENEFIT_NS = 5_000_000
HYPOXIC = 0.92
LAMBDA = 0.15
INC_RE = re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.M)
IMP_RE = re.compile(r'__import\(\s*"([^"]+)"\s*\)')


def ftlc_bin() -> str:
    return os.environ.get("FTLC", "ftlc")


def source_args(args):
    """Positional file arguments, excluding the value after -o (the output)."""
    res, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a == "-o":
            skip = True
        elif not a.startswith("-") and Path(a).is_file():
            res.append(a)
    return res


def include_dirs(args):
    dirs = []
    for i, a in enumerate(args):
        if a == "-I" and i + 1 < len(args):
            dirs.append(Path(args[i + 1]))
        elif a.startswith("-I") and len(a) > 2:
            dirs.append(Path(a[2:]))
    return dirs


def closure(args):
    """Source inputs plus every local header / __import reachable from them."""
    seen, stack = {}, [Path(a) for a in source_args(args)]
    roots = len(stack)
    incs = include_dirs(args)
    while stack:
        p = stack.pop()
        try:
            rp = p.resolve()
        except OSError:
            continue
        if rp in seen or not rp.is_file() or rp.suffix == ".pcache":
            continue
        data = rp.read_bytes()
        seen[rp] = data
        text = data.decode("utf-8", "replace")
        for name in INC_RE.findall(text) + IMP_RE.findall(text):
            for base in [rp.parent] + incs:
                c = base / name
                if c.is_file():
                    stack.append(c)
                    break
    return seen, roots


def make_key(args, files):
    h = hashlib.sha256(b"physcache-v2\0")
    try:
        h.update(subprocess.check_output([ftlc_bin(), "--version"], stderr=subprocess.DEVNULL))
    except Exception:
        h.update(b"unknown-ftlc")
    for a in args:
        h.update(b"\0A" + a.encode())
    for p in sorted(files):  # absolute path + bytes, order independent
        h.update(b"\0F" + str(p).encode() + b"\0" + files[p])
    return h.hexdigest()


def output_path(args):
    for i, a in enumerate(args):
        if a == "-o" and i + 1 < len(args):
            return Path(args[i + 1])
        if a.startswith("-o") and len(a) > 2:
            return Path(a[2:])
    return Path("a.out")


def load_index(cache):
    p = cache / "index.json"
    try:
        d = json.loads(p.read_text())
        if isinstance(d, dict) and isinstance(d.get("entries"), dict):
            return d
    except Exception:
        pass
    return {"version": 2, "clock": 0, "entries": {}}


def save_index(cache, idx):
    cache.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=cache, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(idx, f, indent=2, sort_keys=True)
    os.replace(tmp, cache / "index.json")  # atomic


def total(idx):
    return sum(int(e["size"]) for e in idx["entries"].values())


def benefit(compile_ns, deps, oxygen):
    return compile_ns * math.exp(-LAMBDA * deps) * max(0.0, 1.0 - oxygen) ** 2


def evict_lowest(idx, cache):
    key, e = min(idx["entries"].items(), key=lambda kv: (float(kv[1]["density"]), kv[0]))
    (cache / e["artifact"]).unlink(missing_ok=True)
    del idx["entries"][key]


def admit(idx, cache, key, src, compile_ns, deps, budget, max_entries):
    size = src.stat().st_size
    if max_entries < 1 or size >= HYPOXIC * budget:
        return False
    # Best case (cache otherwise empty) must still be worth it, else don't evict anything.
    if benefit(compile_ns, deps, size / budget) < MIN_BENEFIT_NS:
        return False
    idx["entries"].pop(key, None)
    while idx["entries"] and (
        (total(idx) + size) / budget >= HYPOXIC or len(idx["entries"]) >= max_entries
    ):
        evict_lowest(idx, cache)
    oxygen = (total(idx) + size) / budget
    b = benefit(compile_ns, deps, oxygen)
    if oxygen >= HYPOXIC or b < MIN_BENEFIT_NS:
        return False
    dest = cache / "artifacts" / f"{key}.bin"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    idx["clock"] += 1
    idx["entries"][key] = {
        "artifact": f"artifacts/{key}.bin", "size": size, "compile_ns": compile_ns,
        "deps": deps, "radius": math.sqrt(size / math.pi), "benefit": b,
        "density": b / max(size, 1), "last_used": idx["clock"], "hits": 0,
    }
    return True


def pcache_text(idx):
    n = len(idx["entries"])
    hits = sum(int(e.get("hits", 0)) for e in idx["entries"].values())
    return ("# physcache 1\n"
            f"int cache_entries {n} 0 0 0 0\n"
            f"int cache_hits {hits} 0 0 0 0\n"
            f"int cache_bytes {total(idx)} 0 0 0 0\n")


def write_pcache(dirs, idx):
    text = pcache_text(idx)
    for d in {Path(x) for x in dirs}:
        d.mkdir(parents=True, exist_ok=True)
        (d / "physcache.pcache").write_text(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Physics-inspired build cache for FTLC")
    ap.add_argument("--cache-dir", default=os.environ.get("PHYSCACHE_DIR", ".physcache"))
    ap.add_argument("--budget-mb", type=float, default=256)
    ap.add_argument("--max-entries", type=int, default=512)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("ftlc_args", nargs=argparse.REMAINDER)
    ns = ap.parse_args(argv)
    args = ns.ftlc_args[1:] if ns.ftlc_args[:1] == ["--"] else ns.ftlc_args
    if not args:
        print("physcache: put ftlc arguments after --", file=sys.stderr)
        return 2

    cache = Path(ns.cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    budget = max(int(ns.budget_mb * 1024 * 1024), 1)
    out = output_path(args)
    inputs = [Path(a) for a in source_args(args)]
    # Imports are resolved by FTLC; seed the file beside the sources, the cwd and the output.
    seed_dirs = [Path("."), out.parent] + [p.parent for p in inputs]

    idx = load_index(cache)
    # The .pcache must exist BEFORE ftlc runs, or the first build fails on __import.
    write_pcache(seed_dirs, idx)

    files, deps = closure(args)
    key = make_key(args, files)
    e = idx["entries"].get(key)
    if e and (cache / e["artifact"]).exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cache / e["artifact"], out)
        idx["clock"] += 1
        e["last_used"], e["hits"] = idx["clock"], int(e.get("hits", 0)) + 1
        save_index(cache, idx)
        write_pcache(seed_dirs, idx)
        if ns.verbose:
            print(f"physcache: HIT {key[:12]} -> {out}", file=sys.stderr)
        return 0
    idx["entries"].pop(key, None)

    t0 = time.perf_counter_ns()
    rc = subprocess.call([ftlc_bin()] + args)
    elapsed = time.perf_counter_ns() - t0
    if rc != 0 or not out.is_file():
        return rc

    ok = admit(idx, cache, key, out, elapsed, deps, budget, ns.max_entries)
    save_index(cache, idx)
    write_pcache(seed_dirs, idx)
    if ns.verbose:
        print(f"physcache: MISS {key[:12]} {elapsed/1e6:.1f} ms admitted={ok} -> {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
