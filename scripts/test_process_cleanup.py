#!/usr/bin/env python3
"""Regression check for split-link subprocess cleanup."""

import importlib.util
import os
import subprocess
import sys
import time


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SANITY_PATH = os.path.join(PROJECT_ROOT, "scripts", "test_split_link_sanity.py")


def load_sanity_module():
    spec = importlib.util.spec_from_file_location("test_split_link_sanity", SANITY_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_wait_or_terminate_kills_hung_child():
    sanity = load_sanity_module()
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    start = time.time()
    try:
        rc = sanity.wait_or_terminate(proc, time.time() + 0.5, "dummy")
        assert rc != 0
        assert proc.poll() is not None
        assert time.time() - start < 10
    finally:
        if proc.poll() is None:
            sanity.terminate_process(proc)


def main():
    test_wait_or_terminate_kills_hung_child()
    print("[pass] test_wait_or_terminate_kills_hung_child")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
