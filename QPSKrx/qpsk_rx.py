#!/usr/bin/env python3
# -*- coding: utf-8 -*-

#
# SPDX-License-Identifier: GPL-3.0
#
# GNU Radio Python Flow Graph
# Title: qpsk_rx
# GNU Radio version: 3.10.12.0

from PyQt5 import Qt, QtCore
from gnuradio import qtgui, blocks, digital, gr, uhd
from gnuradio.filter import firdes
import sys, signal, os, time, threading
from datetime import datetime
import qpsk_tx_rx_with_uhd_epy_block_0 as epy_block_0  # RX decoder
import sip
from measurements.tools.measurement_store import (
    MeasurementStore,
    compute_crc32,
    crc_text,
    now_text,
)
from measurements.tools.measurement_analysis import (
    analyze_file_difference,
    compute_video_quality,
)
from measurements.tools.webcam_capture import stream_play_video, play_video


def build_rx_device_addr():
    device_addr = os.environ.get("QPSK_RX_DEVICE_ADDR", "").strip()
    if device_addr:
        return device_addr
    serial = os.environ.get("QPSK_RX_SERIAL", "LPLWGFG").strip() or "LPLWGFG"
    return "serial=%s,num_recv_frames=2048" % serial


def build_rx_antenna():
    return os.environ.get("QPSK_RX_ANTENNA", "TX/RX").strip() or "TX/RX"


def sanitize_received_basename(name):
    name = os.path.basename(str(name or "")).strip()
    invalid = '<>:"/\\|?*'
    cleaned = "".join("_" if ord(ch) < 32 or ch in invalid else ch for ch in name)
    return cleaned.strip(" .")


def unique_output_path(path):
    if not os.path.exists(path):
        return path
    root, ext = os.path.splitext(path)
    for idx in range(2, 10000):
        candidate = "%s_%d%s" % (root, idx, ext)
        if not os.path.exists(candidate):
            return candidate
    raise RuntimeError("could not find unique output path for %s" % path)


def build_named_received_output_path(current_output_path, transmitted_name):
    safe_name = sanitize_received_basename(transmitted_name)
    if not current_output_path or not safe_name:
        return current_output_path
    directory = os.path.dirname(current_output_path)
    current_stem = os.path.splitext(os.path.basename(current_output_path))[0]
    return unique_output_path(os.path.join(directory, "%s_%s" % (current_stem, safe_name)))


class MeasurementMetricWorker(QtCore.QObject):
    finished = QtCore.pyqtSignal(dict)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, record):
        super().__init__()
        self.record = dict(record)

    @QtCore.pyqtSlot()
    def run(self):
        try:
            updates = analyze_file_difference(
                self.record.get("source_file"),
                self.record.get("output_file"),
            )
            updates.update(compute_video_quality(
                self.record.get("source_file"),
                self.record.get("output_file"),
            ))
            self.finished.emit(updates)
        except Exception as exc:
            self.failed.emit(str(exc))



