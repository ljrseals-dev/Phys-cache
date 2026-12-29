# physcache

Physics-inspired build cache for [FTLC](https://github.com/rysana-os/ftlc) (Rysana's C/C++ compiler).

## Two layers (important)
FTLC's plugin API has literals, loaders, providers, derives, checks and emitters. As far as I could
tell it has **no object/IR cache hook**, so this is not an in-compiler cache.
1. `plugins/physcache/pcache.cpp` - a provider plugin: `__import("physcache.pcache")` becomes checked `constexpr` C++ (`pcache::count`, `pcache::cache_entries`, ...). **Untested against a real FTLC build.**
2. `tools/physcache.py` - wrapper that caches finished build outputs. Tested with a fake compiler only.

FTLC's own `--cache` is unaffected.

## Model
`r = sqrt(size/pi)`, drag `D = exp(-0.15*deps)`, oxygen `S = (used+size)/budget`,
benefit `B = compile_ns * D * (1-S)^2`, density `B/size`. Admit if `B >= 5 ms` and `S < 0.92`; evict lowest density first; never exceed `--max-entries`. `deps` counts every local source and header reached.

## Fixes versus the first draft
- `.pcache` is written *before* ftlc runs, so the first build no longer fails on `__import`.
- Eviction runs before the oxygen check, so a full cache evicts instead of rejecting everything.
- Cache key covers local `#include "..."` / `__import` files, not just command-line sources.
- Empty `.pcache` emits a valid one-slot array; `int` values must be integers.
- Atomic index writes.

## Use
    git clone https://github.com/rysana-os/ftlc && cd ftlc
    cp -r /path/to/physcache/plugins/physcache plugins/
    echo '#include "physcache/pcache.cpp"' > plugins/ftlc_plugins.inc
    sh plugins/build.sh && ./ftlc-plugins --plugins     # expect: physcache
    export FTLC=$PWD/ftlc-plugins
    python3 tools/physcache.py --verbose -- -o app examples/physics.cpp

Known issue: FTLC 0.5.3 issue #976 says a provider's text may miss the contracts prelude; unrelated to this code unless you use contracts in a `.pcache`.

## Tests
    python3 tests/test_physcache.py
