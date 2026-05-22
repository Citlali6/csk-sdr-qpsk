#!/usr/bin/env python3
"""Regression checks for endpoint SDR device-address configuration."""

import importlib
import os
import sys
import ast


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_dir_with(filename):
    for root, _dirs, files in os.walk(PROJECT_ROOT):
        if filename in files:
            return root
    raise AssertionError("could not find %s under %s" % (filename, PROJECT_ROOT))


RX_DIR = find_dir_with("qpsk_rx.py")
TX_DIR = find_dir_with("qpsk_tx.py")


def import_from(path, module_name):
    sys.path.insert(0, path)
    try:
        sys.modules.pop(module_name, None)
        return importlib.import_module(module_name)
    finally:
        try:
            sys.path.remove(path)
        except ValueError:
            pass


def clear_endpoint_env():
    for name in (
        "QPSK_TX_SERIAL",
        "QPSK_TX_DEVICE_ADDR",
        "QPSK_TX_ANTENNA",
        "QPSK_RX_SERIAL",
        "QPSK_RX_DEVICE_ADDR",
        "QPSK_RX_ANTENNA",
    ):
        os.environ.pop(name, None)


def test_tx_device_addr_defaults_to_r_board():
    clear_endpoint_env()
    module = import_from(TX_DIR, "qpsk_tx")
    assert module.build_tx_device_addr() == "serial=JIAQSGL,num_send_frames=2048"


def test_rx_device_addr_defaults_to_l_board():
    clear_endpoint_env()
    module = import_from(RX_DIR, "qpsk_rx")
    assert module.build_rx_device_addr() == "serial=LPLWGFG,num_recv_frames=2048"


def test_tx_device_addr_uses_env_override():
    clear_endpoint_env()
    os.environ["QPSK_TX_SERIAL"] = "TXTEST"
    module = import_from(TX_DIR, "qpsk_tx")
    assert module.build_tx_device_addr() == "serial=TXTEST,num_send_frames=2048"


def test_rx_device_addr_uses_env_override():
    clear_endpoint_env()
    os.environ["QPSK_RX_SERIAL"] = "RXTEST"
    module = import_from(RX_DIR, "qpsk_rx")
    assert module.build_rx_device_addr() == "serial=RXTEST,num_recv_frames=2048"


def test_tx_antenna_defaults_to_txrx_port():
    clear_endpoint_env()
    module = import_from(TX_DIR, "qpsk_tx")
    assert module.build_tx_antenna() == "TX/RX"


def test_rx_antenna_defaults_to_rxb_port():
    clear_endpoint_env()
    module = import_from(RX_DIR, "qpsk_rx")
    assert module.build_rx_antenna() == "TX/RX"


def test_tx_antenna_uses_env_override():
    clear_endpoint_env()
    os.environ["QPSK_TX_ANTENNA"] = "TX/RX"
    module = import_from(TX_DIR, "qpsk_tx")
    assert module.build_tx_antenna() == "TX/RX"


def test_rx_antenna_uses_env_override():
    clear_endpoint_env()
    os.environ["QPSK_RX_ANTENNA"] = "RX2"
    module = import_from(RX_DIR, "qpsk_rx")
    assert module.build_rx_antenna() == "RX2"


def test_full_device_addr_override_wins():
    clear_endpoint_env()
    os.environ["QPSK_TX_SERIAL"] = "IGNORED"
    os.environ["QPSK_TX_DEVICE_ADDR"] = "serial=FULLTX,num_send_frames=4096"
    os.environ["QPSK_RX_SERIAL"] = "IGNORED"
    os.environ["QPSK_RX_DEVICE_ADDR"] = "serial=FULLRX,num_recv_frames=4096"
    tx_module = import_from(TX_DIR, "qpsk_tx")
    rx_module = import_from(RX_DIR, "qpsk_rx")
    assert tx_module.build_tx_device_addr() == "serial=FULLTX,num_send_frames=4096"
    assert rx_module.build_rx_device_addr() == "serial=FULLRX,num_recv_frames=4096"


def load_streaming_profile(path):
    with open(path, "r", encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Attribute) and target.attr == "transfer_profiles":
                profiles = ast.literal_eval(node.value)
                return profiles["streaming"]
    raise AssertionError("streaming transfer profile not found in %s" % path)


def test_streaming_profile_has_dual_board_preamble_budget():
    tx_profile = load_streaming_profile(os.path.join(TX_DIR, "qpsk_tx.py"))
    rx_profile = load_streaming_profile(os.path.join(RX_DIR, "qpsk_rx.py"))
    assert tx_profile == rx_profile
    assert tx_profile["frame_rate_factor"] == 1000
    assert tx_profile["n_training_frames"] >= 20000
    assert tx_profile["n_zero_frame"] >= 2400


def main():
    tests = [
        test_tx_device_addr_defaults_to_r_board,
        test_rx_device_addr_defaults_to_l_board,
        test_tx_device_addr_uses_env_override,
        test_rx_device_addr_uses_env_override,
        test_tx_antenna_defaults_to_txrx_port,
        test_rx_antenna_defaults_to_rxb_port,
        test_tx_antenna_uses_env_override,
        test_rx_antenna_uses_env_override,
        test_full_device_addr_override_wins,
        test_streaming_profile_has_dual_board_preamble_budget,
    ]
    for test in tests:
        test()
        print("[pass] %s" % test.__name__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
