#!/usr/bin/env python3
import sys, time, os
if "--version" in sys.argv: print("fake-ftlc 0"); sys.exit(0)
log = os.environ.get("FAKE_LOG")
if log: open(log, "a").write("run\n")
a = sys.argv[1:]
out = a[a.index("-o") + 1] if "-o" in a else "a.out"
time.sleep(0.05)
open(out, "wb").write(b"X" * int(os.environ.get("FAKE_SIZE", "1000")))