class qpsk_rx(gr.top_block, Qt.QWidget):

    def __init__(self):
        gr.top_block.__init__(self, "qpsk_rx", catch_exceptions=True)
        Qt.QWidget.__init__(self)
        self.setWindowTitle("SDR 视频接收控制台")
        qtgui.util.check_set_qss()
        try:
            self.setWindowIcon(Qt.QIcon.fromTheme('gnuradio-grc'))
        except BaseException as exc:
            print(f"Qt GUI: Could not set Icon: {str(exc)}", file=sys.stderr)
        self.top_scroll_layout = Qt.QVBoxLayout()
        self.setLayout(self.top_scroll_layout)
        self.top_scroll = Qt.QScrollArea()
        self.top_scroll.setFrameStyle(Qt.QFrame.NoFrame)
        self.top_scroll_layout.addWidget(self.top_scroll)
        self.top_scroll.setWidgetResizable(True)
        self.top_widget = Qt.QWidget()
        self.top_scroll.setWidget(self.top_widget)
        self.top_layout = Qt.QVBoxLayout(self.top_widget)
        self.top_layout.setContentsMargins(16, 14, 16, 16)
        self.top_layout.setSpacing(12)
        self.setStyleSheet("""
            QWidget { background: #f5f7f4; color: #20242c; font-size: 10pt; }
            QLabel { color: #20242c; }
            QLabel#TransferTitle { font-size: 18pt; font-weight: 700; color: #10243f; }
            QLabel#TransferSubtitle { color: #59677c; }
            QFrame#ControlCard, QFrame#ProgressCard {
                background: #ffffff;
                border: 1px solid #d6dedb;
                border-radius: 10px;
            }
            QLabel#SectionTitle {
                color: #23484b;
                font-size: 12pt;
                font-weight: 700;
            }
            QLabel#OutputPathLabel {
                color: #59677c;
                background: #f0f5f3;
                border: 1px solid #dce6e2;
                border-radius: 7px;
                padding: 8px;
            }
            QPushButton {
                background: #2f6f73;
                color: #ffffff;
                border: 0;
                border-radius: 8px;
                padding: 10px 16px;
                font-weight: 600;
            }
            QPushButton:hover { background: #285f63; }
            QPushButton:disabled { background: #aab4b2; }
            QPushButton#PrimaryAction {
                background: #c55f2b;
                font-size: 13pt;
                border-radius: 10px;
            }
            QPushButton#PrimaryAction:hover { background: #a94f22; }
            QPushButton#SecondaryAction { background: #345e8a; }
            QPushButton#SecondaryAction:hover { background: #2d5076; }
            QPushButton#GhostAction {
                background: #e9f0ee;
                color: #244246;
                border: 1px solid #cbd8d5;
            }
            QPushButton#GhostAction:hover { background: #dfe9e6; }
            QComboBox, QLineEdit {
                background: #ffffff;
                border: 1px solid #cdd7d4;
                border-radius: 7px;
                padding: 8px;
            }
            QScrollArea { border: 0; background: transparent; }
        """)
        transfer_header = Qt.QWidget()
        transfer_header_layout = Qt.QVBoxLayout(transfer_header)
        transfer_header_layout.setContentsMargins(0, 0, 0, 0)
        transfer_title = Qt.QLabel("SDR 视频接收控制台")
        transfer_title.setObjectName("TransferTitle")
        transfer_subtitle = Qt.QLabel("调整增益和接收模式后点击开始监听；实时测量报告在独立工作台中查看。")
        transfer_subtitle.setObjectName("TransferSubtitle")
        transfer_subtitle.setWordWrap(True)
        transfer_header_layout.addWidget(transfer_title)
        transfer_header_layout.addWidget(transfer_subtitle)
        self.top_layout.addWidget(transfer_header)
        self.control_card = Qt.QFrame()
        self.control_card.setObjectName("ControlCard")
        self.control_card_layout = Qt.QVBoxLayout(self.control_card)
        self.control_card_layout.setContentsMargins(14, 14, 14, 14)
        self.control_card_layout.setSpacing(10)
        control_title = Qt.QLabel("接收控制")
        control_title.setObjectName("SectionTitle")
        self.control_card_layout.addWidget(control_title)
        self.top_grid_layout = Qt.QGridLayout()
        self.top_grid_layout.setHorizontalSpacing(12)
        self.top_grid_layout.setVerticalSpacing(12)
        self.control_card_layout.addLayout(self.top_grid_layout)
        self.top_layout.addWidget(self.control_card)

        self.settings = Qt.QSettings("gnuradio/flowgraphs", "qpsk_rx")

        try:
            geometry = self.settings.value("geometry")
            if geometry:
                self.restoreGeometry(geometry)
        except BaseException as exc:
            print(f"Qt GUI: Could not restore geometry: {str(exc)}", file=sys.stderr)
        self.flowgraph_started = threading.Event()

        ##################################################
        # Variables
        ##################################################
        self.uhd_device_addr = uhd_device_addr = build_rx_device_addr()
        self.rx_antenna = rx_antenna = build_rx_antenna()
        self.project_dir = project_dir = os.path.dirname(os.path.abspath(__file__))
        self.input_dir = input_dir = os.path.join(project_dir, "input")
        self.output_dir = output_dir = os.path.join(project_dir, "output")
        self.source_videos_dir = source_videos_dir = os.path.join(project_dir, "source_videos")
        self.measurements_dir = measurements_dir = os.path.join(project_dir, "measurements")
        os.makedirs(input_dir, exist_ok=True)
        os.makedirs(output_dir, exist_ok=True)
        os.makedirs(source_videos_dir, exist_ok=True)
        self.measurement_store = MeasurementStore(measurements_dir)
        self.current_measurement = None
        self.pending_measurement = None
        self.metric_thread = None
        self.metric_worker = None
        self.history_backfill_done = False
        self.updating_history_selection = False
        self.preamble = preamble = [0xac, 0xdd, 0xa4, 0xe2, 0xf2, 0x8c, 0x20, 0xfc]
        self.transfer_profiles = {
            "compat": {
                "label": "原始兼容",
                "payload_data_len": 36,
                "repet": 3,
                "frame_rate_factor": 250,
                "n_zero_frame": 1200,
                "n_training_frames": 8000,
                "n_tail_replays": 1,
            },
            "fast2x": {
                "label": "高速模式",
                "payload_data_len": 72,
                "repet": 3,
                "frame_rate_factor": 1000,
                "n_zero_frame": 2400,
                "n_training_frames": 20000,
                "n_tail_replays": 3,
            },
            "webcam": {
                "label": "摄像头采集",
                "payload_data_len": 72,
                "repet": 3,
                "frame_rate_factor": 1000,
                "n_zero_frame": 2400,
                "n_training_frames": 20000,
                "n_tail_replays": 3,
                "_webcam": True,
            },
            "streaming": {
                "label": "实时摄像头",
                "payload_data_len": 72,
                "repet": 3,
                "frame_rate_factor": 1000,
                "n_zero_frame": 2400,
                "n_training_frames": 20000,
                "n_tail_replays": 3,
                "_streaming": True,
            },
        }
        self.receive_profile_key = "fast2x"
        self.selected_transfer_profile_key = "fast2x"
        selected_profile = self.transfer_profiles[self.receive_profile_key]
        self.payload_data_len = payload_data_len = selected_profile["payload_data_len"]
        self.repet = repet = selected_profile["repet"]
        self.frame_rate_factor = frame_rate_factor = selected_profile["frame_rate_factor"]
        self.n_zero_frame = n_zero_frame = selected_profile["n_zero_frame"]
        self.n_training_frames = n_training_frames = selected_profile["n_training_frames"]
        self.n_tail_replays = n_tail_replays = selected_profile["n_tail_replays"]
        self.one_frame_data = one_frame_data = len(preamble)+4*repet+(payload_data_len)*repet
        self.bit_rate = bit_rate = frame_rate_factor*one_frame_data*8
        self.symbol_rate = symbol_rate = bit_rate/2
        self.sps = sps = 4
        self.qpsk = qpsk = digital.constellation_rect([0.707+0.707j, -0.707+0.707j, -0.707-0.707j, 0.707-0.707j], [0, 1, 2, 3],
        4, 2, 2, 1, 1).base()
        self.nfilts = nfilts = 32
        self.variable_adaptive_algorithm = variable_adaptive_algorithm = digital.adaptive_algorithm_cma( qpsk, 0.001, 4).base()
        self.rx_gain = rx_gain = 45
        self.samp_rate_after_constellation = samp_rate_after_constellation = symbol_rate*sps
        self.rrc_taps = rrc_taps = firdes.root_raised_cosine(nfilts, nfilts, 1.0/float(sps), 0.35, 11*sps*nfilts)
        self.phase_bw = phase_bw = 0.125  # wider lock range for cross-board clock offset
        self.freq = freq = 2.0e9
        self.excess_bw = excess_bw = 0.35
        self.bandwidth = bandwidth = symbol_rate*1.2
        self.listening = False
        self.output_file_name = None

        ##################################################
        # Blocks
        ##################################################

        self._rx_gain_range = qtgui.Range(0, 70, 1, 45, 200)
        self._rx_gain_win = qtgui.RangeWidget(self._rx_gain_range, self.set_rx_gain, "RX Gain", "counter_slider", int, QtCore.Qt.Horizontal)
        self._rx_gain_win.setMinimumHeight(46)
        self.top_grid_layout.addWidget(self._rx_gain_win, 0, 0, 1, 4)

        self.reset_rx_gain_btn = Qt.QPushButton("重置 45")
        self.reset_rx_gain_btn.setObjectName("GhostAction")
        self.reset_rx_gain_btn.setMinimumHeight(46)
        self.reset_rx_gain_btn.clicked.connect(lambda: self.set_rx_gain(45))
        self.top_grid_layout.addWidget(self.reset_rx_gain_btn, 0, 4, 1, 1)

        self.uhd_usrp_source_0_0 = uhd.usrp_source(
            uhd_device_addr,
            uhd.stream_args(
                cpu_format="fc32",
                args='',
                channels=list(range(0,1)),
            ),
        )
        self.uhd_usrp_source_0_0.set_samp_rate(samp_rate_after_constellation)
        self.uhd_usrp_source_0_0.set_time_unknown_pps(uhd.time_spec(0))

        self.uhd_usrp_source_0_0.set_center_freq(int(freq), 0)
        self.uhd_usrp_source_0_0.set_antenna(rx_antenna, 0)
        self.uhd_usrp_source_0_0.set_gain(rx_gain, 0)
        self.epy_block_0 = epy_block_0.blk_cal_error(preamble=preamble, payload_data_len=payload_data_len, risks=0.22, repet=repet, file_name=None, debug=False)
        self.digital_pfb_clock_sync_xxx_0 = digital.pfb_clock_sync_ccf(sps, (2*3.14/100.0), rrc_taps, nfilts, 0, 0.5, 2)
        self.digital_map_bb_0 = digital.map_bb([0,1,2,3])
        self.digital_linear_equalizer_0 = digital.linear_equalizer(15, 2, variable_adaptive_algorithm, True, [ ], 'corr_est')
        self.digital_diff_decoder_bb_0 = digital.diff_decoder_bb(4, digital.DIFF_DIFFERENTIAL)
        self.digital_costas_loop_cc_0 = digital.costas_loop_cc(phase_bw, 4, False)
        self.digital_constellation_decoder_cb_0 = digital.constellation_decoder_cb(qpsk)
        self.blocks_unpack_k_bits_bb_0 = blocks.unpack_k_bits_bb(2)

        # Row 1: Frequency
        self.freq_label = Qt.QLabel("中心频率 (Hz)")
        self.freq_input = Qt.QLineEdit(str(int(self.freq)))
        self.freq_input.setMinimumHeight(44)
        self.freq_input.editingFinished.connect(self.on_freq_changed)
        self.top_grid_layout.addWidget(self.freq_label, 1, 0, 1, 1)
        self.top_grid_layout.addWidget(self.freq_input, 1, 1, 1, 4)

        # Row 2: Receive mode selector
        self.transfer_profile_label = Qt.QLabel("接收模式")
        self.transfer_profile_combo = Qt.QComboBox()
        for profile_key, profile in self.transfer_profiles.items():
            self.transfer_profile_combo.addItem(profile["label"], profile_key)
        self.transfer_profile_combo.setCurrentIndex(self.transfer_profile_combo.findData(self.receive_profile_key))
        self.transfer_profile_combo.currentIndexChanged.connect(self.on_transfer_profile_changed)
        self.transfer_profile_hint = Qt.QLabel()
        self.transfer_profile_hint.setObjectName("TransferSubtitle")
        self.transfer_profile_hint.setWordWrap(True)
        self.update_transfer_profile_hint()
        self.top_grid_layout.addWidget(self.transfer_profile_label, 2, 0, 1, 1)
        self.top_grid_layout.addWidget(self.transfer_profile_combo, 2, 1, 1, 2)
        self.top_grid_layout.addWidget(self.transfer_profile_hint, 2, 3, 1, 2)

        # Row 3: Listen button + measurement
        self.listen_button = Qt.QPushButton("开始监听")
        self.listen_button.setObjectName("PrimaryAction")
        self.listen_button.setMinimumHeight(92)
        self.listen_button.clicked.connect(self.toggle_listening)
        self.open_measurement_button = Qt.QPushButton("打开测量工作台")
        self.open_measurement_button.setObjectName("SecondaryAction")
        self.open_measurement_button.clicked.connect(self.show_measurement_window)
        self.open_measurement_button.setMinimumHeight(44)
        self.top_grid_layout.addWidget(self.listen_button, 3, 0, 1, 4)
        self.top_grid_layout.addWidget(self.open_measurement_button, 3, 4, 1, 1)

        # Row 4: Link status
        self.link_status_label = Qt.QLabel("链路状态: 未开始监听")
        self.link_status_label.setStyleSheet(
            "background: #f0f5f3; border: 1px solid #dce6e2; "
            "border-radius: 7px; padding: 10px;")
        self.link_status_label.setWordWrap(True)
        self.top_grid_layout.addWidget(self.link_status_label, 4, 0, 1, 5)

        # Row 5: Output path
        self.output_path_label = Qt.QLabel("输出文件: 等待接收...")
        self.output_path_label.setObjectName("OutputPathLabel")
        self.output_path_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.top_grid_layout.addWidget(self.output_path_label, 5, 0, 1, 5)

        # Progress display
        self.process = qtgui.number_sink(
            gr.sizeof_float,
            0,
            qtgui.NUM_GRAPH_HORIZ,
            1,
            None # parent
        )
        self.process.set_update_time(0.10)
        self.process.set_title('接收进度')

        labels = ['', '', '', '', '',
            '', '', '', '', '']
        units = ['%', '', '', '', '',
            '', '', '', '', '']
        colors = [("blue", "red"), ("black", "black"), ("black", "black"), ("black", "black"), ("black", "black"),
            ("black", "black"), ("black", "black"), ("black", "black"), ("black", "black"), ("black", "black")]
        factor = [1, 1, 1, 1, 1,
            1, 1, 1, 1, 1]

        for i in range(1):
            self.process.set_min(i, 0)
            self.process.set_max(i, 100)
            self.process.set_color(i, colors[i][0], colors[i][1])
            if len(labels[i]) == 0:
                self.process.set_label(i, "进度")
            else:
                self.process.set_label(i, labels[i])
            self.process.set_unit(i, units[i])
            self.process.set_factor(i, factor[i])

        self.process.enable_autoscale(False)
        self._process_win = sip.wrapinstance(self.process.qwidget(), Qt.QWidget)
        self._process_win.setMinimumHeight(150)
        self._process_win.setMinimumWidth(900)
        self.progress_card = Qt.QFrame()
        self.progress_card.setObjectName("ProgressCard")
        progress_layout = Qt.QVBoxLayout(self.progress_card)
        progress_layout.setContentsMargins(14, 12, 14, 14)
        progress_layout.setSpacing(8)
        progress_title = Qt.QLabel("接收进度")
        progress_title.setObjectName("SectionTitle")
        progress_hint = Qt.QLabel("解码器自动检测 preamble 并重建文件。进度在检测到文件信息后开始更新。")
        progress_hint.setObjectName("TransferSubtitle")
        progress_hint.setWordWrap(True)
        progress_layout.addWidget(progress_title)
        progress_layout.addWidget(progress_hint)
        progress_layout.addWidget(self._process_win)
        self.top_layout.addWidget(self.progress_card)

        # Column stretch for grid
        for c in range(0, 5):
            self.top_grid_layout.setColumnStretch(c, 1)

        self.build_measurement_panel()

        ##################################################
        # Connections
        ##################################################
        self.connect((self.uhd_usrp_source_0_0, 0), (self.digital_pfb_clock_sync_xxx_0, 0))
        self.connect((self.digital_pfb_clock_sync_xxx_0, 0), (self.digital_linear_equalizer_0, 0))
        self.connect((self.digital_linear_equalizer_0, 0), (self.digital_costas_loop_cc_0, 0))
        self.connect((self.digital_costas_loop_cc_0, 0), (self.digital_constellation_decoder_cb_0, 0))
        self.connect((self.digital_constellation_decoder_cb_0, 0), (self.digital_diff_decoder_bb_0, 0))
        self.connect((self.digital_diff_decoder_bb_0, 0), (self.digital_map_bb_0, 0))
        self.connect((self.digital_map_bb_0, 0), (self.blocks_unpack_k_bits_bb_0, 0))
        self.connect((self.blocks_unpack_k_bits_bb_0, 0), (self.epy_block_0, 0))
        self.connect((self.epy_block_0, 0), (self.process, 0))

    # ── Profile methods ──────────────────────────────────────────────

    def current_transfer_profile(self):
        return self.transfer_profiles.get(self.receive_profile_key, self.transfer_profiles["compat"])

    def transfer_profile_hint_text(self):
        profile = self.current_transfer_profile()
        if profile.get("_webcam"):
            return "从 SDR 信号接收摄像头采集内容。使用高速传输参数。"
        if profile.get("_streaming"):
            return "从 SDR 信号接收实时摄像头流。320×240·15fps·~500kbps。"
        one_frame_data = len(self.preamble) + 4*profile["repet"] + profile["payload_data_len"]*profile["repet"]
        bit_rate = profile["frame_rate_factor"] * one_frame_data * 8
        sample_rate = bit_rate / 2 * self.sps
        payload_rate = profile["frame_rate_factor"] * profile["payload_data_len"]
        return (
            "有效吞吐约 %.1f KiB/s，采样率约 %.0f S/s，payload=%d B，重复=%d"
            % (payload_rate / 1024.0, sample_rate, profile["payload_data_len"], profile["repet"])
        )

    def update_transfer_profile_hint(self):
        if hasattr(self, "transfer_profile_hint"):
            self.transfer_profile_hint.setText(self.transfer_profile_hint_text())

    def apply_transfer_profile(self, profile_key):
        if self.listening:
            return False
        if profile_key not in self.transfer_profiles:
            profile_key = "compat"

        profile = self.transfer_profiles[profile_key]
        locked = False
        try:
            if hasattr(self, "digital_pfb_clock_sync_xxx_0") and self.flowgraph_started.is_set():
                self.lock()
                locked = True

            self.receive_profile_key = profile_key
            self.payload_data_len = int(profile["payload_data_len"])
            self.repet = int(profile["repet"])
            self.frame_rate_factor = int(profile["frame_rate_factor"])
            self.n_zero_frame = int(profile["n_zero_frame"])
            self.n_training_frames = int(profile["n_training_frames"])
            self.n_tail_replays = int(profile.get("n_tail_replays", 1))

            self.set_one_frame_data(len(self.preamble)+4*self.repet+(self.payload_data_len)*self.repet)

            if hasattr(self, "epy_block_0"):
                self.epy_block_0.configure(
                    preamble=self.preamble,
                    payload_data_len=self.payload_data_len,
                    repet=self.repet,
                )
        finally:
            if locked:
                self.unlock()

        self.update_transfer_profile_hint()
        return True

    def on_transfer_profile_changed(self, index):
        if index < 0:
            return
        profile_key = self.transfer_profile_combo.itemData(index)
        if profile_key not in self.transfer_profiles:
            profile_key = "compat"
        if self.listening:
            self.transfer_profile_combo.blockSignals(True)
            self.transfer_profile_combo.setCurrentIndex(self.transfer_profile_combo.findData(self.receive_profile_key))
            self.transfer_profile_combo.blockSignals(False)
            return
        # Store selection; actual apply happens in start_listening
        self.selected_transfer_profile_key = profile_key
        self.update_transfer_profile_hint()

    def apply_transfer_profile_for_start(self):
        """Ensure the selected profile is active before RX streaming starts."""
        profile_key = getattr(self, "selected_transfer_profile_key", self.receive_profile_key)
        if profile_key not in self.transfer_profiles:
            profile_key = "compat"
        if profile_key == self.receive_profile_key:
            return True

        return self.apply_transfer_profile(profile_key)

    def _ensure_flowgraph_running(self):
        if not self.flowgraph_started.is_set():
            self.start()
            self.flowgraph_started.set()

    def _stop_flowgraph_if_running(self):
        if self.flowgraph_started.is_set():
            self.stop()
            self.wait()
            self.flowgraph_started.clear()

    # ── Listen methods (RX-specific) ─────────────────────────────────

    def toggle_listening(self):
        if self.listening:
            self.stop_listening()
        else:
            self.start_listening()

    def start_listening(self):
        """Apply profile, reset decoder, begin monitoring."""
        if not self.apply_transfer_profile_for_start():
            self.link_status_label.setText("链路状态: 模式切换失败，请重试")
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.output_file_name = os.path.join(
            self.output_dir, "output_received_%s.dat" % ts
        )
        self.epy_block_0.set_file_name(self.output_file_name)
        if hasattr(self.epy_block_0, "set_expected_file_info"):
            self.epy_block_0.set_expected_file_info(None, None)

        self._ensure_flowgraph_running()

        self.listening = True
        self.listen_button.setText("停止监听")
        self.listen_button.setStyleSheet(
            "QPushButton { background: #b42318; color: #ffffff; border: 0; "
            "border-radius: 10px; padding: 10px 16px; font-size: 13pt; font-weight: 600; }"
            "QPushButton:hover { background: #931d14; }"
        )
        self.link_status_label.setText("链路状态: 监听中... 等待 preamble 检测")
        self.transfer_profile_combo.setEnabled(False)
        self.freq_input.setEnabled(False)

        self._listen_start_time = time.time()
        self._listen_no_new_frames = 0
        self._listen_last_decoded = 0
        self._streaming_player_launched = False
        self._received_output_renamed = False
        self._listen_timer = Qt.QTimer(self)
        self._listen_timer.setInterval(1000)
        self._listen_timer.timeout.connect(self._check_listen_status)
        self._listen_timer.start()

    def stop_listening(self):
        self.listening = False
        self.listen_button.setText("开始监听")
        self.listen_button.setStyleSheet("")
        self.transfer_profile_combo.setEnabled(True)
        self.freq_input.setEnabled(True)
        if hasattr(self, "_listen_timer") and self._listen_timer is not None:
            self._listen_timer.stop()

        # Stop streaming player feeder, let ffplay exit naturally or after timeout
        if getattr(self, "_streaming_player_launched", False):
            feeder_stop = getattr(self, "_streaming_feeder_stop", None)
            if feeder_stop is not None:
                feeder_stop.set()
            try:
                if hasattr(self, "_streaming_ffplay_proc"):
                    self._streaming_ffplay_proc.wait(timeout=3)
            except Exception:
                pass
            self._streaming_player_launched = False

        self._stop_flowgraph_if_running()
        self._rename_received_output_from_metadata()
        self._finalize_rx_measurement()
        self.link_status_label.setText("链路状态: 已停止监听")
        self.epy_block_0.reset_decode_state()

    def _close_decoder_file(self):
        try:
            file_obj = getattr(self.epy_block_0, "file", None)
            if file_obj is not None and not file_obj.closed:
                file_obj.flush()
                file_obj.close()
        except Exception:
            pass

    def _rename_received_output_from_metadata(self):
        if getattr(self, "_received_output_renamed", False):
            return
        if getattr(self.epy_block_0, "streaming_mode", False):
            return
        transmitted_name = getattr(self.epy_block_0, "transmitted_file_name", "")
        if not transmitted_name:
            return
        current_path = getattr(self, "output_file_name", None)
        if not current_path or not os.path.isfile(current_path):
            return
        new_path = build_named_received_output_path(current_path, transmitted_name)
        if not new_path or os.path.abspath(new_path) == os.path.abspath(current_path):
            return

        self._close_decoder_file()
        try:
            os.replace(current_path, new_path)
        except OSError:
            return

        self.output_file_name = new_path
        self.epy_block_0.file_name = new_path
        self._received_output_renamed = True
        if hasattr(self, "output_path_label"):
            self.output_path_label.setText("输出文件: " + str(self.output_file_name))

    def _check_listen_status(self):
        if not self.listening:
            return
        file_info_len = getattr(self.epy_block_0, "file_info_len", 0)
        decoded = getattr(self.epy_block_0, "decoded_frame_count", 0)
        missing = getattr(self.epy_block_0, "missing_frame_count", 0)
        duplicate = getattr(self.epy_block_0, "duplicate_frame_count", 0)
        elapsed = time.time() - getattr(self, "_listen_start_time", time.time())

        if file_info_len == 0:
            hint = ""
            if elapsed < 25:
                hint = "\n训练阶段 — TX正在发送同步序列，请耐心等待"
            elif elapsed < 60:
                hint = "\n仍在等待… 请确认: TX天线接TX/RX口, RX天线接%s口, 两块板子靠近" % self.rx_antenna
            else:
                hint = "\n等待超60秒! 请检查: (1) TX是否已点「开始发射」 (2) 天线是否接好 (3) 两端频率是否一致 (4) TX Gain是否≥45"
            self.link_status_label.setText(
                "链路状态: 监听中... 等待 preamble 检测 (已 %.0f 秒)%s" % (elapsed, hint)
            )
            self._listen_no_new_frames = 0
        elif file_info_len == 0xFFFFFFFF:
            self.link_status_label.setText(
                "链路状态: 实时流模式 | 解码: %d 帧 | 丢帧: %d | 重复: %d | 已 %.0f 秒"
                % (decoded, missing, duplicate, elapsed)
            )
            self.output_path_label.setText("输出文件: " + str(self.output_file_name))
            self._listen_no_new_frames = 0
            # Launch ffplay once enough data is buffered
            if decoded >= 200 and not self._streaming_player_launched:
                output_path = getattr(self, "output_file_name", None)
                if output_path and os.path.isfile(output_path) and os.path.getsize(output_path) > 2000:
                    try:
                        result = stream_play_video(output_path)
                        if result is not None:
                            self._streaming_ffplay_proc, self._streaming_feeder, self._streaming_feeder_stop = result
                            self._streaming_player_launched = True
                            self.link_status_label.setText(
                                "链路状态: 实时流模式 | 解码: %d 帧 | 丢帧: %d | 重复: %d | 播放中 | 已 %.0f 秒"
                                % (decoded, missing, duplicate, elapsed)
                            )
                    except Exception:
                        pass
        else:
            total_frames = getattr(self.epy_block_0, "total_file_frame_num", 0)
            if file_info_len > 0:
                progress = min(100, int((total_frames * self.payload_data_len * 100) / file_info_len))
            else:
                progress = 0
            self.link_status_label.setText(
                "链路状态: 文件模式 | 进度: %d%% | 解码: %d 帧 | 丢帧: %d | 重复: %d | 已 %.0f 秒"
                % (progress, decoded, missing, duplicate, elapsed)
            )
            self.output_path_label.setText(
                "输出文件: %s  (%d / %d 字节)"
                % (self.output_file_name,
                   os.path.getsize(self.output_file_name) if self.output_file_name and os.path.isfile(self.output_file_name) else 0,
                   file_info_len)
            )
            # Auto-stop when file is complete
            if self.output_file_name and os.path.isfile(self.output_file_name):
                output_size = os.path.getsize(self.output_file_name)
                if output_size >= file_info_len:
                    self._listen_no_new_frames += 1
                    if self._listen_no_new_frames >= 3:  # 3 seconds of stability
                        self.link_status_label.setText("链路状态: 接收完成! 文件大小已达到预期")
                        self._auto_stop_with_flush()
                        return
            # If no new frames for 30 seconds, auto-stop
            if decoded == self._listen_last_decoded:
                self._listen_no_new_frames += 1
                if self._listen_no_new_frames > 30:
                    self.link_status_label.setText("链路状态: 接收超时 (30秒无新帧)")
                    self._auto_stop_with_flush()
                    return
            else:
                self._listen_no_new_frames = 0
                self._listen_last_decoded = decoded

    def _auto_stop_with_flush(self):
        """Flush decoder file and finalize measurement on auto-stop."""
        self._stop_flowgraph_if_running()
        self._rename_received_output_from_metadata()
        self._finalize_rx_measurement()
        self.epy_block_0.reset_decode_state()
        self.listening = False
        self.listen_button.setText("开始监听")
        self.listen_button.setStyleSheet("")
        self.transfer_profile_combo.setEnabled(True)
        self.freq_input.setEnabled(True)
        if hasattr(self, "_listen_timer") and self._listen_timer is not None:
            self._listen_timer.stop()

    def _find_matching_source_video(self, output_path):
        """Scan source_videos/ for a video with similar duration to the received file.

        Returns (source_path, match_info) or (None, reason_string).
        """
        from measurements.tools.measurement_analysis import probe_duration, find_tool

        if not output_path or not os.path.isfile(output_path):
            return None, "输出文件不存在"

        output_duration = probe_duration(output_path)
        if output_duration is None:
            return None, "无法探测输出文件播放时长"

        video_exts = (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".ts", ".m4v", ".webm")
        candidates = []
        try:
            for name in os.listdir(self.source_videos_dir):
                ext = os.path.splitext(name)[1].lower()
                if ext in video_exts:
                    candidates.append(os.path.join(self.source_videos_dir, name))
        except OSError:
            return None, "source_videos 文件夹无法访问"

        if not candidates:
            return None, "source_videos 文件夹为空，未放置参考视频"

        best_path = None
        best_diff = float("inf")
        for path in candidates:
            dur = probe_duration(path)
            if dur is None:
                continue
            diff = abs(dur - output_duration)
            if diff < best_diff:
                best_diff = diff
                best_path = path

        if best_path is None:
            return None, "source_videos 中的视频均无法探测时长"

        # Allow 10% or 10 seconds tolerance
        tolerance = max(output_duration * 0.10, 10.0)
        if best_diff <= tolerance:
            match_name = os.path.basename(best_path)
            return best_path, "匹配参考视频: %s (时长差 %.1f 秒)" % (match_name, best_diff)
        else:
            return None, "source_videos 中无时长相近的视频 (最佳匹配差 %.1f 秒, 阈值 %.1f 秒)" % (best_diff, tolerance)

    def _finalize_rx_measurement(self):
        """Save measurement record for this receive session."""
        output_path = getattr(self, "output_file_name", None)
        if not output_path or not os.path.isfile(output_path):
            return
        output_size = os.path.getsize(output_path)
        output_crc = compute_crc32(output_path)
        stats = {}
        if hasattr(self.epy_block_0, "get_link_stats"):
            stats = self.epy_block_0.get_link_stats()

        # Try to find a matching source video for full metrics
        source_path, source_note = self._find_matching_source_video(output_path)
        source_crc = compute_crc32(source_path) if source_path else None
        crc_match = None
        if source_crc and output_crc:
            crc_match = 1 if source_crc.lower() == output_crc.lower() else 0

        record = {
            "created_at": now_text(),
            "source_file": source_path if source_path else "",
            "source_note": source_note,
            "output_file": output_path,
            "center_freq_hz": float(self.freq),
            "sample_rate": float(self.samp_rate_after_constellation),
            "rx_gain": float(self.rx_gain),
            "output_size_bytes": int(output_size),
            "output_crc32": output_crc,
            "source_crc32": source_crc if source_crc else "",
            "crc_match": crc_match,
            "status": "success" if crc_match else ("crc_failed" if crc_match is False else "no_source"),
            "finished_at": now_text(),
            "duration_seconds": time.time() - getattr(self, '_listen_start_time', time.time()),
        }
        record.update(stats)
        self.pending_measurement = record
        self.set_pending_measurement_buttons(True)
        self.show_measurement_window()

        # Only run auto analysis if source video was found
        if source_path:
            self.start_auto_metric_analysis(record)
        else:
            self._show_no_source_result(record, source_note)

    def _show_no_source_result(self, record, source_note):
        """Display measurement results when no source video is available."""
        stats_text = self.format_measurement_summary(record)
        note = (
            "\n\n无法进行源文件对比分析:\n"
            "  " + source_note + "\n\n"
            "如需完整指标 (PSNR/SSIM/VMAF/字节差异/CRC校验)，\n"
            "请将发送端的原始视频放入 source_videos 文件夹后，\n"
            "在测量工作台中点击「重算文件差异」和「重算视频质量」。"
        )
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText(stats_text + note)
        if hasattr(self, "file_analysis_label"):
            self.file_analysis_label.setText("文件差异: " + source_note)
        if hasattr(self, "video_quality_label"):
            self.video_quality_label.setText("视频质量: " + source_note)
        self.set_analysis_buttons_enabled(True)
        if hasattr(self, "save_measurement_button"):
            self.save_measurement_button.setEnabled(True)
        if hasattr(self, "discard_measurement_button"):
            self.discard_measurement_button.setEnabled(True)

    def on_freq_changed(self):
        try:
            new_freq = float(self.freq_input.text())
            self.set_freq(new_freq)
        except ValueError:
            self.freq_input.setText(str(int(self.freq)))

    # ── Utility methods ──────────────────────────────────────────────

    def scan_video_files(self):
        try:
            files = []
            for name in os.listdir(self.input_dir):
                path = os.path.join(self.input_dir, name)
                if os.path.isfile(path) and os.path.splitext(name)[1].lower() in (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".ts", ".m4v", ".webm"):
                    files.append(name)
            return sorted(files, key=str.lower)
        except OSError:
            return []

    def format_file_size(self, size):
        if size >= 1024*1024*1024:
            return "%.2f GB" % (size/(1024*1024*1024))
        if size >= 1024*1024:
            return "%.2f MB" % (size/(1024*1024))
        if size >= 1024:
            return "%.2f KB" % (size/1024)
        return "%d B" % size

    def format_duration(self, seconds):
        seconds = int(seconds)
        if seconds >= 3600:
            return "%d 小时 %d 分钟" % (seconds//3600, (seconds % 3600)//60)
        if seconds >= 60:
            return "%d 分钟" % (seconds//60)
        return "%d 秒" % seconds

    def format_file_analysis_text(self, updates):
        return (
            "文件差异: %s 字节    字节错率: %s    bit错率近似: %s\n"
            "首个差异偏移: %s    最后差异偏移: %s    影响跨度: %s 字节\n"
            "错误分布: %s    %s"
        ) % (
            "-" if updates.get("diff_bytes") is None else updates.get("diff_bytes"),
            self.format_ratio(updates.get("byte_error_rate")),
            self.format_ratio(updates.get("bit_error_rate_proxy")),
            "-" if updates.get("first_diff_offset") is None else updates.get("first_diff_offset"),
            "-" if updates.get("last_diff_offset") is None else updates.get("last_diff_offset"),
            "-" if updates.get("diff_span_bytes") is None else updates.get("diff_span_bytes"),
            updates.get("diff_region") or "-",
            updates.get("diff_region_detail") or "-",
        )

    def format_video_quality_text(self, updates):
        return (
            "视频质量: PSNR=%s dB    SSIM=%s    VMAF=%s    可播放时长=%s s\n"
            "备注: %s"
        ) % (
            "-" if updates.get("psnr_avg") is None else "%.3f" % updates.get("psnr_avg"),
            "-" if updates.get("ssim_all") is None else "%.6f" % updates.get("ssim_all"),
            "-" if updates.get("vmaf") is None else "%.3f" % updates.get("vmaf"),
            "-" if updates.get("playable_duration_seconds") is None else "%.3f" % updates.get("playable_duration_seconds"),
            updates.get("video_quality_notes") or "-",
        )

    # ── Measurement panel ────────────────────────────────────────────

    def build_measurement_panel(self):
        self.measurement_window = Qt.QDialog(self)
        self.measurement_window.setWindowTitle("SDR 测量工作台")
        self.measurement_window.setWindowModality(QtCore.Qt.NonModal)
        self.measurement_window.resize(1180, 760)
        self.measurement_window.setStyleSheet("""
            QDialog { background: #f6f7fb; }
            QLabel { color: #20242c; font-size: 10pt; }
            QGroupBox {
                background: #ffffff;
                border: 1px solid #d8dde8;
                border-radius: 8px;
                margin-top: 12px;
                padding: 12px;
                font-weight: 600;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 4px;
                color: #1f3a5f;
            }
            QLineEdit, QTextEdit, QComboBox {
                background: #ffffff;
                border: 1px solid #cfd6e4;
                border-radius: 6px;
                padding: 6px;
                selection-background-color: #4d7cff;
            }
            QPushButton {
                background: #244f8f;
                color: #ffffff;
                border: 0;
                border-radius: 6px;
                padding: 7px 12px;
                font-weight: 600;
            }
            QPushButton:hover { background: #1d4278; }
            QPushButton:disabled { background: #a7b0c0; }
            QTabWidget::pane {
                border: 1px solid #d8dde8;
                background: #ffffff;
                border-radius: 8px;
                top: -1px;
            }
            QTabBar::tab {
                background: #e8edf6;
                color: #243246;
                border: 1px solid #d8dde8;
                padding: 8px 16px;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                margin-right: 3px;
            }
            QTabBar::tab:selected {
                background: #ffffff;
                color: #123b75;
                border-bottom-color: #ffffff;
            }
            QTableWidget {
                background: #ffffff;
                alternate-background-color: #f3f6fb;
                gridline-color: #e1e6ef;
                border: 1px solid #d8dde8;
                border-radius: 6px;
            }
            QHeaderView::section {
                background: #edf2fa;
                color: #243246;
                border: 0;
                padding: 6px;
                font-weight: 600;
            }
        """)

        window_layout = Qt.QVBoxLayout(self.measurement_window)
        window_layout.setContentsMargins(16, 14, 16, 16)
        window_layout.setSpacing(10)

        header = Qt.QWidget()
        header_layout = Qt.QVBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        title_label = Qt.QLabel("SDR 测量工作台")
        title_label.setStyleSheet("font-size: 18pt; font-weight: 700; color: #10243f;")
        subtitle_label = Qt.QLabel("接收端测量数据、误码分析和视频质量统一在这里管理；主窗口只负责监听。")
        subtitle_label.setStyleSheet("color: #59677c;")
        header_layout.addWidget(title_label)
        header_layout.addWidget(subtitle_label)
        window_layout.addWidget(header)

        tabs = Qt.QTabWidget()
        window_layout.addWidget(tabs)

        # ── "本次测量" tab ──
        current_tab = Qt.QWidget()
        current_layout = Qt.QVBoxLayout(current_tab)
        current_layout.setContentsMargins(12, 12, 12, 12)
        current_layout.setSpacing(10)

        self.measurement_current_label = Qt.QLabel()
        self.measurement_current_label.setWordWrap(True)
        self.measurement_current_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        current_layout.addWidget(self.measurement_current_label)

        self.measurement_result_label = Qt.QLabel("本次结果: 等待接收完成")
        self.measurement_result_label.setWordWrap(True)
        self.measurement_result_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.measurement_result_label.setStyleSheet("background: #eef5ff; border: 1px solid #c9dbf6; border-radius: 8px; padding: 10px;")
        current_layout.addWidget(self.measurement_result_label)

        form_layout = Qt.QGridLayout()
        self.measurement_distance_input = Qt.QLineEdit()
        self.measurement_distance_input.setPlaceholderText("例如 1.5")
        self.measurement_antenna_input = Qt.QLineEdit()
        self.measurement_antenna_input.setPlaceholderText("例如 商用2.4G棒状天线")
        self.measurement_scenario_input = Qt.QLineEdit()
        self.measurement_scenario_input.setPlaceholderText("例如 室内无遮挡/邻频干扰")
        self.measurement_notes_input = Qt.QTextEdit()
        self.measurement_notes_input.setPlaceholderText("补充现象: 卡顿、花屏、摆放角度、仪器读数等")
        self.measurement_notes_input.setFixedHeight(58)

        form_layout.addWidget(Qt.QLabel("距离(m)"), 0, 0)
        form_layout.addWidget(self.measurement_distance_input, 0, 1)
        form_layout.addWidget(Qt.QLabel("天线型号"), 0, 2)
        form_layout.addWidget(self.measurement_antenna_input, 0, 3)
        form_layout.addWidget(Qt.QLabel("测试场景"), 1, 0)
        form_layout.addWidget(self.measurement_scenario_input, 1, 1, 1, 3)
        form_layout.addWidget(Qt.QLabel("备注"), 2, 0)
        form_layout.addWidget(self.measurement_notes_input, 2, 1, 1, 3)
        current_group = Qt.QGroupBox("本次测量信息")
        current_group.setLayout(form_layout)
        current_layout.addWidget(current_group)

        current_button_layout = Qt.QHBoxLayout()
        self.save_measurement_button = Qt.QPushButton("保存本次测量")
        self.discard_measurement_button = Qt.QPushButton("丢弃本次测量")
        current_button_layout.addWidget(self.save_measurement_button)
        current_button_layout.addWidget(self.discard_measurement_button)
        current_button_layout.addStretch(1)
        current_layout.addLayout(current_button_layout)
        current_layout.addStretch(1)
        tabs.addTab(current_tab, "本次测量")

        # ── "分析结果" tab ──
        analysis_tab = Qt.QWidget()
        analysis_tab_layout = Qt.QVBoxLayout(analysis_tab)
        analysis_tab_layout.setContentsMargins(12, 12, 12, 12)
        metric_help_group = Qt.QGroupBox("指标说明")
        metric_help_layout = Qt.QVBoxLayout(metric_help_group)
        metric_help = Qt.QLabel(
            "文件差异/字节错率/bit错率近似用于描述端到端残余误码；PER 来自接收端帧序号跳变统计。"
            "PSNR 越高代表像素误差越小，SSIM 越接近 1 代表结构越接近原视频，"
            "可播放时长用于判断输出视频有没有提前损坏。VMAF 是 0-100 的主观质量模型，"
            "测量工具优先调用内置的 libvmaf 版 ffmpeg 自动计算。"
        )
        metric_help.setWordWrap(True)
        metric_help.setStyleSheet("color: #59677c;")
        metric_help_layout.addWidget(metric_help)
        analysis_tab_layout.addWidget(metric_help_group)

        analysis_group = Qt.QGroupBox("误码/PER 与视频质量")
        analysis_layout = Qt.QGridLayout(analysis_group)
        self.file_analysis_label = Qt.QLabel("文件差异: 接收完成后自动分析，也可手动重算")
        self.file_analysis_label.setWordWrap(True)
        self.video_quality_label = Qt.QLabel("视频质量: 接收完成后自动计算 PSNR、SSIM、可播放时长，并检测 VMAF 是否可用")
        self.video_quality_label.setWordWrap(True)
        self.analyze_file_button = Qt.QPushButton("重算文件差异")
        self.video_quality_button = Qt.QPushButton("重算视频质量")
        self.analyze_file_button.clicked.connect(self.analyze_current_file_difference)
        self.video_quality_button.clicked.connect(self.compute_current_video_quality)
        analysis_layout.addWidget(self.analyze_file_button, 0, 0)
        analysis_layout.addWidget(self.file_analysis_label, 0, 1, 1, 3)
        analysis_layout.addWidget(self.video_quality_button, 1, 0)
        analysis_layout.addWidget(self.video_quality_label, 1, 1, 1, 3)
        analysis_tab_layout.addWidget(analysis_group)
        analysis_tab_layout.addStretch(1)
        tabs.addTab(analysis_tab, "分析结果")

        # ── "历史记录" tab ──
        history_tab = Qt.QWidget()
        history_layout = Qt.QVBoxLayout(history_tab)
        history_layout.setContentsMargins(12, 12, 12, 12)
        history_button_layout = Qt.QHBoxLayout()
        self.delete_measurement_button = Qt.QPushButton("删除选中记录")
        self.refresh_measurement_button = Qt.QPushButton("刷新历史记录")
        self.export_measurement_button = Qt.QPushButton("导出CSV")
        for button in [
            self.delete_measurement_button,
            self.refresh_measurement_button,
            self.export_measurement_button,
        ]:
            history_button_layout.addWidget(button)
        history_button_layout.addStretch(1)
        history_layout.addLayout(history_button_layout)

        self.measurement_history_table = Qt.QTableWidget(0, 16)
        self.measurement_history_table.setHorizontalHeaderLabels([
            "ID",
            "时间",
            "来源",
            "距离(m)",
            "天线",
            "RX",
            "耗时(s)",
            "吞吐(KB/s)",
            "CRC",
            "差异字节",
            "错误分布",
            "PER",
            "PSNR",
            "SSIM",
            "VMAF",
            "状态",
        ])
        self.measurement_history_table.setSelectionBehavior(Qt.QAbstractItemView.SelectRows)
        self.measurement_history_table.setSelectionMode(Qt.QAbstractItemView.SingleSelection)
        self.measurement_history_table.setEditTriggers(Qt.QAbstractItemView.NoEditTriggers)
        self.measurement_history_table.verticalHeader().setVisible(False)
        self.measurement_history_table.horizontalHeader().setStretchLastSection(True)
        self.measurement_history_table.setAlternatingRowColors(True)
        self.measurement_history_table.setMinimumHeight(280)
        history_layout.addWidget(self.measurement_history_table)

        report_group = Qt.QGroupBox("完整测量报告")
        report_layout = Qt.QVBoxLayout(report_group)
        report_select_layout = Qt.QHBoxLayout()
        report_select_layout.addWidget(Qt.QLabel("选择记录"))
        self.measurement_report_combo = Qt.QComboBox()
        self.measurement_report_combo.setMinimumWidth(360)
        report_select_layout.addWidget(self.measurement_report_combo)
        report_select_layout.addStretch(1)
        report_layout.addLayout(report_select_layout)
        self.measurement_report_text = Qt.QTextEdit()
        self.measurement_report_text.setReadOnly(True)
        self.measurement_report_text.setMinimumHeight(220)
        self.measurement_report_text.setStyleSheet("font-family: Consolas, 'Microsoft YaHei UI'; font-size: 10pt;")
        report_layout.addWidget(self.measurement_report_text)
        history_layout.addWidget(report_group)
        tabs.addTab(history_tab, "历史记录")

        footer_layout = Qt.QHBoxLayout()
        self.open_measurements_folder_button = Qt.QPushButton("打开测量数据文件夹")
        self.footer_refresh_measurement_button = Qt.QPushButton("刷新历史记录")
        self.close_measurement_window_button = Qt.QPushButton("关闭测量窗口")
        footer_layout.addWidget(self.open_measurements_folder_button)
        footer_layout.addWidget(self.footer_refresh_measurement_button)
        footer_layout.addStretch(1)
        footer_layout.addWidget(self.close_measurement_window_button)
        window_layout.addLayout(footer_layout)

        self.save_measurement_button.clicked.connect(self.save_pending_measurement)
        self.discard_measurement_button.clicked.connect(self.discard_pending_measurement)
        self.delete_measurement_button.clicked.connect(self.delete_selected_measurement)
        self.refresh_measurement_button.clicked.connect(self.load_measurement_history)
        self.export_measurement_button.clicked.connect(self.export_measurement_history)
        self.measurement_report_combo.currentIndexChanged.connect(self.update_measurement_report_from_combo)
        self.measurement_history_table.itemSelectionChanged.connect(self.sync_report_combo_to_table)
        self.open_measurements_folder_button.clicked.connect(self.open_measurements_folder)
        self.footer_refresh_measurement_button.clicked.connect(self.load_measurement_history)
        self.close_measurement_window_button.clicked.connect(self.measurement_window.hide)

        self.set_pending_measurement_buttons(False)
        self.load_measurement_history()

    def show_measurement_window(self):
        if not hasattr(self, "measurement_window"):
            return
        self.measurement_window.show()
        self.measurement_window.raise_()
        self.measurement_window.activateWindow()

    def open_measurements_folder(self):
        Qt.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(self.measurements_dir))

    def set_pending_measurement_buttons(self, enabled):
        if hasattr(self, "save_measurement_button"):
            self.save_measurement_button.setEnabled(enabled)
        if hasattr(self, "discard_measurement_button"):
            self.discard_measurement_button.setEnabled(enabled)

    def selected_or_pending_record(self):
        if self.pending_measurement:
            return None, self.pending_measurement
        record_id = self.selected_measurement_id()
        if record_id is None:
            return None, None
        return record_id, self.measurement_store.get_record(record_id)

    def apply_measurement_updates(self, updates):
        if self.pending_measurement:
            self.pending_measurement.update(updates)
            return True
        record_id = self.selected_measurement_id()
        if record_id is None:
            return False
        self.measurement_store.update_record(record_id, updates)
        self.load_measurement_history()
        return True

    def analysis_record_required(self):
        _record_id, record = self.selected_or_pending_record()
        if record:
            return record
        Qt.QMessageBox.information(self, "没有可分析记录", "请先完成一次接收，或在历史记录表中选择一条记录。")
        return None

    def format_ratio(self, value):
        if value is None:
            return "-"
        return "%.6f%%" % (float(value) * 100.0)

    def analyze_current_file_difference(self):
        record = self.analysis_record_required()
        if not record:
            return
        updates = analyze_file_difference(record.get("source_file"), record.get("output_file"))
        self.apply_measurement_updates(updates)
        text = self.format_file_analysis_text(updates)
        self.file_analysis_label.setText(text)
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText(text)

    def compute_current_video_quality(self):
        record = self.analysis_record_required()
        if not record:
            return
        Qt.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            updates = compute_video_quality(record.get("source_file"), record.get("output_file"))
        finally:
            Qt.QApplication.restoreOverrideCursor()
        self.apply_measurement_updates(updates)
        text = self.format_video_quality_text(updates)
        self.video_quality_label.setText(text)
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText(text)

    def set_analysis_buttons_enabled(self, enabled):
        if hasattr(self, "analyze_file_button"):
            self.analyze_file_button.setEnabled(enabled)
        if hasattr(self, "video_quality_button"):
            self.video_quality_button.setEnabled(enabled)

    def start_auto_metric_analysis(self, record):
        if self.metric_thread is not None and self.metric_thread.isRunning():
            return
        if hasattr(self, "file_analysis_label"):
            self.file_analysis_label.setText("文件差异: 正在自动分析...")
        if hasattr(self, "video_quality_label"):
            self.video_quality_label.setText("视频质量: 正在自动计算 PSNR、SSIM、可播放时长，并检测 VMAF 环境...")
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText(self.format_measurement_summary(record) + "\n\n自动指标分析中，完成后再保存本次测量。")
        self.set_analysis_buttons_enabled(False)
        if hasattr(self, "save_measurement_button"):
            self.save_measurement_button.setEnabled(False)
        if hasattr(self, "discard_measurement_button"):
            self.discard_measurement_button.setEnabled(True)

        self.metric_thread = QtCore.QThread(self)
        self.metric_worker = MeasurementMetricWorker(record)
        self.metric_worker.moveToThread(self.metric_thread)
        self.metric_thread.started.connect(self.metric_worker.run)
        self.metric_worker.finished.connect(self.on_auto_metric_analysis_finished)
        self.metric_worker.failed.connect(self.on_auto_metric_analysis_failed)
        self.metric_worker.finished.connect(self.metric_thread.quit)
        self.metric_worker.failed.connect(self.metric_thread.quit)
        self.metric_thread.finished.connect(self.metric_worker.deleteLater)
        self.metric_thread.finished.connect(self.metric_thread.deleteLater)
        self.metric_thread.finished.connect(self.clear_metric_worker_refs)
        self.metric_thread.start()

    def clear_metric_worker_refs(self):
        self.metric_thread = None
        self.metric_worker = None

    def on_auto_metric_analysis_finished(self, updates):
        self.set_analysis_buttons_enabled(True)
        if self.pending_measurement:
            self.pending_measurement.update(dict(updates))
            self.set_pending_measurement_buttons(True)
            if hasattr(self, "measurement_result_label"):
                self.measurement_result_label.setText(
                    self.format_measurement_summary(self.pending_measurement) +
                    "\n\n自动分析完成，可以补充距离、天线型号、场景和备注后保存。"
                )
        if hasattr(self, "file_analysis_label"):
            self.file_analysis_label.setText(self.format_file_analysis_text(updates))
        if hasattr(self, "video_quality_label"):
            self.video_quality_label.setText(self.format_video_quality_text(updates))

    def on_auto_metric_analysis_failed(self, reason):
        self.set_analysis_buttons_enabled(True)
        if self.pending_measurement:
            self.set_pending_measurement_buttons(True)
        message = "自动指标分析失败: " + reason
        if hasattr(self, "file_analysis_label"):
            self.file_analysis_label.setText(message)
        if hasattr(self, "video_quality_label"):
            self.video_quality_label.setText(message)
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText(message)

    def status_text(self, status):
        labels = {
            "success": "CRC校验通过",
            "crc_failed": "CRC校验失败",
            "no_source": "无源文件对比",
            "incomplete": "不完整",
            "discarded": "已丢弃",
            "unknown": "未知",
        }
        return labels.get(status or "unknown", status or "未知")

    def crc_match_text(self, value):
        if value is None:
            return "需要源文件对比"
        return "通过" if int(value) == 1 else "失败"

    def _source_needed_text(self, value, suffix=""):
        """Return formatted value or '需要源文件对比' if None."""
        if value is None:
            return "需要源文件对比"
        return ("%.3f" % float(value)) + suffix

    def format_measurement_summary(self, record):
        duration = record.get("duration_seconds") or 0
        throughput = (record.get("throughput_bytes_per_second") or 0) / 1024.0
        per_text = "-"
        if record.get("per_proxy") is not None:
            per_text = "%.6f%%" % (record.get("per_proxy") * 100.0)
        diff_text = "需要源文件对比"
        if record.get("diff_bytes") is not None:
            diff_text = str(record.get("diff_bytes"))
        diff_region_text = record.get("diff_region") or "-"
        has_source = bool(record.get("source_file") and os.path.isfile(record.get("source_file", "")))
        psnr_text = self._source_needed_text(record.get("psnr_avg"), " dB") if has_source else "需要源文件对比"
        ssim_text = self._source_needed_text(record.get("ssim_all")) if has_source else "需要源文件对比"
        vmaf_text = self._source_needed_text(record.get("vmaf")) if has_source else "需要源文件对比"
        playable_text = self._source_needed_text(record.get("playable_duration_seconds"), " s")
        source_info = os.path.basename(record.get("source_file", "")) if record.get("source_file") else (record.get("source_note") or "未匹配")
        return (
            "本次结果: %s\n"
            "参考源: %s\n"
            "输出大小: %s\n"
            "耗时: %.1f s    有效吞吐率: %.2f KB/s\n"
            "输出CRC: %s    源CRC校验: %s\n"
            "PER近似: %s    差异字节: %s    错误分布: %s\n"
            "视频质量: PSNR=%s    SSIM=%s    VMAF=%s    可播放=%s"
        ) % (
            self.status_text(record.get("status")),
            source_info,
            self.format_file_size(record.get("output_size_bytes") or 0),
            duration,
            throughput,
            crc_text(record.get("output_crc32")),
            self.crc_match_text(record.get("crc_match")),
            per_text,
            diff_text,
            diff_region_text,
            psnr_text,
            ssim_text,
            vmaf_text,
            playable_text,
        )

    def collect_measurement_notes(self):
        distance_text = self.measurement_distance_input.text().strip()
        distance = None
        if distance_text:
            try:
                distance = float(distance_text)
            except ValueError:
                Qt.QMessageBox.warning(self, "距离格式错误", "距离只能填写数字，例如 1.5。")
                return None

        return {
            "distance_m": distance,
            "antenna_name": self.measurement_antenna_input.text().strip(),
            "scenario": self.measurement_scenario_input.text().strip(),
            "notes": self.measurement_notes_input.toPlainText().strip(),
        }

    def save_pending_measurement(self):
        if not self.pending_measurement:
            Qt.QMessageBox.information(self, "没有待保存数据", "当前没有接收完成后待保存的测量记录。")
            return
        extra = self.collect_measurement_notes()
        if extra is None:
            return

        record = dict(self.pending_measurement)
        record.update(extra)
        record_id = self.measurement_store.add_record(record)
        self.pending_measurement = None
        self.set_pending_measurement_buttons(False)
        self.load_measurement_history()
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText("已保存测量记录 #%d\n%s" % (record_id, self.format_measurement_summary(record)))

    def discard_pending_measurement(self):
        if not self.pending_measurement:
            return
        self.pending_measurement = None
        self.set_pending_measurement_buttons(False)
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText("本次测量已丢弃，未写入历史记录。")

    def backfill_missing_difference_metrics(self):
        if self.history_backfill_done:
            return
        self.history_backfill_done = True
        for record in self.measurement_store.list_records(limit=100000):
            if record.get("diff_bytes") is not None and record.get("diff_region") is not None:
                continue
            source_file = record.get("source_file")
            output_file = record.get("output_file")
            if not source_file or not output_file:
                continue
            if not os.path.isfile(source_file) or not os.path.isfile(output_file):
                continue
            updates = analyze_file_difference(source_file, output_file)
            self.measurement_store.update_record(record.get("id"), updates)

    def format_optional_percent(self, value):
        if value is None:
            return "-"
        return "%.6f%%" % (float(value) * 100.0)

    def format_optional_float(self, value, digits=3, suffix=""):
        if value is None:
            return "-"
        return ("%.*f" % (digits, float(value))) + suffix

    def format_measurement_report(self, record):
        if not record:
            return "请选择一条测量记录。"
        lines = [
            "测量记录 #%s" % record.get("id"),
            "",
            "【基础信息】",
            "时间: %s" % (record.get("created_at") or "-"),
            "参考源: %s" % (record.get("source_note") or os.path.basename(record.get("source_file") or "未匹配")),
            "输出文件: %s" % (record.get("output_file") or "-"),
            "中心频率: %s Hz    采样率: %s S/s" % (record.get("center_freq_hz") or "-", record.get("sample_rate") or "-"),
            "RX Gain: %s" % (record.get("rx_gain") or "-"),
            "距离: %s m    天线: %s" % ("-" if record.get("distance_m") is None else record.get("distance_m"), record.get("antenna_name") or "-"),
            "测试场景: %s" % (record.get("scenario") or "-"),
            "",
            "【接收结果】",
            "状态: %s    源CRC校验: %s" % (self.status_text(record.get("status")), self.crc_match_text(record.get("crc_match"))),
            "输出大小: %s" % (self.format_file_size(record.get("output_size_bytes") or 0)),
            "开始/结束: %s / %s" % (record.get("created_at") or "-", record.get("finished_at") or "-"),
            "耗时: %s s    有效吞吐率: %s KB/s" % (
                self.format_optional_float(record.get("duration_seconds"), 3),
                self.format_optional_float((record.get("throughput_bytes_per_second") or 0) / 1024.0, 3),
            ),
            "输出CRC32: %s" % crc_text(record.get("output_crc32")),
            "",
            "【端到端误码分析】%s" % ("" if record.get("source_file") and os.path.isfile(record.get("source_file", "")) else " (需要源文件对比)"),
            "差异字节: %s    字节错率: %s    bit错率近似: %s" % (
                "需要源文件对比" if record.get("diff_bytes") is None else record.get("diff_bytes"),
                self.format_optional_percent(record.get("byte_error_rate")),
                self.format_optional_percent(record.get("bit_error_rate_proxy")),
            ),
            "首个差异偏移: %s    最后差异偏移: %s    影响跨度: %s 字节" % (
                "-" if record.get("first_diff_offset") is None else record.get("first_diff_offset"),
                "-" if record.get("last_diff_offset") is None else record.get("last_diff_offset"),
                "-" if record.get("diff_span_bytes") is None else record.get("diff_span_bytes"),
            ),
            "错误分布: %s" % (record.get("diff_region") or "-"),
            "分布详情: %s" % (record.get("diff_region_detail") or "-"),
            "前/中/尾差异字节: %s / %s / %s" % (
                "-" if record.get("diff_head_bytes") is None else record.get("diff_head_bytes"),
                "-" if record.get("diff_middle_bytes") is None else record.get("diff_middle_bytes"),
                "-" if record.get("diff_tail_bytes") is None else record.get("diff_tail_bytes"),
            ),
            "",
            "【接收帧统计】",
            "解码帧: %s    丢失帧: %s    重复/乱序帧: %s" % (
                "-" if record.get("decoded_frame_count") is None else record.get("decoded_frame_count"),
                "-" if record.get("missing_frame_count") is None else record.get("missing_frame_count"),
                "-" if record.get("duplicate_frame_count") is None else record.get("duplicate_frame_count"),
            ),
            "最大连续丢帧: %s    PER近似: %s" % (
                "-" if record.get("max_consecutive_missing_frames") is None else record.get("max_consecutive_missing_frames"),
                self.format_optional_percent(record.get("per_proxy")),
            ),
            "",
            "【视频质量】%s" % ("" if record.get("source_file") and os.path.isfile(record.get("source_file", "")) else " (需要源文件对比)"),
            "PSNR: %s dB    SSIM: %s    VMAF: %s    可播放时长: %s s" % (
                "需要源文件对比" if record.get("psnr_avg") is None else self.format_optional_float(record.get("psnr_avg"), 3),
                "需要源文件对比" if record.get("ssim_all") is None else self.format_optional_float(record.get("ssim_all"), 6),
                "需要源文件对比" if record.get("vmaf") is None else self.format_optional_float(record.get("vmaf"), 3),
                self.format_optional_float(record.get("playable_duration_seconds"), 3),
            ),
            "视频质量备注: %s" % (record.get("video_quality_notes") or "-"),
            "",
            "【备注】",
            record.get("notes") or "-",
        ]
        return "\n".join(lines)

    def update_measurement_report_from_combo(self, _index=None):
        if not hasattr(self, "measurement_report_combo"):
            return
        record_id = self.measurement_report_combo.currentData()
        if record_id is None:
            if hasattr(self, "measurement_report_text"):
                self.measurement_report_text.setPlainText("暂无测量记录。")
            return
        record = self.measurement_store.get_record(int(record_id))
        if hasattr(self, "measurement_report_text"):
            self.measurement_report_text.setPlainText(self.format_measurement_report(record))
        if not self.updating_history_selection:
            self.updating_history_selection = True
            self.select_history_table_record(int(record_id))
            self.updating_history_selection = False

    def sync_report_combo_to_table(self):
        if self.updating_history_selection or not hasattr(self, "measurement_report_combo"):
            return
        record_id = self.selected_measurement_id()
        if record_id is None:
            return
        index = self.measurement_report_combo.findData(record_id)
        if index >= 0 and index != self.measurement_report_combo.currentIndex():
            self.updating_history_selection = True
            self.measurement_report_combo.setCurrentIndex(index)
            self.updating_history_selection = False
        self.update_measurement_report_from_combo()

    def select_history_table_record(self, record_id):
        if not hasattr(self, "measurement_history_table"):
            return
        table = self.measurement_history_table
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            if item and item.data(QtCore.Qt.UserRole) == record_id:
                table.selectRow(row)
                return

    def load_measurement_history(self):
        if not hasattr(self, "measurement_history_table"):
            return
        current_id = None
        if hasattr(self, "measurement_report_combo"):
            current_id = self.measurement_report_combo.currentData()
        if current_id is None:
            current_id = self.selected_measurement_id()
        self.backfill_missing_difference_metrics()
        records = self.measurement_store.list_records()
        self.history_records = records
        table = self.measurement_history_table
        self.updating_history_selection = True
        table.setRowCount(len(records))
        for row, record in enumerate(records):
            throughput = (record.get("throughput_bytes_per_second") or 0) / 1024.0
            values = [
                len(records) - row,  # renumbered display seq (newest=1)
                record.get("created_at") or "",
                os.path.basename(record.get("source_file") or ""),
                "" if record.get("distance_m") is None else "%.2f" % record.get("distance_m"),
                record.get("antenna_name") or "",
                str(record.get("rx_gain")),
                "" if record.get("duration_seconds") is None else "%.1f" % record.get("duration_seconds"),
                "%.2f" % throughput,
                self.crc_match_text(record.get("crc_match")),
                "" if record.get("diff_bytes") is None else record.get("diff_bytes"),
                record.get("diff_region") or "",
                "" if record.get("per_proxy") is None else "%.6f%%" % (record.get("per_proxy") * 100.0),
                "" if record.get("psnr_avg") is None else "%.2f" % record.get("psnr_avg"),
                "" if record.get("ssim_all") is None else "%.5f" % record.get("ssim_all"),
                "" if record.get("vmaf") is None else "%.2f" % record.get("vmaf"),
                self.status_text(record.get("status")),
            ]
            for column, value in enumerate(values):
                item = Qt.QTableWidgetItem("" if value is None else str(value))
                if column == 0:
                    item.setData(QtCore.Qt.UserRole, int(record.get("id")))
                if column == 8 and record.get("crc_match") == 0:
                    item.setForeground(Qt.QColor("#b42318"))
                if column == 15 and record.get("status") == "success":
                    item.setForeground(Qt.QColor("#16704f"))
                elif column == 15 and record.get("status") in ("crc_failed", "incomplete"):
                    item.setForeground(Qt.QColor("#b42318"))
                table.setItem(row, column, item)
        table.resizeColumnsToContents()
        if hasattr(self, "measurement_report_combo"):
            self.measurement_report_combo.blockSignals(True)
            self.measurement_report_combo.clear()
            selected_index = 0
            for index, record in enumerate(records):
                label = "第%s次 | %s | %s" % (
                    record.get("id"),
                    record.get("created_at") or "",
                    os.path.basename(record.get("source_file") or ""),
                )
                self.measurement_report_combo.addItem(label, int(record.get("id")))
                if current_id is not None and int(record.get("id")) == int(current_id):
                    selected_index = index
            if records:
                self.measurement_report_combo.setCurrentIndex(selected_index)
                table.selectRow(selected_index)
            self.measurement_report_combo.blockSignals(False)
        self.updating_history_selection = False
        self.update_measurement_report_from_combo()

    def selected_measurement_id(self):
        if not hasattr(self, "measurement_history_table"):
            return None
        row = self.measurement_history_table.currentRow()
        if row < 0:
            return None
        item = self.measurement_history_table.item(row, 0)
        if item is None:
            return None
        db_id = item.data(QtCore.Qt.UserRole)
        if db_id is not None:
            return int(db_id)
        return None

    def delete_selected_measurement(self):
        record_id = self.selected_measurement_id()
        if record_id is None:
            Qt.QMessageBox.information(self, "未选择记录", "请先在历史记录表中选择一条测量记录。")
            return
        reply = Qt.QMessageBox.question(
            self,
            "删除测量记录",
            "只删除数据库中的测量记录 #%d，不会删除 output 里的文件。继续吗？" % record_id,
            Qt.QMessageBox.Yes | Qt.QMessageBox.No,
            Qt.QMessageBox.No,
        )
        if reply != Qt.QMessageBox.Yes:
            return
        self.measurement_store.delete_record(record_id)
        self.load_measurement_history()
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText("已删除测量记录 #%d，输出文件未删除。" % record_id)

    def export_measurement_history(self):
        path = self.measurement_store.export_csv()
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText("已导出 CSV: " + path)
        Qt.QMessageBox.information(self, "导出完成", "测量历史已导出到:\n" + path)

    # ── Setters / Getters ────────────────────────────────────────────

    def get_repet(self):
        return self.repet

    def set_repet(self, repet):
        self.repet = repet
        self.set_one_frame_data(len(self.preamble)+4*self.repet+(self.payload_data_len)*self.repet)
        if hasattr(self, "epy_block_0"):
            self.epy_block_0.configure(repet=self.repet)

    def get_preamble(self):
        return self.preamble

    def set_preamble(self, preamble):
        self.preamble = preamble
        self.set_one_frame_data(len(self.preamble)+4*self.repet+(self.payload_data_len)*self.repet)
        if hasattr(self, "epy_block_0"):
            self.epy_block_0.configure(preamble=self.preamble)

    def get_payload_data_len(self):
        return self.payload_data_len

    def set_payload_data_len(self, payload_data_len):
        self.payload_data_len = payload_data_len
        self.set_one_frame_data(len(self.preamble)+4*self.repet+(self.payload_data_len)*self.repet)
        if hasattr(self, "epy_block_0"):
            self.epy_block_0.configure(payload_data_len=self.payload_data_len)

    def get_one_frame_data(self):
        return self.one_frame_data

    def set_one_frame_data(self, one_frame_data):
        self.one_frame_data = one_frame_data
        self.set_bit_rate(self.frame_rate_factor*self.one_frame_data*8)

    def get_bit_rate(self):
        return self.bit_rate

    def set_bit_rate(self, bit_rate):
        self.bit_rate = bit_rate
        self.set_symbol_rate(self.bit_rate/2)

    def get_symbol_rate(self):
        return self.symbol_rate

    def set_symbol_rate(self, symbol_rate):
        self.symbol_rate = symbol_rate
        self.set_bandwidth(self.symbol_rate*1.2)
        self.set_samp_rate_after_constellation(self.symbol_rate*self.sps)

    def get_sps(self):
        return self.sps

    def set_sps(self, sps):
        self.sps = sps
        self.set_rrc_taps(firdes.root_raised_cosine(self.nfilts, self.nfilts, 1.0/float(self.sps), 0.35, 11*self.sps*self.nfilts))
        self.set_samp_rate_after_constellation(self.symbol_rate*self.sps)

    def get_qpsk(self):
        return self.qpsk

    def set_qpsk(self, qpsk):
        self.qpsk = qpsk
        self.digital_constellation_decoder_cb_0.set_constellation(self.qpsk)

    def get_nfilts(self):
        return self.nfilts

    def set_nfilts(self, nfilts):
        self.nfilts = nfilts
        self.set_rrc_taps(firdes.root_raised_cosine(self.nfilts, self.nfilts, 1.0/float(self.sps), 0.35, 11*self.sps*self.nfilts))

    def get_variable_adaptive_algorithm(self):
        return self.variable_adaptive_algorithm

    def set_variable_adaptive_algorithm(self, variable_adaptive_algorithm):
        self.variable_adaptive_algorithm = variable_adaptive_algorithm

    def get_rx_gain(self):
        return self.rx_gain

    def set_rx_gain(self, rx_gain):
        self.rx_gain = rx_gain
        if hasattr(self, "uhd_usrp_source_0_0"):
            self.uhd_usrp_source_0_0.set_gain(self.rx_gain, 0)

    def get_samp_rate_after_constellation(self):
        return self.samp_rate_after_constellation

    def set_samp_rate_after_constellation(self, samp_rate_after_constellation):
        self.samp_rate_after_constellation = samp_rate_after_constellation
        if hasattr(self, "uhd_usrp_source_0_0"):
            self.uhd_usrp_source_0_0.set_samp_rate(self.samp_rate_after_constellation)

    def get_rrc_taps(self):
        return self.rrc_taps

    def set_rrc_taps(self, rrc_taps):
        self.rrc_taps = rrc_taps
        self.digital_pfb_clock_sync_xxx_0.update_taps(self.rrc_taps)

    def get_phase_bw(self):
        return self.phase_bw

    def set_phase_bw(self, phase_bw):
        self.phase_bw = phase_bw
        self.digital_costas_loop_cc_0.set_loop_bandwidth(self.phase_bw)

    def get_freq(self):
        return self.freq

    def set_freq(self, freq):
        self.freq = freq
        self.uhd_usrp_source_0_0.set_center_freq(int(self.freq), 0)

    def get_excess_bw(self):
        return self.excess_bw

    def set_excess_bw(self, excess_bw):
        self.excess_bw = excess_bw

    def get_bandwidth(self):
        return self.bandwidth

    def set_bandwidth(self, bandwidth):
        self.bandwidth = bandwidth

    # ── Close ────────────────────────────────────────────────────────

    def closeEvent(self, event):
        self.settings = Qt.QSettings("gnuradio/flowgraphs", "qpsk_rx")
        self.settings.setValue("geometry", self.saveGeometry())
        if self.listening:
            self.stop_listening()
        self._stop_flowgraph_if_running()
        event.accept()


def main(top_block_cls=qpsk_rx, options=None):

    qapp = Qt.QApplication(sys.argv)

    try:
        print("正在初始化 B210 接收端 (serial=LPLWGFG)...")
        tb = top_block_cls()
    except RuntimeError as exc:
        print("\n错误: 无法初始化 UHD/USRP 设备。", file=sys.stderr)
        print("预期设备地址: serial=LPLWGFG", file=sys.stderr)
        print("请确认 B210 已连接、未被其他程序占用、uhd_find_devices 能看到该设备。", file=sys.stderr)
        print(f"原始错误: {exc}", file=sys.stderr)
        input("按 Enter 键退出...")
        return 1
    except Exception as exc:
        print(f"\n未预期的错误: {exc}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        input("按 Enter 键退出...")
        return 1

    print("B210 初始化完成，启动接收流图...")
    tb.show()
    print("接收控制台已启动。")

    def sig_handler(sig=None, frame=None):
        tb._stop_flowgraph_if_running()
        Qt.QApplication.quit()

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)

    timer = Qt.QTimer()
    timer.start(500)
    timer.timeout.connect(lambda: None)

    qapp.exec_()
    return 0

if __name__ == '__main__':
    sys.exit(main())
