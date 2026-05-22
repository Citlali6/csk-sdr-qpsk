#!/usr/bin/env python3
"""Hardware sanity test for the split QPSK TX/RX applications.

The coordinator starts RX and TX in separate Python processes so each UHD
endpoint owns only one SDR, matching normal GUI use on Windows.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback

from PyQt5 import Qt

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_dir_with(filename):
    for root, _dirs, files in os.walk(PROJECT_ROOT):
        if filename in files:
            return root
    raise RuntimeError("could not find %s under %s" % (filename, PROJECT_ROOT))


RX_DIR = find_dir_with("qpsk_rx.py")
TX_DIR = find_dir_with("qpsk_tx.py")


def _put_import_path(path):
    os.chdir(path)
    if path not in sys.path:
        sys.path.insert(0, path)


def _select_smallest_video(tx):
    files = []
    for name in os.listdir(tx.input_dir):
        path = os.path.join(tx.input_dir, name)
        if os.path.isfile(path) and os.path.splitext(name)[1].lower() in tx.video_extensions:
            files.append((os.path.getsize(path), name))
    if not files:
        raise RuntimeError("No test video files found in TX input directory")
    files.sort()
    return files[0][1]


def run_rx(args):
    _put_import_path(RX_DIR)
    from qpsk_rx import qpsk_rx

    app = Qt.QApplication(sys.argv)
    tb = None
    rc = 3
    try:
        print("[rx] creating flowgraph", flush=True)
        tb = qpsk_rx()
        tb.selected_transfer_profile_key = args.profile
        tb.apply_transfer_profile_for_start()
        print("[rx] starting listening", flush=True)
        tb.start_listening()

        start = time.time()
        last_line = -1
        first_header = None
        first_decoded = None
        print("  t  file_info_len decoded missing duplicate out_size", flush=True)
        while time.time() - start < args.timeout:
            app.processEvents()
            elapsed = time.time() - start
            file_info_len = int(getattr(tb.epy_block_0, "file_info_len", 0))
            decoded = int(getattr(tb.epy_block_0, "decoded_frame_count", 0))
            missing = int(getattr(tb.epy_block_0, "missing_frame_count", 0))
            duplicate = int(getattr(tb.epy_block_0, "duplicate_frame_count", 0))
            out = getattr(tb, "output_file_name", None)
            out_size = os.path.getsize(out) if out and os.path.isfile(out) else 0
            player_launched = bool(getattr(tb, "_streaming_player_launched", False))

            if file_info_len and first_header is None:
                first_header = elapsed
                print("[rx] header at %.2fs len=%d" % (elapsed, file_info_len), flush=True)
            if decoded and first_decoded is None:
                first_decoded = elapsed
                print("[rx] decoded at %.2fs decoded=%d" % (elapsed, decoded), flush=True)

            sec = int(elapsed)
            if sec != last_line:
                print(
                    "%3d %14d %7d %7d %9d %8d"
                    % (sec, file_info_len, decoded, missing, duplicate, out_size),
                    flush=True,
                )
                last_line = sec

            if decoded >= args.success_frames and (not args.require_player or player_launched):
                print(
                    "[rx] SUCCESS decoded=%d player_launched=%s"
                    % (decoded, player_launched),
                    flush=True,
                )
                rc = 0
                break
            time.sleep(0.2)
        else:
            rc = 1

        print(
            "[rx] final file_info_len=%d decoded=%d missing=%d duplicate=%d "
            "first_header=%s first_decoded=%s player_launched=%s"
            % (
                int(getattr(tb.epy_block_0, "file_info_len", 0)),
                int(getattr(tb.epy_block_0, "decoded_frame_count", 0)),
                int(getattr(tb.epy_block_0, "missing_frame_count", 0)),
                int(getattr(tb.epy_block_0, "duplicate_frame_count", 0)),
                first_header,
                first_decoded,
                bool(getattr(tb, "_streaming_player_launched", False)),
            ),
            flush=True,
        )
    except Exception:
        traceback.print_exc()
        rc = 3
    finally:
        try:
            if tb is not None and getattr(tb, "listening", False):
                tb.stop_listening()
        except Exception:
            traceback.print_exc()
        time.sleep(0.5)
        if tb is not None:
            try:
                tb.stop()
                tb.wait()
            except Exception:
                traceback.print_exc()
        app.quit()
    return rc


def run_tx(args):
    _put_import_path(TX_DIR)
    from qpsk_tx import qpsk_tx

    app = Qt.QApplication(sys.argv)
    tb = None
    rc = 3
    try:
        print("[tx] creating flowgraph", flush=True)
        tb = qpsk_tx()
        print("[tx] starting flowgraph", flush=True)
        tb.start()
        tb.flowgraph_started.set()
        time.sleep(1.0)
        tb.selected_transfer_profile_key = args.profile
        tb.apply_transfer_profile_for_start()
        if args.profile == "streaming":
            from measurements.tools.webcam_capture import enumerate_cameras

            cameras = enumerate_cameras()
            if not cameras:
                raise RuntimeError("No webcam found for streaming test")
            tb.available_cameras = cameras
            tb.selected_webcam_camera = cameras[0]
            tb.selected_transfer_profile_key = "streaming"
            if hasattr(tb, "_update_webcam_ui_visibility"):
                tb._update_webcam_ui_visibility("streaming")
            print("[tx] streaming camera %s" % tb.selected_webcam_camera, flush=True)
            tb.start_streaming_capture()
        else:
            tb.file_name = args.file_name or _select_smallest_video(tb)
            tb.input_file_path = os.path.join(tb.input_dir, tb.file_name)
            tb.output_file_name = tb.output_path_for(tb.file_name)
            print(
                "[tx] file %s (%d bytes)"
                % (tb.input_file_path, os.path.getsize(tb.input_file_path)),
                flush=True,
            )
            if not tb.prepare_selected_transfer():
                raise RuntimeError("prepare_selected_transfer() failed")
            tb.set_button_msg(1)

        start = time.time()
        last_line = -1
        while time.time() - start < args.timeout:
            app.processEvents()
            if args.stop_file and os.path.exists(args.stop_file):
                print("[tx] stop file observed", flush=True)
                rc = 0
                break
            elapsed = time.time() - start
            file_size = int(getattr(tb.epy_block_1, "file_size", 0))
            data_len = int(getattr(tb.epy_block_1, "file_data_len", 0))
            done = bool(getattr(tb.epy_block_1, "transfer_completed", False))
            sec = int(elapsed)
            if sec != last_line:
                print(
                    "[tx] t=%ds file_size=%d data_len=%d done=%s"
                    % (sec, file_size, data_len, done),
                    flush=True,
                )
                last_line = sec
            if done and args.profile != "streaming":
                rc = 0
                break
            time.sleep(0.2)
        else:
            rc = 1
        print(
            "[tx] final done=%s file_size=%d data_len=%d"
            % (
                bool(getattr(tb.epy_block_1, "transfer_completed", False)),
                int(getattr(tb.epy_block_1, "file_size", 0)),
                int(getattr(tb.epy_block_1, "file_data_len", 0)),
            ),
            flush=True,
        )
    except Exception:
        traceback.print_exc()
        rc = 3
    finally:
        try:
            if tb is not None:
                if args.profile == "streaming":
                    tb.stop_streaming_capture()
                tb.set_button_msg(0)
        except Exception:
            pass
        time.sleep(0.5)
        if tb is not None:
            try:
                tb.stop()
                tb.wait()
            except Exception:
                traceback.print_exc()
        app.quit()
    return rc


def _pipe_output(name, proc):
    def worker():
        assert proc.stdout is not None
        for line in proc.stdout:
            print("[%s] %s" % (name, line.rstrip()), flush=True)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    return thread


def terminate_process(proc):
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)


def wait_or_terminate(proc, deadline, name):
    while time.time() < deadline:
        rc = proc.poll()
        if rc is not None:
            return rc
        time.sleep(0.2)
    print("[coord] %s exceeded hard deadline; terminating process tree" % name, flush=True)
    terminate_process(proc)
    rc = proc.poll()
    return rc if rc is not None else 1


def run_coordinator(args):
    py = sys.executable
    script = os.path.abspath(__file__)
    stop_file = os.path.join(
        tempfile.gettempdir(),
        "qpsk_split_link_stop_%d_%d.flag" % (os.getpid(), int(time.time() * 1000)),
    )
    base_cmd = [
        py,
        "-u",
        script,
        "--profile",
        args.profile,
        "--timeout",
        str(args.timeout),
        "--success-frames",
        str(args.success_frames),
    ]
    if args.require_player:
        base_cmd.append("--require-player")
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    if args.tx_serial:
        env["QPSK_TX_SERIAL"] = args.tx_serial
    if args.rx_serial:
        env["QPSK_RX_SERIAL"] = args.rx_serial

    rx = None
    tx = None
    try:
        print("[coord] starting RX process", flush=True)
        rx = subprocess.Popen(
            base_cmd + ["--role", "rx"],
            cwd=PROJECT_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        _pipe_output("rxp", rx)
        time.sleep(args.rx_lead_seconds)

        print("[coord] starting TX process", flush=True)
        tx_cmd = base_cmd + ["--role", "tx", "--stop-file", stop_file]
        if args.file_name:
            tx_cmd += ["--file-name", args.file_name]
        tx = subprocess.Popen(
            tx_cmd,
            cwd=PROJECT_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        _pipe_output("txp", tx)

        hard_deadline = time.time() + args.timeout + args.rx_lead_seconds + 30
        rx_rc = wait_or_terminate(rx, hard_deadline, "RX")
        print("[coord] RX exited %d" % rx_rc, flush=True)
        tx_rc = tx.poll()
        if tx_rc is None:
            print("[coord] RX finished; asking TX process to stop", flush=True)
            try:
                with open(stop_file, "w", encoding="ascii") as handle:
                    handle.write("stop\n")
            except OSError:
                pass
            tx_rc = wait_or_terminate(tx, time.time() + 20, "TX")
            if tx_rc is None:
                tx_rc = 0 if rx_rc == 0 else 1
        else:
            tx_rc = tx.wait()
        print("[coord] TX exited %d" % tx_rc, flush=True)
        return 0 if rx_rc == 0 and tx_rc == 0 else 1
    finally:
        for proc in (tx, rx):
            if proc is not None and proc.poll() is None:
                terminate_process(proc)
        try:
            os.remove(stop_file)
        except OSError:
            pass


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--role", choices=("coord", "rx", "tx"), default="coord")
    parser.add_argument("--profile", default="fast2x")
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--success-frames", type=int, default=50)
    parser.add_argument("--require-player", action="store_true")
    parser.add_argument("--rx-lead-seconds", type=float, default=5.0)
    parser.add_argument("--file-name", default="")
    parser.add_argument("--tx-serial", default="")
    parser.add_argument("--rx-serial", default="")
    parser.add_argument("--stop-file", default="")
    return parser.parse_args()


def main():
    args = parse_args()
    if args.role == "rx":
        return run_rx(args)
    if args.role == "tx":
        return run_tx(args)
    return run_coordinator(args)


if __name__ == "__main__":
    raise SystemExit(main())
