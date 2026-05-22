#!/usr/bin/env python3
"""Headless QPSK video TX test — fast2x mode, smallest input file.

TX-only: triggers transmission and waits for epy_block_1 to signal completion.
Cannot verify reception (receiver is on another computer).
"""
import sys, os, time

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(PROJECT_ROOT)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from PyQt5 import Qt
from qpsk_tx import qpsk_tx

qapp = Qt.QApplication(sys.argv)

print("[tx_test] Creating flowgraph (UHD init takes a moment)...")
try:
    tb = qpsk_tx()
except RuntimeError as exc:
    print(f"[tx_test] FAILED to init flowgraph: {exc}", file=sys.stderr)
    sys.exit(1)

print("[tx_test] Flowgraph created. Starting GNU Radio...")
tb.start()
tb.flowgraph_started.set()

# Find smallest video
input_dir = tb.input_dir
video_exts = tb.video_extensions
files = []
for name in os.listdir(input_dir):
    path = os.path.join(input_dir, name)
    if os.path.isfile(path) and os.path.splitext(name)[1].lower() in video_exts:
        files.append((os.path.getsize(path), name))
files.sort()
if not files:
    print("[tx_test] No video files in input/")
    tb.stop(); tb.wait(); sys.exit(1)

smallest_size, smallest_name = files[0]
print(f"[tx_test] Selected: {smallest_name}  ({smallest_size} bytes = {smallest_size/1024/1024:.1f} MB)")

# Configure
tb.file_name = smallest_name
tb.input_file_path = os.path.join(input_dir, tb.file_name)
tb.output_file_name = tb.output_path_for(tb.file_name)

profile = tb.transfer_profiles[tb.transfer_profile_key]
print(f"[tx_test] Mode: {tb.transfer_profile_key}  "
      f"payload={profile['payload_data_len']}B  repet={profile['repet']}  "
      f"tail_replay={profile['n_tail_replays']}")

if not tb.prepare_selected_transfer():
    print("[tx_test] prepare_selected_transfer() failed")
    tb.stop(); tb.wait(); sys.exit(1)

print(f"[tx_test] Source file: {tb.file_name} ({smallest_size} bytes)")

# Trigger transmission
print("[tx_test] Triggering transmission...")
tb.set_button_msg(1)

# Monitor loop — TX-only: only check epy_block_1 completion
print("[tx_test] Monitoring (Ctrl+C to abort)...")
start_time = time.time()
timeout = 600

while True:
    qapp.processEvents()

    elapsed = time.time() - start_time

    if int(elapsed) % 5 == 0:
        file_size = getattr(tb.epy_block_1, "file_size", 0)
        data_len = getattr(tb.epy_block_1, "file_data_len", 0)
        print(f"  t={elapsed:.0f}s  file_size={file_size}  data_sent={data_len}")

    if getattr(tb.epy_block_1, "transfer_completed", False):
        print("[tx_test] Transfer completed signal received.")
        for _ in range(10):
            qapp.processEvents()
            time.sleep(0.1)
        break

    if elapsed > timeout:
        print(f"[tx_test] Timeout ({timeout}s) — stopping")
        break

    time.sleep(0.5)

elapsed_total = time.time() - start_time
print(f"[tx_test] Transfer loop ended after {elapsed_total:.0f}s")

# Stop
print("[tx_test] Stopping flowgraph...")
tb.set_button_msg(0)
time.sleep(0.5)
tb.stop()
tb.wait()
print("[tx_test] Flowgraph stopped.")

# Report
print()
print("=" * 60)
print("RESULTS (TX-only — check receiver for output)")
print("=" * 60)
print(f"Source: {tb.input_file_path}  ({smallest_size} bytes)")
print(f"Duration: {elapsed_total:.1f}s")
print(f"Throughput: {smallest_size / max(1, elapsed_total) / 1024:.1f} KB/s")

print()
print("[tx_test] DONE — check receiving computer for results.")
qapp.quit()
sys.exit(0)
