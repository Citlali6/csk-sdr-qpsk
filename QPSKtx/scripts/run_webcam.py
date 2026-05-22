#!/usr/bin/env python3
"""Headless webcam capture + QPSK TX test — TX-only.

1. Capture N seconds from webcam via ffmpeg dshow
2. Transmit the temp file through the TX SDR pipeline
Cannot verify reception (receiver is on another computer).
"""

import sys
import os
import time

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(PROJECT_ROOT)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from PyQt5 import Qt
from measurements.tools.webcam_capture import (
    enumerate_cameras,
    capture_webcam_clip,
    generate_temp_filename,
)

DURATION = 20  # seconds

# Step 1: Find camera
print("[webcam_test] Enumerating cameras...")
cameras = enumerate_cameras()
if not cameras:
    print("[webcam_test] ERROR: No camera found!")
    sys.exit(1)

camera = cameras[0]
print("[webcam_test] Using camera: %s" % camera)
print("[webcam_test] Will capture %d seconds..." % DURATION)

# Step 2: Capture webcam
temp_path = generate_temp_filename(os.path.join(PROJECT_ROOT, "input"))
print("[webcam_test] Capturing to: %s" % temp_path)
result = capture_webcam_clip(temp_path, camera, DURATION)
if result is not True:
    error = result[1] if isinstance(result, tuple) else "unknown"
    print("[webcam_test] ERROR: Capture failed: %s" % error)
    sys.exit(1)

file_size = os.path.getsize(temp_path)
print("[webcam_test] Capture done. File size: %d bytes (%.1f MB)"
      % (file_size, file_size / 1024.0 / 1024.0))

# Step 3: Create flowgraph and transfer
print("[webcam_test] Creating QApplication...")
qapp = Qt.QApplication(sys.argv)

print("[webcam_test] Creating flowgraph (UHD init takes a moment)...")
from qpsk_tx import qpsk_tx

try:
    tb = qpsk_tx()
except RuntimeError as exc:
    print("[webcam_test] FAILED to init flowgraph: %s" % exc, file=sys.stderr)
    sys.exit(1)

print("[webcam_test] Flowgraph created. Starting GNU Radio...")
tb.start()
tb.flowgraph_started.set()

# Apply fast2x profile
tb.selected_transfer_profile_key = "fast2x"
tb.apply_transfer_profile_for_start()

file_name = os.path.basename(temp_path)
tb.file_name = file_name
tb.input_file_path = temp_path
tb.output_file_name = tb.output_path_for(file_name)

print("[webcam_test] Selected: %s  (%d bytes, %.1f MB)"
      % (file_name, file_size, file_size / 1024.0 / 1024.0))

profile = tb.current_transfer_profile()
print("[webcam_test] Transfer mode: webcam  payload=%dB  repet=%d  frame_rate=%d"
      % (profile["payload_data_len"], profile["repet"], profile["frame_rate_factor"]))

if not tb.prepare_selected_transfer():
    print("[webcam_test] prepare_selected_transfer() failed")
    tb.stop()
    tb.wait()
    sys.exit(1)

# Trigger transmission
print("[webcam_test] Triggering transmission...")
tb.set_button_msg(1)

# Monitor loop — TX-only
print("[webcam_test] Monitoring (Ctrl+C to abort)...")
start_time = time.time()
timeout = 600

while True:
    qapp.processEvents()

    elapsed = time.time() - start_time

    if int(elapsed) % 5 == 0:
        data_len = getattr(tb.epy_block_1, "file_data_len", 0)
        print("  t=%ds  data_sent=%d" % (int(elapsed), data_len))

    if getattr(tb.epy_block_1, "transfer_completed", False):
        print("[webcam_test] Transfer completed signal received.")
        for _ in range(10):
            qapp.processEvents()
            time.sleep(0.1)
        break

    if elapsed > timeout:
        print("[webcam_test] Timeout (%ds) — stopping" % timeout)
        break

    time.sleep(0.5)

elapsed_total = time.time() - start_time
print("[webcam_test] Transfer loop ended after %.0fs" % elapsed_total)

# Stop
print("[webcam_test] Stopping flowgraph...")
tb.set_button_msg(0)
time.sleep(0.5)
tb.stop()
tb.wait()
print("[webcam_test] Flowgraph stopped.")

# Clean up temp file
print("[webcam_test] Cleaning up temp file: %s" % temp_path)
try:
    os.remove(temp_path)
    print("[webcam_test] Temp file removed.")
except OSError:
    print("[webcam_test] Warning: could not remove temp file.")

print()
print("[webcam_test] DONE — check receiving computer for results.")
qapp.quit()
sys.exit(0)
