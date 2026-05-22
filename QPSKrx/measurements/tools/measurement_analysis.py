"""Analysis helpers for SDR measurement records."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path


def _bit_count(value: int) -> int:
    try:
        return value.bit_count()
    except AttributeError:
        return bin(value).count("1")


def _segment_for_offset(offset: int, total_size: int) -> str:
    if total_size <= 0:
        return "tail"
    first_break = max(1, total_size // 3)
    second_break = max(first_break + 1, (total_size * 2) // 3)
    if offset < first_break:
        return "head"
    if offset < second_break:
        return "middle"
    return "tail"


def _add_range_to_segments(counts: dict[str, int], start: int, end: int, total_size: int) -> None:
    if start is None or end is None or end < start or total_size <= 0:
        return
    first_break = max(1, total_size // 3)
    second_break = max(first_break + 1, (total_size * 2) // 3)
    ranges = [
        ("head", 0, first_break - 1),
        ("middle", first_break, second_break - 1),
        ("tail", second_break, total_size - 1),
    ]
    for name, left, right in ranges:
        overlap_start = max(start, left)
        overlap_end = min(end, right)
        if overlap_end >= overlap_start:
            counts[name] += overlap_end - overlap_start + 1


def _distribution_text(counts: dict[str, int], diff_bytes: int, first_diff: int | None, last_diff: int | None) -> tuple[str, str]:
    if not diff_bytes:
        return "无差异", "前部0字节，中部0字节，尾部0字节。"
    labels = {
        "head": "前部",
        "middle": "中部",
        "tail": "尾部",
    }
    max_segment = max(counts, key=lambda key: counts[key])
    max_count = counts[max_segment]
    if max_count / float(diff_bytes) >= 0.6:
        region = "主要集中在%s" % labels[max_segment]
    else:
        active = [labels[name] for name in ("head", "middle", "tail") if counts[name] > 0]
        region = "分散在" + "/".join(active)
    detail = (
        "前部%d字节，中部%d字节，尾部%d字节；首个差异偏移%s，最后差异偏移%s。"
        % (
            counts["head"],
            counts["middle"],
            counts["tail"],
            "-" if first_diff is None else first_diff,
            "-" if last_diff is None else last_diff,
        )
    )
    return region, detail


def analyze_file_difference(source_file: str, output_file: str, chunk_size: int = 1024 * 1024) -> dict:
    result = {
        "diff_bytes": None,
        "byte_error_rate": None,
        "bit_error_rate_proxy": None,
        "first_diff_offset": None,
        "last_diff_offset": None,
        "diff_span_bytes": None,
        "diff_region": None,
        "diff_region_detail": None,
        "diff_head_bytes": None,
        "diff_middle_bytes": None,
        "diff_tail_bytes": None,
    }
    if not source_file or not output_file:
        return result
    if not os.path.isfile(source_file) or not os.path.isfile(output_file):
        return result

    source_size = os.path.getsize(source_file)
    output_size = os.path.getsize(output_file)
    compare_size = min(source_size, output_size)
    total_size = max(source_size, output_size)
    if total_size <= 0:
        result.update({
            "diff_bytes": 0,
            "byte_error_rate": 0.0,
            "bit_error_rate_proxy": 0.0,
            "diff_span_bytes": 0,
            "diff_region": "无差异",
            "diff_region_detail": "空文件无差异。",
            "diff_head_bytes": 0,
            "diff_middle_bytes": 0,
            "diff_tail_bytes": 0,
        })
        return result

    diff_bytes = abs(source_size - output_size)
    bit_errors = diff_bytes * 8
    first_diff = compare_size if source_size != output_size else None
    last_diff = total_size - 1 if source_size != output_size else None
    segment_counts = {"head": 0, "middle": 0, "tail": 0}
    if source_size != output_size:
        _add_range_to_segments(segment_counts, compare_size, total_size - 1, total_size)

    offset = 0
    with open(source_file, "rb") as source, open(output_file, "rb") as output:
        while offset < compare_size:
            source_chunk = source.read(chunk_size)
            output_chunk = output.read(chunk_size)
            if not source_chunk and not output_chunk:
                break
            for index, (source_byte, output_byte) in enumerate(zip(source_chunk, output_chunk)):
                if source_byte != output_byte:
                    absolute = offset + index
                    diff_bytes += 1
                    bit_errors += _bit_count(source_byte ^ output_byte)
                    if first_diff is None:
                        first_diff = absolute
                    last_diff = absolute
                    segment_counts[_segment_for_offset(absolute, total_size)] += 1
            offset += min(len(source_chunk), len(output_chunk))

    diff_span = None
    if first_diff is not None and last_diff is not None:
        diff_span = int(last_diff - first_diff + 1)
    diff_region, diff_region_detail = _distribution_text(segment_counts, int(diff_bytes), first_diff, last_diff)
    result.update({
        "diff_bytes": int(diff_bytes),
        "byte_error_rate": diff_bytes / float(total_size),
        "bit_error_rate_proxy": bit_errors / float(total_size * 8),
        "first_diff_offset": first_diff,
        "last_diff_offset": last_diff,
        "diff_span_bytes": diff_span,
        "diff_region": diff_region,
        "diff_region_detail": diff_region_detail,
        "diff_head_bytes": int(segment_counts["head"]),
        "diff_middle_bytes": int(segment_counts["middle"]),
        "diff_tail_bytes": int(segment_counts["tail"]),
    })
    return result


def find_tool(name: str) -> str | None:
    local_ffmpeg_dir = Path(__file__).resolve().parent / "ffmpeg"
    local_candidates = [
        local_ffmpeg_dir / "bin" / ("%s.exe" % name),
        *local_ffmpeg_dir.glob("*/bin/%s.exe" % name),
        *local_ffmpeg_dir.glob("*/*/bin/%s.exe" % name),
    ]
    for path in local_candidates:
        if path.is_file():
            return str(path)

    found = shutil.which(name)
    if found:
        return found
    candidates = [
        Path.home() / ".conda" / "envs" / "qpsk-radio" / "Library" / "bin" / ("%s.exe" % name),
        Path("D:/ProgramData/anaconda3/envs/qpsk-radio/Library/bin") / ("%s.exe" % name),
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def run_command(command: list[str], timeout: int = 600) -> tuple[int, str]:
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return completed.returncode, (completed.stdout or "") + "\n" + (completed.stderr or "")


def probe_duration(path: str) -> float | None:
    if not path or not os.path.isfile(path):
        return None
    ffprobe = find_tool("ffprobe")
    if not ffprobe:
        return None
    code, output = run_command([
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        path,
    ], timeout=60)
    if code != 0:
        return None
    try:
        return float(output.strip().splitlines()[0])
    except (IndexError, ValueError):
        return None


def ffmpeg_supports_vmaf() -> bool:
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        return False
    try:
        code, output = run_command([ffmpeg, "-hide_banner", "-filters"], timeout=60)
    except Exception:
        return False
    return code == 0 and "libvmaf" in output


def _parse_metric(pattern: str, output: str) -> float | None:
    matches = re.findall(pattern, output)
    if not matches:
        return None
    try:
        return float(matches[-1])
    except ValueError:
        return None


def compute_video_quality(source_file: str, output_file: str, include_vmaf: bool = True) -> dict:
    playable_duration = probe_duration(output_file)
    result = {
        "psnr_avg": None,
        "ssim_all": None,
        "vmaf": None,
        "playable_duration_seconds": playable_duration,
        "video_quality_notes": "",
    }
    if not source_file or not output_file:
        result["video_quality_notes"] = "缺少源文件或输出文件路径"
        return result
    if not os.path.isfile(source_file) or not os.path.isfile(output_file):
        result["video_quality_notes"] = "源文件或输出文件不存在"
        return result

    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        result["video_quality_notes"] = "未找到 ffmpeg，无法计算 PSNR/SSIM/VMAF"
        return result

    notes = []
    if playable_duration is None:
        notes.append("可播放时长未获取")
    psnr_cmd = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-i",
        output_file,
        "-i",
        source_file,
        "-lavfi",
        "[0:v][1:v]psnr",
        "-f",
        "null",
        "-",
    ]
    code, output = run_command(psnr_cmd)
    if code == 0:
        result["psnr_avg"] = _parse_metric(r"average:([0-9.+\-eEinfINF]+)", output)
    else:
        notes.append("PSNR计算失败")

    ssim_cmd = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-i",
        output_file,
        "-i",
        source_file,
        "-lavfi",
        "[0:v][1:v]ssim",
        "-f",
        "null",
        "-",
    ]
    code, output = run_command(ssim_cmd)
    if code == 0:
        result["ssim_all"] = _parse_metric(r"All:([0-9.+\-eE]+)", output)
    else:
        notes.append("SSIM计算失败")

    if include_vmaf:
        if ffmpeg_supports_vmaf():
            vmaf_cmd = [
                ffmpeg,
                "-nostdin",
                "-hide_banner",
                "-i",
                output_file,
                "-i",
                source_file,
                "-lavfi",
                "[0:v][1:v]libvmaf",
                "-f",
                "null",
                "-",
            ]
            code, output = run_command(vmaf_cmd)
            if code == 0:
                result["vmaf"] = _parse_metric(r"VMAF score:\s*([0-9.+\-eE]+)", output)
            else:
                notes.append("VMAF计算失败")
        else:
            notes.append("VMAF未测: 当前ffmpeg未启用libvmaf滤镜")

    result["video_quality_notes"] = "; ".join(notes)
    return result
