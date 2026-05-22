"""Webcam capture and playback utilities for QPSK SDR transmission.

Uses the bundled ffmpeg/ffplay binaries for camera enumeration, video
capture, and playback.  No extra Python packages needed.
"""

import os
import subprocess
import tempfile
from datetime import datetime

from measurements.tools.measurement_analysis import find_tool

# Windows console may use GBK, but ffmpeg prints UTF-8 / ASCII.
_ENCODING = "utf-8"
_ENCODING_ERRORS = "replace"


def _ffmpeg():
    return find_tool("ffmpeg") or "ffmpeg"


def _ffplay():
    return find_tool("ffplay") or "ffplay"


def _run_ffmpeg(cmd, timeout):
    """Run ffmpeg with consistent encoding handling."""
    return subprocess.run(
        cmd,
        capture_output=True,
        encoding=_ENCODING,
        errors=_ENCODING_ERRORS,
        timeout=timeout,
    )


def enumerate_cameras():
    """Return a list of available dshow camera device names on Windows.

    Parses the output of ``ffmpeg -list_devices true -f dshow -i dummy``.
    Returns an empty list on failure or if no cameras are found.
    """
    ffmpeg_path = _ffmpeg()
    cmd = [
        ffmpeg_path,
        "-list_devices", "true",
        "-f", "dshow",
        "-i", "dummy",
    ]
    try:
        proc = _run_ffmpeg(cmd, timeout=15)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []

    output = proc.stderr or ""
    cameras = []
    for line in output.splitlines():
        stripped = line.strip()
        # ffmpeg >=8 format:  [in#0 @ ...] "Camera Name" (video)
        if '(audio)' in stripped:
            continue
        if '(video)' not in stripped and '(none)' not in stripped:
            continue
        if 'Alternative name' in stripped:
            continue
        if '"' in stripped:
            start = stripped.index('"') + 1
            end = stripped.index('"', start)
            name = stripped[start:end]
            if name and name not in cameras:
                if "audio" in name.lower() and "camera" not in name.lower():
                    continue
                cameras.append(name)
    return cameras


def capture_webcam_clip(output_path, camera_name, duration_sec):
    """Capture *duration_sec* seconds from *camera_name* and save as MP4.

    Returns ``True`` on success, ``(False, error_message)`` on failure.
    """
    ffmpeg_path = _ffmpeg()
    cmd = [
        ffmpeg_path,
        "-f", "dshow",
        "-i", "video=%s" % camera_name,
        "-t", str(duration_sec),
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        output_path,
        "-y",
    ]
    try:
        proc = _run_ffmpeg(cmd, timeout=duration_sec + 30)
    except subprocess.TimeoutExpired:
        return (False, "录制超时（%d 秒）" % (duration_sec + 30))
    except FileNotFoundError:
        return (False, "找不到 ffmpeg，请确认 measurements/tools/ffmpeg 目录完整。")

    if proc.returncode != 0:
        stderr = proc.stderr or ""
        error_lines = [l for l in stderr.splitlines() if l.strip()]
        last_lines = error_lines[-5:] if len(error_lines) >= 5 else error_lines
        detail = "; ".join(l.strip() for l in last_lines)
        return (False, "ffmpeg 返回码 %d: %s" % (proc.returncode, detail))

    if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
        return (False, "录制完成但未生成有效文件。")

    return True


def play_video(path):
    """Launch ffplay to play *path*.  Returns immediately (detached process)."""
    ffplay_path = _ffplay()
    cmd = [ffplay_path, "-autoexit", path]
    try:
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        pass


def generate_temp_filename(base_dir):
    """Return a path like ``base_dir/webcam_capture_20260515_143052.mp4``."""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join(base_dir, "webcam_capture_%s.mp4" % ts)


def stream_play_video(path):
    """Launch ffplay and feed it data from the growing *path* via stdin.

    Returns (ffplay_proc, feeder_thread, stop_event).
    The feeder reads new data from *path* and writes it to ffplay's stdin.
    When *stop_event* is set, stdin is closed and ffplay exits.
    """
    import threading, time as _time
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


def start_streaming_ffmpeg(queue, stop_event, camera_name, output_path=None,
                           scale="320:240", fps=15, bitrate="500k",
                           maxrate="550k", bufsize="1000k"):
    """Launch ffmpeg to capture from *camera_name* and stream encoded data.

    Runs in a background thread.  Reads raw H.264 from ffmpeg stdout
    and pushes chunks into *queue* until *stop_event* is set.
    """
    ffmpeg_path = _ffmpeg()
    cmd = [
        ffmpeg_path,
        "-f", "dshow",
        "-i", "video=%s" % camera_name,
        "-vf", "scale=%s,fps=%d" % (scale, fps),
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "zerolatency",
        "-b:v", bitrate,
        "-maxrate", maxrate,
        "-bufsize", bufsize,
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
        "-bsf:v", "h264_mp4toannexb",
        "-f", "h264",
        "pipe:1",
        "-y",
    ]

    proc = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=4096,
        )
        while not stop_event.is_set():
            chunk = proc.stdout.read(4096)
            if not chunk:
                break
            queue.put(chunk)
        # Capture any stderr after stdout closed (ffmpeg errors)
        stderr_tail = proc.stderr.read(4096)
        if stderr_tail:
            print("[ffmpeg] " + stderr_tail.decode('utf-8', errors='replace')[:500])
    except Exception as e:
        print("[ffmpeg] Exception: %s" % e)
    finally:
        if proc is not None:
            try:
                proc.stdout.close()
                proc.stderr.close()
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except Exception:
                    pass
        queue.put(None)
