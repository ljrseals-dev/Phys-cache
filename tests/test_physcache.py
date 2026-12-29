"""Driver tests using a fake ftlc. The C++ plugin needs a real FTLC build to test."""
import os, subprocess, sys, tempfile, unittest, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
DRV, FAKE = str(ROOT / "tools/physcache.py"), str(ROOT / "tests/fake_ftlc.py")

class T(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        (self.d / "a.cpp").write_text('#include "h.h"\nint main(){}\n')
        (self.d / "h.h").write_text("int x;\n")
        self.log = self.d / "log"
        self.env = dict(os.environ, FTLC=FAKE, FAKE_LOG=str(self.log))
    def run_drv(self, *extra, src="a.cpp", out="app", env=None):
        return subprocess.run([sys.executable, DRV, "--cache-dir", ".pc", *extra, "--", "-o", out, src],
                              cwd=self.d, env=env or self.env, capture_output=True, text=True)
    def runs(self): return self.log.read_text().count("run") if self.log.exists() else 0
    def idx(self): return json.loads((self.d / ".pc/index.json").read_text())

    def test_miss_then_hit(self):
        self.assertEqual(self.run_drv().returncode, 0); self.assertEqual(self.runs(), 1)
        self.assertEqual(len(self.idx()["entries"]), 1)
        self.assertEqual(self.run_drv().returncode, 0); self.assertEqual(self.runs(), 1)
        self.assertIn("int cache_hits 1", (self.d / "physcache.pcache").read_text())
    def test_pcache_exists_before_first_compile(self):
        self.run_drv(); self.assertTrue((self.d / "physcache.pcache").exists())
    def test_header_change_misses(self):
        self.run_drv(); (self.d / "h.h").write_text("int y;\n"); self.run_drv()
        self.assertEqual(self.runs(), 2)
    def test_source_change_misses(self):
        self.run_drv(); (self.d / "a.cpp").write_text("int main(){return 1;}\n"); self.run_drv()
        self.assertEqual(self.runs(), 2)
    def test_budget_smaller_than_artifact(self):
        self.run_drv("--budget-mb", "0.0005"); self.assertEqual(len(self.idx()["entries"]), 0)
    def test_max_entries_one(self):
        (self.d / "b.cpp").write_text("int main(){return 2;}\n")
        self.run_drv("--max-entries", "1"); self.run_drv("--max-entries", "1", src="b.cpp")
        self.assertEqual(len(self.idx()["entries"]), 1)
    def test_full_cache_evicts_instead_of_rejecting(self):
        (self.d / "b.cpp").write_text("int main(){return 2;}\n")
        env = dict(self.env, FAKE_SIZE="2000")  # two 2000 B artifacts exceed 92% of 4194 B
        self.run_drv("--budget-mb", "0.004", env=env); self.run_drv("--budget-mb", "0.004", src="b.cpp", env=env)
        self.assertEqual(len(self.idx()["entries"]), 1)  # old one evicted, new admitted

if __name__ == "__main__": unittest.main()
