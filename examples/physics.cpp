// physcache.pcache is written by tools/physcache.py before ftlc runs.
__import("physcache.pcache");

static_assert(pcache::count >= 3);

int main() {
    return pcache::cache_entries >= 0 ? 0 : 1;
}
