#!/usr/bin/env python3
"""Regression checks for original video names in received output filenames."""

import os
import sys


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_dir_with(filename):
    for root, _dirs, files in os.walk(PROJECT_ROOT):
        if filename in files:
            return root
    raise AssertionError("could not find %s" % filename)


TX_DIR = find_dir_with("qpsk_tx.py")
RX_DIR = find_dir_with("qpsk_rx.py")


def bits_from_bytes(data):
    bits = []
    for byte in data:
        for shift in range(7, -1, -1):
            bits.append((byte >> shift) & 1)
    return bits


def test_tx_header_carries_source_basename():
    sys.path.insert(0, TX_DIR)
    try:
        import qpsk_tx_rx_with_uhd_epy_block_1 as tx_block
    finally:
        sys.path.remove(TX_DIR)

    block = tx_block.epb_blk(payload_data_len=72, repet=3)
    block.file_path = os.path.join("input", "sample video.mkv")
    block.file_size = 1234
    block.file_crc32 = 0xAABBCCDD

    frame = block._make_header_frame()
    payload_start = len(block.preamble) + 4 * block.repet
    payload = frame[payload_start:]

    assert payload[:8] == bytes([0, 0, 4, 210, 0xAA, 0xBB, 0xCC, 0xDD])
    assert payload[8:12] == b"QFN1"
    name_len = payload[12]
    assert payload[13:13 + name_len] == b"sample video.mkv"


def test_rx_decodes_source_basename_from_repeated_header():
    sys.path.insert(0, RX_DIR)
    try:
        import qpsk_tx_rx_with_uhd_epy_block_0 as rx_block
    finally:
        sys.path.remove(RX_DIR)

    block = rx_block.blk_cal_error(
        preamble=[0xAC, 0xDD, 0xA4, 0xE2, 0xF2, 0x8C, 0x20, 0xFC],
        payload_data_len=72,
        repet=3,
        file_name=None,
    )
    payload = (
        bytes([0, 0, 4, 210, 0xAA, 0xBB, 0xCC, 0xDD])
        + b"QFN1"
        + bytes([16])
        + b"sample video.mkv"
    )
    payload += bytes([0x55]) * (72 * 3 - len(payload))

    for _ in range(10):
        block.file_info_bits.extend(bits_from_bytes(payload[:8]))
        block.file_info_payload_bits.extend(bits_from_bytes(payload))
        block.try_decode_file_info()

    assert block.file_info_len == 1234
    assert block.file_info_crc == 0xAABBCCDD
    assert block.transmitted_file_name == "sample video.mkv"


def test_rx_output_path_includes_source_basename():
    sys.path.insert(0, RX_DIR)
    try:
        import qpsk_rx
    finally:
        sys.path.remove(RX_DIR)

    current = os.path.join(RX_DIR, "output", "output_received_20260520_120000.dat")
    renamed = qpsk_rx.build_named_received_output_path(current, r"C:\videos\sample video.mkv")
    assert os.path.basename(renamed) == "output_received_20260520_120000_sample video.mkv"


def main():
    tests = [
        test_tx_header_carries_source_basename,
        test_rx_decodes_source_basename_from_repeated_header,
        test_rx_output_path_includes_source_basename,
    ]
    for test in tests:
        test()
        print("[pass] %s" % test.__name__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
