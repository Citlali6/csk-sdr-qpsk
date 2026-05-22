"""Video playback utilities for QPSK receiver.

Uses the bundled ffplay binary for video playback. No camera capture needed on RX.
"""

import os
import subprocess

from measurements.tools.measurement_analysis import find_tool


def _ffplay():
    return find_tool("ffplay") or "ffplay"


def play_video(path):
    """Launch ffplay to play *path*. Returns immediately (detached process)."""
    ffplay_path = _ffplay()
    cmd = [ffplay_path, "-autoexit", path]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        pass


def stream_play_video(path):
    """Launch ffplay and feed it data from the growing *path* via stdin.

    Returns (ffplay_proc, feeder_thread, stop_event).
    """
    import threading

    ffplay_path = _ffplay()
    try:
        proc = subprocess.Popen(
            [ffplay_path, "-f", "h264", "-infbuf", "-"],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        return None

    stop_ev = threading.Event()

    def _feed():
        import time as _time
        try:
            with open(path, "rb") as src:
                while not stop_ev.is_set():
                    chunk = src.read(4096)
                    if chunk:
                        proc.stdin.write(chunk)
                        proc.stdin.flush()
                    else:
                        _time.sleep(0.05)
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass

    feeder = threading.Thread(target=_feed, daemon=True)
    feeder.start()
    return (proc, feeder, stop_ev)
