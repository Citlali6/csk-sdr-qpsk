#!/usr/bin/env python3
"""Probe two SDRs with a low-level GNU Radio power test.

This bypasses the QPSK framing/decoder. One serial transmits a constant complex
waveform while the other captures samples and reports average received power.
"""

import argparse
import math
import os
import subprocess
import sys
import time

import numpy as np
from gnuradio import blocks
from gnuradio import gr
from gnuradio import uhd


def capture_power(rx_serial, freq, samp_rate, gain, nsamps, antenna):
    tb = gr.top_block(catch_exceptions=True)
    src = uhd.usrp_source(
        "serial=%s,num_recv_frames=1024" % rx_serial,
        uhd.stream_args(cpu_format="fc32", args="", channels=[0]),
    )
    src.set_samp_rate(samp_rate)
    src.set_time_unknown_pps(uhd.time_spec(0))
    src.set_center_freq(freq, 0)
    src.set_antenna(antenna, 0)
    src.set_gain(gain, 0)
    head = blocks.head(gr.sizeof_gr_complex, nsamps)
    sink = blocks.vector_sink_c()
    tb.connect(src, head)
    tb.connect(head, sink)
    tb.run()
    data = np.asarray(sink.data(), dtype=np.complex64)
    if data.size == 0:
        return None
    power = float(np.mean(np.abs(data) ** 2))
    peak = float(np.max(np.abs(data)))
    db = 10.0 * math.log10(power + 1e-20)
    return power, db, peak, int(data.size)


def run_tx(tx_serial, freq, samp_rate, gain, amplitude, seconds, antenna):
    tb = gr.top_block(catch_exceptions=True)
    src = blocks.vector_source_c([complex(amplitude, amplitude)] * 4096, True, 1, [])
    sink = uhd.usrp_sink(
        "serial=%s,num_send_frames=1024" % tx_serial,
        uhd.stream_args(cpu_format="fc32", args="", channels=[0]),
        "",
    )
    sink.set_samp_rate(samp_rate)
    sink.set_time_unknown_pps(uhd.time_spec(0))
    sink.set_center_freq(freq, 0)
    sink.set_antenna(antenna, 0)
    sink.set_gain(gain, 0)
    tb.connect(src, sink)
    tb.start()
    try:
        time.sleep(seconds)
    finally:
        tb.stop()
        tb.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--role", choices=("rx", "tx", "pair"), required=True)
    parser.add_argument("--serial", default="")
    parser.add_argument("--tx-serial", default="")
    parser.add_argument("--rx-serial", default="")
    parser.add_argument("--freq", type=float, default=2.0e9)
    parser.add_argument("--samp-rate", type=float, default=1.0e6)
    parser.add_argument("--gain", type=float, default=45.0)
    parser.add_argument("--nsamps", type=int, default=250000)
    parser.add_argument("--seconds", type=float, default=12.0)
    parser.add_argument("--amplitude", type=float, default=0.15)
    parser.add_argument("--rx-antenna", default="TX/RX")
    parser.add_argument("--tx-antenna", default="TX/RX")
    args = parser.parse_args()

    if args.role == "pair":
        if not args.tx_serial or not args.rx_serial:
            parser.error("--role pair requires --tx-serial and --rx-serial")
        script = os.path.abspath(__file__)
        tx_cmd = [
            sys.executable,
            "-u",
            script,
            "--role",
            "tx",
            "--serial",
            args.tx_serial,
            "--freq",
            str(args.freq),
            "--samp-rate",
            str(args.samp_rate),
            "--gain",
            str(args.gain),
            "--seconds",
            str(args.seconds),
            "--amplitude",
            str(args.amplitude),
            "--tx-antenna",
            args.tx_antenna,
        ]
        print("[pair] starting TX %s" % args.tx_serial, flush=True)
        tx = subprocess.Popen(tx_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(3.0)
        print("[pair] capturing RX %s" % args.rx_serial, flush=True)
        result = capture_power(
            args.rx_serial,
            args.freq,
            args.samp_rate,
            args.gain,
            args.nsamps,
            args.rx_antenna,
        )
        if result is None:
            print("[pair] RX produced no samples", flush=True)
            tx.terminate()
            return 1
        power, db, peak, count = result
        print(
            "[pair] rx_serial=%s rx_antenna=%s count=%d power=%.8g power_db=%.2f peak=%.5f"
            % (args.rx_serial, args.rx_antenna, count, power, db, peak),
            flush=True,
        )
        tx_rc = tx.wait(timeout=max(10, int(args.seconds) + 5))
        if tx.stdout is not None:
            for line in tx.stdout:
                print("[pair-tx] " + line.rstrip(), flush=True)
        print("[pair] tx exited %d" % tx_rc, flush=True)
        return 0 if tx_rc == 0 else 1

    if not args.serial:
        parser.error("--serial is required for --role rx/tx")

    if args.role == "rx":
        result = capture_power(args.serial, args.freq, args.samp_rate, args.gain, args.nsamps, args.rx_antenna)
        if result is None:
            print("[rx-power] no samples")
            return 1
        power, db, peak, count = result
        print(
            "[rx-power] serial=%s rx_antenna=%s count=%d power=%.8g power_db=%.2f peak=%.5f"
            % (args.serial, args.rx_antenna, count, power, db, peak),
            flush=True,
        )
        return 0

    print(
        "[tx-power] serial=%s tx_antenna=%s freq=%.0f samp_rate=%.0f gain=%.1f seconds=%.1f"
        % (args.serial, args.tx_antenna, args.freq, args.samp_rate, args.gain, args.seconds),
        flush=True,
    )
    run_tx(args.serial, args.freq, args.samp_rate, args.gain, args.amplitude, args.seconds, args.tx_antenna)
    print("[tx-power] stopped", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
