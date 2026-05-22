#!/usr/bin/env python3
# -*- coding: utf-8 -*-

#
# SPDX-License-Identifier: GPL-3.0
#
# GNU Radio Python Flow Graph
# Title: qpsk_tx
# GNU Radio version: 3.10.12.0

from PyQt5 import Qt, QtCore
from gnuradio import qtgui, blocks, digital, gr, uhd
from gnuradio.filter import firdes
import sys, signal, os, queue, tempfile, time, threading
from datetime import datetime
import qpsk_tx_rx_with_uhd_epy_block_1 as epy_block_1  # TX encoder
import sip, pmt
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


def build_tx_device_addr():
    device_addr = os.environ.get("QPSK_TX_DEVICE_ADDR", "").strip()
    if device_addr:
        return device_addr
    serial = os.environ.get("QPSK_TX_SERIAL", "JIAQSGL").strip() or "JIAQSGL"
    return "serial=%s,num_send_frames=2048" % serial


def build_tx_antenna():
    return os.environ.get("QPSK_TX_ANTENNA", "TX/RX").strip() or "TX/RX"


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



class qpsk_tx(gr.top_block, Qt.QWidget):

    def __init__(self):
        gr.top_block.__init__(self, "qpsk_tx", catch_exceptions=True)
        Qt.QWidget.__init__(self)
        self.setWindowTitle("SDR 视频发射控制台")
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
        transfer_title = Qt.QLabel("SDR 视频发射控制台")
        transfer_title.setObjectName("TransferTitle")
        transfer_subtitle = Qt.QLabel("选择视频、调整增益、启动传输；测量报告在独立工作台中查看。")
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
        control_title = Qt.QLabel("发射控制")
        control_title.setObjectName("SectionTitle")
        self.control_card_layout.addWidget(control_title)
        self.top_grid_layout = Qt.QGridLayout()
        self.top_grid_layout.setHorizontalSpacing(12)
        self.top_grid_layout.setVerticalSpacing(12)
        self.control_card_layout.addLayout(self.top_grid_layout)
        self.top_layout.addWidget(self.control_card)

        self.settings = Qt.QSettings("gnuradio/flowgraphs", "qpsk_tx")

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
        self.uhd_device_addr = uhd_device_addr = build_tx_device_addr()
        self.tx_antenna = tx_antenna = build_tx_antenna()
        self.project_dir = project_dir = os.path.dirname(os.path.abspath(__file__))
        self.input_dir = input_dir = os.path.join(project_dir, "input")
        self.output_dir = output_dir = os.path.join(project_dir, "output")
        self.measurements_dir = measurements_dir = os.path.join(project_dir, "measurements")
        self.video_extensions = video_extensions = (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".ts", ".m4v", ".webm")
        os.makedirs(input_dir, exist_ok=True)
        os.makedirs(output_dir, exist_ok=True)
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
        self.transfer_profile_key = "fast2x"
        self.selected_transfer_profile_key = self.transfer_profile_key
        selected_profile = self.transfer_profiles[self.transfer_profile_key]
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
        self.video_files = video_files = self.scan_video_files()
        self.file_name = file_name = (video_files[0] if video_files else "")
        self.input_file_path = input_file_path = (os.path.join(input_dir, file_name) if file_name else None)
        self.tx_gain = tx_gain = 45
        self.samp_rate_after_constellation = samp_rate_after_constellation = symbol_rate*sps
        self.rrc_taps = rrc_taps = firdes.root_raised_cosine(nfilts, nfilts, 1.0/float(sps), 0.35, 11*sps*nfilts)
        self.output_file_name = output_file_name = self.output_path_for(file_name)
        self.freq = freq = 2.0e9
        self.excess_bw = excess_bw = 0.35
        self.button_msg = button_msg = 0
        self.transfer_active = False
        self.last_transfer_status_update = 0.0
        self.bandwidth = bandwidth = symbol_rate*1.2

        ##################################################
        # Blocks (TX only)
        ##################################################

        # TX Gain slider
        self._tx_gain_range = qtgui.Range(0, 70, 1, 45, 200)
        self._tx_gain_win = qtgui.RangeWidget(self._tx_gain_range, self.set_tx_gain, "TX Gain", "counter_slider", int, QtCore.Qt.Horizontal)
        self._tx_gain_win.setMinimumHeight(46)
        self.top_grid_layout.addWidget(self._tx_gain_win, 0, 0, 1, 4)

        # Reset TX Gain button
        self.reset_tx_gain_btn = Qt.QPushButton("重置 45")
        self.reset_tx_gain_btn.setObjectName("GhostAction")
        self.reset_tx_gain_btn.setMinimumHeight(46)
        self.reset_tx_gain_btn.clicked.connect(lambda: self.set_tx_gain(45))
        self.top_grid_layout.addWidget(self.reset_tx_gain_btn, 0, 4, 1, 1)

        # Frequency input
        self.freq_label = Qt.QLabel("中心频率 (Hz)")
        self.freq_input = Qt.QLineEdit(str(int(self.freq)))
        self.freq_input.setMinimumHeight(44)
        self.freq_input.editingFinished.connect(self.on_freq_changed)
        self.top_grid_layout.addWidget(self.freq_label, 1, 0, 1, 1)
        self.top_grid_layout.addWidget(self.freq_input, 1, 1, 1, 4)

        # Transfer profile
        self.transfer_profile_label = Qt.QLabel("传输模式")
        self.transfer_profile_combo = Qt.QComboBox()
        self.transfer_profile_combo.blockSignals(True)
        for profile_key, profile in self.transfer_profiles.items():
            self.transfer_profile_combo.addItem(profile["label"], profile_key)
        self.transfer_profile_combo.setCurrentIndex(self.transfer_profile_combo.findData(self.transfer_profile_key))
        self.transfer_profile_combo.blockSignals(False)
        self.transfer_profile_hint = Qt.QLabel()
        self.transfer_profile_hint.setObjectName("TransferSubtitle")
        self.transfer_profile_hint.setWordWrap(True)
        self.top_grid_layout.addWidget(self.transfer_profile_label, 2, 0, 1, 1)
        self.top_grid_layout.addWidget(self.transfer_profile_combo, 2, 1, 1, 2)
        self.top_grid_layout.addWidget(self.transfer_profile_hint, 2, 3, 1, 3)

        # File selection
        self.file_select_label = Qt.QLabel("发送视频")
        self.file_combo = Qt.QComboBox()
        self.refresh_files_button = Qt.QPushButton("刷新")
        self.refresh_files_button.setObjectName("GhostAction")
        self.top_grid_layout.addWidget(self.file_select_label, 3, 0, 1, 1)
        self.top_grid_layout.addWidget(self.file_combo, 3, 1, 1, 4)
        self.top_grid_layout.addWidget(self.refresh_files_button, 3, 5, 1, 1)

        # Send button
        self.send_toggle_button = Qt.QPushButton("开始发射")
        self.send_toggle_button.setObjectName("PrimaryAction")
        self.send_toggle_button.setMinimumHeight(92)
        self.send_toggle_button.clicked.connect(self.start_selected_transfer)

        # Open measurement button
        self.open_measurement_button = Qt.QPushButton("打开测量工作台")
        self.open_measurement_button.setObjectName("SecondaryAction")
        self.open_measurement_button.clicked.connect(self.show_measurement_window)

        self.top_grid_layout.addWidget(self.send_toggle_button, 4, 0, 1, 4)
        self.top_grid_layout.addWidget(self.open_measurement_button, 4, 4, 1, 2)

        # Output path label
        self.output_path_label = Qt.QLabel()
        self.output_path_label.setObjectName("OutputPathLabel")
        self.output_path_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.top_grid_layout.addWidget(self.output_path_label, 5, 0, 1, 6)

        # Set widget minimum heights
        for widget in [self.file_combo, self.transfer_profile_combo, self.refresh_files_button, self.open_measurement_button]:
            widget.setMinimumHeight(44)
        for widget in [self.file_select_label, self.transfer_profile_label]:
            widget.setMinimumHeight(44)

        # Column stretches
        for c in range(0, 6):
            self.top_grid_layout.setColumnStretch(c, 1)

        # UHD Sink (TX)
        self.uhd_usrp_sink_0 = uhd.usrp_sink(
            uhd_device_addr,
            uhd.stream_args(
                cpu_format="fc32",
                args='',
                channels=list(range(0,1)),
            ),
            "",
        )
        self.uhd_usrp_sink_0.set_samp_rate(samp_rate_after_constellation)
        self.uhd_usrp_sink_0.set_time_unknown_pps(uhd.time_spec(0))

        self.uhd_usrp_sink_0.set_center_freq(int(freq), 0)
        self.uhd_usrp_sink_0.set_antenna(tx_antenna, 0)
        self.uhd_usrp_sink_0.set_gain(tx_gain, 0)

        # Pre-modulation time sink (debug, optional)
        self.qtgui_time_sink_x_1_1_0 = qtgui.time_sink_f(
            (int(one_frame_data*2.5)), #size
            int(bit_rate/8), #samp_rate
            "调制前数据", #name
            1, #number of inputs
            None # parent
        )
        self.qtgui_time_sink_x_1_1_0.set_update_time(1)
        self.qtgui_time_sink_x_1_1_0.set_y_axis(-200, 200)

        self.qtgui_time_sink_x_1_1_0.set_y_label('Amplitude', "")

        self.qtgui_time_sink_x_1_1_0.enable_tags(True)
        self.qtgui_time_sink_x_1_1_0.set_trigger_mode(qtgui.TRIG_MODE_FREE, qtgui.TRIG_SLOPE_POS, 0.0, 0, 0, "")
        self.qtgui_time_sink_x_1_1_0.enable_autoscale(False)
        self.qtgui_time_sink_x_1_1_0.enable_grid(False)
        self.qtgui_time_sink_x_1_1_0.enable_axis_labels(True)
        self.qtgui_time_sink_x_1_1_0.enable_control_panel(False)
        self.qtgui_time_sink_x_1_1_0.enable_stem_plot(False)


        labels = ['Signal 1', 'Signal 2', 'Signal 3', 'Signal 4', 'Signal 5',
            'Signal 6', 'Signal 7', 'Signal 8', 'Signal 9', 'Signal 10']
        widths = [1, 1, 1, 1, 1,
            1, 1, 1, 1, 1]
        colors = ['blue', 'red', 'green', 'black', 'cyan',
            'magenta', 'yellow', 'dark red', 'dark green', 'dark blue']
        alphas = [1.0, 1.0, 1.0, 1.0, 1.0,
            1.0, 1.0, 1.0, 1.0, 1.0]
        styles = [1, 1, 1, 1, 1,
            1, 1, 1, 1, 1]
        markers = [-1, -1, -1, -1, -1,
            -1, -1, -1, -1, -1]


        for i in range(1):
            if len(labels[i]) == 0:
                self.qtgui_time_sink_x_1_1_0.set_line_label(i, "Data {0}".format(i))
            else:
                self.qtgui_time_sink_x_1_1_0.set_line_label(i, labels[i])
            self.qtgui_time_sink_x_1_1_0.set_line_width(i, widths[i])
            self.qtgui_time_sink_x_1_1_0.set_line_color(i, colors[i])
            self.qtgui_time_sink_x_1_1_0.set_line_style(i, styles[i])
            self.qtgui_time_sink_x_1_1_0.set_line_marker(i, markers[i])
            self.qtgui_time_sink_x_1_1_0.set_line_alpha(i, alphas[i])

        self._qtgui_time_sink_x_1_1_0_win = sip.wrapinstance(self.qtgui_time_sink_x_1_1_0.qwidget(), Qt.QWidget)
        self._qtgui_time_sink_x_1_1_0_win.hide()

        # TX encoder (epy_block_1)
        self.epy_block_1 = epy_block_1.epb_blk(file_path=None, payload_data_len=payload_data_len, preamble=preamble, n_zero_frame=n_zero_frame, repet=repet, n_training_frames=n_training_frames, n_tail_replays=n_tail_replays)

        # Constellation modulator
        self.digital_constellation_modulator_0 = digital.generic_mod(
            constellation=qpsk,
            differential=True,
            samples_per_symbol=sps,
            pre_diff_code=True,
            excess_bw=excess_bw,
            verbose=False,
            log=False,
            truncate=False)

        # Throttle
        self.blocks_throttle2_1 = blocks.throttle( gr.sizeof_gr_complex*1, samp_rate_after_constellation, True, 0 if "auto" == "auto" else max( int(float(0.1) * samp_rate_after_constellation) if "auto" == "time" else int(0.1), 1) )

        ##################################################
        # Connections (TX only)
        ##################################################
        self.connect((self.epy_block_1, 0), (self.digital_constellation_modulator_0, 0))
        self.connect((self.digital_constellation_modulator_0, 0), (self.blocks_throttle2_1, 0))
        self.connect((self.blocks_throttle2_1, 0), (self.uhd_usrp_sink_0, 0))

        # Populate file combo and connect signals
        self.populate_video_combo()
        self.file_combo.currentIndexChanged.connect(self.on_file_selection_changed)
        self.transfer_profile_combo.currentIndexChanged.connect(self.on_transfer_profile_changed)
        self.update_transfer_profile_hint()
        self.refresh_files_button.clicked.connect(self.refresh_video_list)

        # ── Webcam capture UI (hidden by default, shown for "webcam" profile) ──
        self.webcam_frame = Qt.QFrame()
        self.webcam_frame.setObjectName("WebcamFrame")
        self.webcam_frame_layout = Qt.QHBoxLayout(self.webcam_frame)
        self.webcam_frame_layout.setContentsMargins(0, 0, 0, 0)
        self.webcam_frame_layout.setSpacing(10)

        self.webcam_duration_label = Qt.QLabel("采集时长")
        self.webcam_duration_label.setMinimumHeight(44)
        self.webcam_duration_spin = Qt.QSpinBox()
        self.webcam_duration_spin.setRange(3, 30)
        self.webcam_duration_spin.setValue(5)
        self.webcam_duration_spin.setSuffix(" 秒")
        self.webcam_duration_spin.setMinimumHeight(44)
        self.webcam_capture_button = Qt.QPushButton("录制摄像头并发送")
        self.webcam_capture_button.setObjectName("PrimaryAction")
        self.webcam_capture_button.setMinimumHeight(48)
        self.webcam_capture_button.clicked.connect(self.start_webcam_capture)
        self.webcam_capture_button.setEnabled(False)

        self.webcam_frame_layout.addWidget(self.webcam_duration_label)
        self.webcam_frame_layout.addWidget(self.webcam_duration_spin)
        self.webcam_frame_layout.addWidget(self.webcam_capture_button)
        self.webcam_frame_layout.addStretch()

        self.webcam_status_label = Qt.QLabel("正在检测摄像头...")
        self.webcam_status_label.setWordWrap(True)

        self.control_card_layout.addWidget(self.webcam_status_label)
        self.control_card_layout.addWidget(self.webcam_frame)
        self.webcam_frame.setVisible(False)
        self.webcam_status_label.setVisible(False)

        self.available_cameras = []
        self.selected_webcam_camera = None
        self.is_webcam_transfer = False
        self.webcam_temp_path = None
        self.webcam_capture_thread = None
        self.webcam_capture_timer = None
        self.webcam_capture_result = None
        QtCore.QTimer.singleShot(500, self.enumerate_webcam_cameras)

        # ── Streaming (real-time camera) UI (hidden by default) ──
        self.streaming_frame = Qt.QFrame()
        self.streaming_frame.setObjectName("StreamingFrame")
        self.streaming_frame_layout = Qt.QHBoxLayout(self.streaming_frame)
        self.streaming_frame_layout.setContentsMargins(0, 0, 0, 0)
        self.streaming_frame_layout.setSpacing(10)

        self.streaming_save_cb = Qt.QCheckBox("保存到 output")
        self.streaming_save_cb.setChecked(True)
        self.streaming_save_cb.setMinimumHeight(44)

        self.streaming_start_btn = Qt.QPushButton("开始采集传输")
        self.streaming_start_btn.setObjectName("PrimaryAction")
        self.streaming_start_btn.setMinimumHeight(48)
        self.streaming_start_btn.clicked.connect(self.start_streaming_capture)
        self.streaming_start_btn.setEnabled(False)

        self.streaming_stop_btn = Qt.QPushButton("停止采集")
        self.streaming_stop_btn.setMinimumHeight(48)
        self.streaming_stop_btn.clicked.connect(self.stop_streaming_capture)
        self.streaming_stop_btn.setVisible(False)

        self.streaming_frame_layout.addWidget(self.streaming_save_cb)
        self.streaming_frame_layout.addWidget(self.streaming_start_btn)
        self.streaming_frame_layout.addWidget(self.streaming_stop_btn)
        self.streaming_frame_layout.addStretch()

        self.streaming_status_label = Qt.QLabel("正在检测摄像头...")
        self.streaming_status_label.setWordWrap(True)

        self.streaming_info_label = Qt.QLabel("画质: 320×240 · 15fps · ~500kbps")
        self.streaming_info_label.setStyleSheet("color: #59677c; font-size: 9pt;")

        self.control_card_layout.addWidget(self.streaming_status_label)
        self.control_card_layout.addWidget(self.streaming_info_label)
        self.control_card_layout.addWidget(self.streaming_frame)
        self.streaming_frame.setVisible(False)
        self.streaming_status_label.setVisible(False)
        self.streaming_info_label.setVisible(False)

        self.is_streaming_transfer = False
        self.streaming_output_path = None
        self.streaming_save_to_output = True
        self.streaming_queue = None
        self.streaming_stop_event = None
        self.streaming_thread = None
        self.streaming_eos_timer = None

        self.transfer_status_timer = Qt.QTimer(self)
        self.transfer_status_timer.setInterval(500)
        self.transfer_status_timer.timeout.connect(self.check_transfer_complete)
        self.transfer_status_timer.start()
        self.build_measurement_panel()

    def on_freq_changed(self):
        try:
            new_freq = float(self.freq_input.text())
            self.set_freq(new_freq)
        except ValueError:
            self.freq_input.setText(str(int(self.freq)))

    def current_transfer_profile(self):
        profile_key = self.transfer_profile_key if self.transfer_active else getattr(self, "selected_transfer_profile_key", self.transfer_profile_key)
        return self.transfer_profiles.get(profile_key, self.transfer_profiles["compat"])

    def transfer_profile_hint_text(self):
        profile = self.current_transfer_profile()
        if profile.get("_webcam"):
            return "摄像头录制 -> SDR 传输 -> 接收端自动播放。使用高速传输参数。"
        if profile.get("_streaming"):
            return "摄像头实时采集 -> SDR 持续传输 -> 接收端实时播放。320×240·15fps·~500kbps。"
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

    def apply_transfer_profile(self, profile_key, sync_selection=True):
        if self.transfer_active:
            return False
        if profile_key not in self.transfer_profiles:
            profile_key = "compat"
        if sync_selection:
            self.selected_transfer_profile_key = profile_key

        profile = self.transfer_profiles[profile_key]
        locked = False
        try:
            if hasattr(self, "blocks_throttle2_1") and self.flowgraph_started.is_set():
                self.lock()
                locked = True

            self.transfer_profile_key = profile_key
            self.payload_data_len = int(profile["payload_data_len"])
            self.repet = int(profile["repet"])
            self.frame_rate_factor = int(profile["frame_rate_factor"])
            self.n_zero_frame = int(profile["n_zero_frame"])
            self.n_training_frames = int(profile["n_training_frames"])
            self.n_tail_replays = int(profile.get("n_tail_replays", 1))

            self.set_one_frame_data(len(self.preamble)+4*self.repet+(self.payload_data_len)*self.repet)

            if hasattr(self, "epy_block_1"):
                self.epy_block_1.handle_msg(pmt.cons(pmt.PMT_NIL, pmt.from_long(0)))
                self.epy_block_1.configure(
                    payload_data_len=self.payload_data_len,
                    repet=self.repet,
                    n_zero_frame=self.n_zero_frame,
                    n_training_frames=self.n_training_frames,
                    n_tail_replays=self.n_tail_replays,
                )
        finally:
            if locked:
                self.unlock()

        self.update_transfer_profile_hint()
        self.update_output_label()
        return True

    def on_transfer_profile_changed(self, index):
        if index < 0:
            return
        profile_key = self.transfer_profile_combo.itemData(index)
        if self.transfer_active:
            self.transfer_profile_combo.blockSignals(True)
            self.transfer_profile_combo.setCurrentIndex(self.transfer_profile_combo.findData(getattr(self, "selected_transfer_profile_key", self.transfer_profile_key)))
            self.transfer_profile_combo.blockSignals(False)
            return
        if profile_key not in self.transfer_profiles:
            profile_key = "compat"
        self.selected_transfer_profile_key = profile_key
        self.update_transfer_profile_hint()
        self.update_output_label()
        self._update_webcam_ui_visibility(profile_key)

    def _update_webcam_ui_visibility(self, profile_key=None):
        if profile_key is None:
            profile_key = getattr(self, "selected_transfer_profile_key", self.transfer_profile_key)
        is_webcam = (profile_key == "webcam")
        is_streaming = (profile_key == "streaming")
        is_special = is_webcam or is_streaming
        if hasattr(self, "webcam_frame"):
            self.webcam_frame.setVisible(is_webcam and not self.transfer_active)
            self.webcam_status_label.setVisible(is_webcam)
        if hasattr(self, "streaming_frame"):
            self.streaming_frame.setVisible(is_streaming and not self.transfer_active)
            self.streaming_status_label.setVisible(is_streaming)
            self.streaming_info_label.setVisible(is_streaming)
        if hasattr(self, "send_toggle_button"):
            self.send_toggle_button.setVisible(not is_special)
        if hasattr(self, "file_select_label"):
            self.file_select_label.setVisible(not is_special)
            self.file_combo.setVisible(not is_special)
            self.refresh_files_button.setVisible(not is_special)
        self.update_file_controls()

    def enumerate_webcam_cameras(self):
        """Launch camera enumeration in a background thread; poll from main thread."""
        self._enum_cameras_result = None
        self._enum_cameras_thread = threading.Thread(
            target=self._enumerate_webcam_cameras_bg, daemon=True
        )
        self._enum_cameras_thread.start()
        self._enum_cameras_timer = Qt.QTimer(self)
        self._enum_cameras_timer.setInterval(400)
        self._enum_cameras_timer.timeout.connect(self._check_enum_cameras_done)
        self._enum_cameras_timer.start()

    def _enumerate_webcam_cameras_bg(self):
        try:
            from measurements.tools.webcam_capture import enumerate_cameras
            cameras = enumerate_cameras()
            self._enum_cameras_result = cameras if cameras is not None else []
        except Exception as e:
            self._enum_cameras_result = []
            self._enum_cameras_error = str(e)
        else:
            self._enum_cameras_error = None

    def _check_enum_cameras_done(self):
        if self._enum_cameras_thread.is_alive():
            return
        if hasattr(self, "_enum_cameras_timer") and self._enum_cameras_timer is not None:
            self._enum_cameras_timer.stop()

        cameras = getattr(self, "_enum_cameras_result", None)
        if cameras is None:
            return  # still waiting

        if cameras:
            self.available_cameras = cameras
            self.selected_webcam_camera = cameras[0]
            cam_text = "摄像头: " + self.selected_webcam_camera
            self.webcam_status_label.setText(
                cam_text + "  |  设置采集时长后点击按钮开始录制发送"
            )
            if hasattr(self, "streaming_status_label"):
                self.streaming_status_label.setText(
                    cam_text + "  |  点击「开始采集传输」实时传输"
                )
            self.update_file_controls()
        else:
            error = getattr(self, "_enum_cameras_error", None)
            err_text = ""
            if error:
                err_text = "摄像头检测失败: " + error
            else:
                err_text = "未检测到可用摄像头。请确认摄像头已连接且未被其他程序占用。"
            self.webcam_status_label.setText(err_text)
            if hasattr(self, "streaming_status_label"):
                self.streaming_status_label.setText(err_text)
            if hasattr(self, "webcam_capture_button"):
                self.webcam_capture_button.setEnabled(False)
            if hasattr(self, "streaming_start_btn"):
                self.streaming_start_btn.setEnabled(False)

    def _generate_webcam_temp_path(self):
        from measurements.tools.webcam_capture import generate_temp_filename
        return generate_temp_filename(self.input_dir)

    def start_webcam_capture(self):
        if self.transfer_active:
            return
        if not self.selected_webcam_camera:
            Qt.QMessageBox.warning(self, "无摄像头", "未检测到可用摄像头，无法录制。")
            return

        if self.pending_measurement:
            self.discard_pending_measurement()

        duration = self.webcam_duration_spin.value()
        temp_path = self._generate_webcam_temp_path()

        self.webcam_capture_button.setEnabled(False)
        self.transfer_profile_combo.setEnabled(False)
        self.webcam_status_label.setText("正在录制 " + str(duration) + " 秒...（摄像头应已亮灯）")
        Qt.QApplication.processEvents()

        self.webcam_capture_result = None
        self._webcam_capture_started_at = time.time()
        self.webcam_capture_thread = threading.Thread(
            target=self._run_webcam_capture,
            args=(temp_path, duration),
            daemon=True,
        )
        self.webcam_capture_thread.start()
        self.webcam_capture_timer = Qt.QTimer(self)
        self.webcam_capture_timer.setInterval(500)
        self.webcam_capture_timer.timeout.connect(
            lambda: self._check_webcam_capture_done(temp_path)
        )
        self.webcam_capture_timer.start()

    def _run_webcam_capture(self, output_path, duration):
        try:
            from measurements.tools.webcam_capture import capture_webcam_clip
            result = capture_webcam_clip(
                output_path, self.selected_webcam_camera, duration
            )
            self.webcam_capture_result = result
        except Exception as e:
            self.webcam_capture_result = (False, str(e))

    def _check_webcam_capture_done(self, temp_path):
        if self.webcam_capture_thread.is_alive():
            elapsed = time.time() - getattr(self, "_webcam_capture_started_at", time.time())
            duration = self.webcam_duration_spin.value()
            self.webcam_status_label.setText(
                "正在录制 %d 秒... 已录制 %.0f 秒（摄像头应已亮灯）" % (duration, elapsed)
            )
            return
        if self.webcam_capture_timer is not None:
            self.webcam_capture_timer.stop()

        self.transfer_profile_combo.setEnabled(True)

        if self.webcam_capture_result is True:
            self.webcam_status_label.setText("录制完成，开始 SDR 传输...")
            self._select_and_transfer_webcam_file(temp_path)
        else:
            error_msg = (
                self.webcam_capture_result[1]
                if isinstance(self.webcam_capture_result, tuple)
                else "未知错误"
            )
            self.webcam_status_label.setText("录制失败: " + error_msg)
            self.update_file_controls()
            Qt.QMessageBox.critical(self, "录制失败", "摄像头录制失败:\n" + error_msg)
            try:
                if os.path.isfile(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass

    def _select_and_transfer_webcam_file(self, temp_path):
        file_name = os.path.basename(temp_path)
        self.populate_video_combo(preferred_file=file_name)
        self.file_name = file_name
        self.input_file_path = temp_path
        self.output_file_name = self.output_path_for(file_name)
        self.update_output_label()
        self.is_webcam_transfer = True
        self.webcam_temp_path = temp_path
        self.set_button_msg(1)

    def _play_webcam_result(self, output_path):
        if not output_path or not os.path.isfile(output_path):
            Qt.QMessageBox.warning(self, "无输出文件",
                                   "接收端未生成有效文件，无法播放。")
            self._cleanup_webcam_temp()
            return
        try:
            from measurements.tools.webcam_capture import play_video
            play_video(output_path)
        except Exception as e:
            Qt.QMessageBox.warning(self, "播放失败",
                                   "无法启动视频播放器: " + str(e))
        self._cleanup_webcam_temp()

    def _cleanup_webcam_temp(self):
        temp_path = getattr(self, "webcam_temp_path", None)
        if temp_path and os.path.isfile(temp_path) and temp_path.startswith(self.input_dir):
            try:
                os.remove(temp_path)
                self.webcam_temp_path = None
                QtCore.QTimer.singleShot(2000, self.refresh_video_list)
            except OSError:
                pass

    # ---- streaming (real-time camera) methods ----

    def start_streaming_capture(self):
        if self.transfer_active:
            return
        if not self.selected_webcam_camera:
            Qt.QMessageBox.warning(self, "无摄像头", "未检测到可用摄像头，无法采集。")
            return

        self.is_streaming_transfer = True
        self._streaming_player_launched = False
        self.streaming_save_to_output = self.streaming_save_cb.isChecked()

        # Ensure streaming profile is active (applies rate-matched parameters)
        self.apply_transfer_profile_for_start()

        # Determine output path
        if self.streaming_save_to_output:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.streaming_output_path = os.path.join(
                self.output_dir, "streaming_%s.h264" % ts
            )
        else:
            self.streaming_output_path = os.path.join(
                tempfile.gettempdir(), "sdr_streaming_%s.h264" % os.getpid()
            )

        # Create streaming queue and stop event (large enough for all training data)
        self.streaming_queue = queue.Queue(maxsize=3000)
        self.streaming_stop_event = threading.Event()

        # Prepare TX for streaming
        self.epy_block_1.start_streaming(self.streaming_queue)

        # Update UI
        self.streaming_start_btn.setVisible(False)
        self.streaming_stop_btn.setVisible(True)
        self.streaming_status_label.setText(
            "ffmpeg 采集已启动，同步中..."
        )
        self.streaming_save_cb.setEnabled(False)

        # Start ffmpeg in background thread
        self.streaming_thread = threading.Thread(
            target=self._run_ffmpeg_streaming_thread,
            args=(self.streaming_queue, self.streaming_stop_event,
                  self.selected_webcam_camera),
            daemon=True,
        )
        self.streaming_thread.start()

        # Start transfer
        self._streaming_start_time = time.time()
        self.set_button_msg(1)

        # Poll for EOS
        self.streaming_eos_timer = Qt.QTimer(self)
        self.streaming_eos_timer.setInterval(1000)
        self.streaming_eos_timer.timeout.connect(self._check_streaming_transfer)
        self.streaming_eos_timer.start()

    def _run_ffmpeg_streaming_thread(self, data_queue, stop_event, camera_name):
        try:
            from measurements.tools.webcam_capture import start_streaming_ffmpeg
            start_streaming_ffmpeg(data_queue, stop_event, camera_name)
        except Exception:
            data_queue.put(None)

    def stop_streaming_capture(self):
        if hasattr(self, "streaming_stop_event") and self.streaming_stop_event is not None:
            self.streaming_stop_event.set()
        if hasattr(self, "epy_block_1"):
            self.epy_block_1.stop_streaming()
        if hasattr(self, "streaming_status_label"):
            self.streaming_status_label.setText("正在结束传输...")

    def _check_streaming_transfer(self):
        if not getattr(self, "is_streaming_transfer", False):
            if hasattr(self, "streaming_eos_timer") and self.streaming_eos_timer is not None:
                self.streaming_eos_timer.stop()
            return

        tx_done = getattr(self.epy_block_1, "transfer_completed", False) if hasattr(self, "epy_block_1") else False
        elapsed = time.time() - getattr(self, "_streaming_start_time", time.time())

        self.streaming_status_label.setText(
            "传输中... 正在发送实时视频流"
        )

        if tx_done:
            self._on_streaming_complete()
            return

        # Timeout fallback: if TX has been done for >60s but timer still running, force it
        if tx_done and elapsed > 60:
            self.streaming_status_label.setText("传输超时，强制结束...")
            self._on_streaming_complete()

    def _on_streaming_complete(self):
        if hasattr(self, "streaming_eos_timer") and self.streaming_eos_timer is not None:
            self.streaming_eos_timer.stop()

        self.transfer_active = False
        self.is_streaming_transfer = False

        # Reset TX -- clear streaming state then go back to test pattern
        if hasattr(self, "epy_block_1"):
            self.epy_block_1._clear_streaming_state()
            self.epy_block_1.test = 1

        player_was_launched = getattr(self, "_streaming_player_launched", False)
        self.streaming_status_label.setText("传输完成" + (" | 播放中" if player_was_launched else ""))
        self.streaming_start_btn.setVisible(True)
        self.streaming_stop_btn.setVisible(False)
        self.streaming_save_cb.setEnabled(True)
        self.update_file_controls()

        # Launch ffplay if it wasn't already started
        if not player_was_launched:
            output_path = getattr(self, "streaming_output_path", None)
            save_to_output = getattr(self, "streaming_save_to_output", True)
            QtCore.QTimer.singleShot(1000,
                                     lambda: self._play_streaming_result(output_path, save_to_output))
        else:
            # ffplay already running via feeder thread.
            feeder_stop = getattr(self, "_streaming_feeder_stop", None)
            if feeder_stop is not None:
                QtCore.QTimer.singleShot(5000, lambda: feeder_stop.set())

            # Clean up temp file if not saving
            output_path = getattr(self, "streaming_output_path", None)
            save_to_output = getattr(self, "streaming_save_to_output", True)
            if not save_to_output and output_path:
                self._streaming_temp_to_clean = output_path
                QtCore.QTimer.singleShot(30000, self._cleanup_streaming_temp)
            self.streaming_output_path = None

    def _play_streaming_result(self, output_path, save_to_output):
        if output_path and os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
            try:
                from measurements.tools.webcam_capture import play_video
                play_video(output_path)
            except Exception:
                pass

        if not save_to_output and output_path and os.path.isfile(output_path):
            self._streaming_temp_to_clean = output_path
            QtCore.QTimer.singleShot(30000, self._cleanup_streaming_temp)

        self.streaming_output_path = None

    def _cleanup_streaming_temp(self):
        temp_path = getattr(self, "_streaming_temp_to_clean", None)
        if temp_path and os.path.isfile(temp_path):
            try:
                os.remove(temp_path)
                self._streaming_temp_to_clean = None
            except OSError:
                pass

    # ---- end streaming methods ----

    def apply_transfer_profile_for_start(self):
        profile_key = getattr(self, "selected_transfer_profile_key", self.transfer_profile_key)
        if profile_key not in self.transfer_profiles:
            profile_key = "compat"
        if profile_key == self.transfer_profile_key:
            return True

        if hasattr(self, "flowgraph_started") and self.flowgraph_started.is_set():
            try:
                self.stop()
                self.wait()
                self.flowgraph_started.clear()
            except RuntimeError as exc:
                print("flowgraph restart before profile switch skipped: %s" % exc, file=sys.stderr)
                return False

            if not self.apply_transfer_profile(profile_key):
                return False

            self.start()
            self.flowgraph_started.set()
            return True

        return self.apply_transfer_profile(profile_key)


    def scan_video_files(self):
        try:
            files = []
            for name in os.listdir(self.input_dir):
                path = os.path.join(self.input_dir, name)
                if os.path.isfile(path) and os.path.splitext(name)[1].lower() in self.video_extensions:
                    files.append(name)
            return sorted(files, key=str.lower)
        except OSError:
            return []

    def output_path_for(self, file_name):
        if file_name:
            return os.path.join(self.output_dir, "output_" + os.path.basename(file_name))
        return os.path.join(self.output_dir, "output_no_video.dat")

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
        subtitle_label = Qt.QLabel("测量数据、误码分析和视频质量统一在这里管理；主窗口只负责视频发射。")
        subtitle_label.setStyleSheet("color: #59677c;")
        header_layout.addWidget(title_label)
        header_layout.addWidget(subtitle_label)
        window_layout.addWidget(header)

        tabs = Qt.QTabWidget()
        window_layout.addWidget(tabs)

        # === Tab 0: 本次测量 ===
        current_tab = Qt.QWidget()
        current_layout = Qt.QVBoxLayout(current_tab)
        current_layout.setContentsMargins(12, 12, 12, 12)
        current_layout.setSpacing(10)

        self.measurement_current_label = Qt.QLabel()
        self.measurement_current_label.setWordWrap(True)
        self.measurement_current_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        current_layout.addWidget(self.measurement_current_label)

        self.measurement_result_label = Qt.QLabel("本次结果: 等待传输完成")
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

        # === Tab 1: 分析结果 ===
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

        analysis_group = Qt.QGroupBox("误码/视频质量")
        analysis_layout = Qt.QGridLayout(analysis_group)
        self.file_analysis_label = Qt.QLabel("文件差异: 传输完成后自动分析，也可手动重算")
        self.file_analysis_label.setWordWrap(True)
        self.video_quality_label = Qt.QLabel("视频质量: 传输完成后自动计算 PSNR、SSIM、可播放时长")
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

        # === Tab 2: 历史记录 ===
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
            "视频",
            "距离(m)",
            "天线",
            "TX Gain",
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
        self.update_measurement_current_info()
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
        Qt.QMessageBox.information(self, "没有可分析记录", "请先完成一次传输，或在历史记录表中选择一条记录。")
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
            self.video_quality_label.setText("视频质量: 正在自动计算 PSNR、SSIM、可播放时长...")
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
            "success": "成功",
            "crc_failed": "CRC失败",
            "incomplete": "不完整",
            "discarded": "已丢弃",
            "unknown": "未知",
        }
        return labels.get(status or "unknown", status or "未知")

    def crc_match_text(self, value):
        if value is None:
            return "-"
        return "通过" if int(value) == 1 else "失败"

    def update_measurement_current_info(self):
        if not hasattr(self, "measurement_current_label"):
            return
        input_size = os.path.getsize(self.input_file_path) if self.input_file_path and os.path.isfile(self.input_file_path) else 0
        video_name = self.file_name or "未选择"
        output_path = self.output_file_name or "-"
        text = (
            "当前测试: %s\n"
            "频率: %.3f GHz    采样率: %.0f S/s    TX Gain: %s\n"
            "输入大小: %s    输出文件: %s"
        ) % (
            video_name,
            self.freq / 1e9,
            self.samp_rate_after_constellation,
            self.tx_gain,
            self.format_file_size(input_size),
            output_path,
        )
        self.measurement_current_label.setText(text)

    def begin_measurement_session(self):
        if not self.input_file_path or not os.path.isfile(self.input_file_path):
            self.current_measurement = None
            return

        input_size = os.path.getsize(self.input_file_path)
        source_crc = "%08x" % (getattr(self.epy_block_1, "file_crc32", 0) & 0xFFFFFFFF)
        started_at = now_text()
        self.current_measurement = {
            "source_file": self.input_file_path,
            "output_file": self.output_file_name,
            "center_freq_hz": float(self.freq),
            "sample_rate": float(self.samp_rate_after_constellation),
            "tx_gain": float(self.tx_gain),
            "input_size_bytes": int(input_size),
            "started_at": started_at,
            "started_at_epoch": time.time(),
            "source_crc32": source_crc,
        }
        self.pending_measurement = None
        self.set_pending_measurement_buttons(False)
        self.last_transfer_status_update = 0.0
        if hasattr(self, "file_analysis_label"):
            self.file_analysis_label.setText("文件差异: 等待传输完成后自动分析")
        if hasattr(self, "video_quality_label"):
            self.video_quality_label.setText("视频质量: 等待传输完成后自动计算")
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText("本次结果: 正在测量，等待视频传输完成。")
        self.update_measurement_current_info()

    def finish_measurement_session(self):
        if not self.current_measurement:
            return

        finished_epoch = time.time()
        record = dict(self.current_measurement)
        output_file = record.get("output_file")
        output_exists = bool(output_file and os.path.isfile(output_file))
        output_size = os.path.getsize(output_file) if output_exists else 0
        output_crc = compute_crc32(output_file) if output_exists else None
        source_crc = record.get("source_crc32")
        duration = max(0.001, finished_epoch - record.get("started_at_epoch", finished_epoch))
        crc_match = bool(source_crc and output_crc and source_crc.lower() == output_crc.lower())

        if not output_exists or output_size != record.get("input_size_bytes"):
            status = "incomplete"
        elif crc_match:
            status = "success"
        else:
            status = "crc_failed"

        record.update({
            "created_at": now_text(),
            "finished_at": now_text(),
            "duration_seconds": duration,
            "throughput_bytes_per_second": output_size / duration,
            "output_size_bytes": int(output_size),
            "output_crc32": output_crc,
            "crc_match": 1 if crc_match else 0,
            "status": status,
        })
        # TX-only: no get_link_stats available; set RX stats to empty
        record.update({
            "decoded_frame_count": None,
            "missing_frame_count": None,
            "duplicate_frame_count": None,
            "max_consecutive_missing_frames": None,
            "per_proxy": None,
        })
        record.pop("started_at_epoch", None)
        self.pending_measurement = record
        self.current_measurement = None
        self.set_pending_measurement_buttons(False)
        if hasattr(self, "discard_measurement_button"):
            self.discard_measurement_button.setEnabled(True)
        self.show_measurement_window()

        summary = self.format_measurement_summary(record)
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText(summary)
        self.start_auto_metric_analysis(record)
        Qt.QMessageBox.information(
            self.measurement_window if hasattr(self, "measurement_window") else self,
            "本次测量完成",
            summary + "\n\n测量窗口正在自动计算文件差异、PSNR、SSIM、可播放时长和 VMAF 环境状态；完成后即可保存。",
        )

        if getattr(self, "is_webcam_transfer", False) and hasattr(self, "output_file_name"):
            self.is_webcam_transfer = False
            QtCore.QTimer.singleShot(1500, lambda: self._play_webcam_result(self.output_file_name))

    def format_measurement_summary(self, record):
        duration = record.get("duration_seconds") or 0
        throughput = (record.get("throughput_bytes_per_second") or 0) / 1024.0
        per_text = "-"
        if record.get("per_proxy") is not None:
            per_text = "%.6f%%" % (record.get("per_proxy") * 100.0)
        diff_text = "-"
        if record.get("diff_bytes") is not None:
            diff_text = str(record.get("diff_bytes"))
        diff_region_text = record.get("diff_region") or "-"
        psnr_text = "-" if record.get("psnr_avg") is None else "%.3f" % record.get("psnr_avg")
        ssim_text = "-" if record.get("ssim_all") is None else "%.6f" % record.get("ssim_all")
        vmaf_text = "-" if record.get("vmaf") is None else "%.3f" % record.get("vmaf")
        playable_text = "-" if record.get("playable_duration_seconds") is None else "%.3f s" % record.get("playable_duration_seconds")
        return (
            "本次结果: %s\n"
            "视频: %s\n"
            "输入/输出大小: %s / %s\n"
            "耗时: %.1f s    有效吞吐率: %.2f KB/s\n"
            "CRC: %s -> %s    校验: %s\n"
            "PER近似: %s    差异字节: %s    错误分布: %s\n"
            "视频质量: PSNR=%s dB    SSIM=%s    VMAF=%s    可播放=%s"
        ) % (
            self.status_text(record.get("status")),
            os.path.basename(record.get("source_file") or ""),
            self.format_file_size(record.get("input_size_bytes") or 0),
            self.format_file_size(record.get("output_size_bytes") or 0),
            duration,
            throughput,
            crc_text(record.get("source_crc32")),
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
            Qt.QMessageBox.information(self, "没有待保存数据", "当前没有传输完成后待保存的测量记录。")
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
            "视频: %s" % os.path.basename(record.get("source_file") or ""),
            "输入文件: %s" % (record.get("source_file") or "-"),
            "输出文件: %s" % (record.get("output_file") or "-"),
            "中心频率: %s Hz    采样率: %s S/s" % (record.get("center_freq_hz") or "-", record.get("sample_rate") or "-"),
            "TX Gain: %s" % (record.get("tx_gain") or "-"),
            "距离: %s m    天线: %s" % ("-" if record.get("distance_m") is None else record.get("distance_m"), record.get("antenna_name") or "-"),
            "测试场景: %s" % (record.get("scenario") or "-"),
            "",
            "【传输结果】",
            "状态: %s    CRC: %s" % (self.status_text(record.get("status")), self.crc_match_text(record.get("crc_match"))),
            "输入/输出大小: %s / %s" % (self.format_file_size(record.get("input_size_bytes") or 0), self.format_file_size(record.get("output_size_bytes") or 0)),
            "开始/结束: %s / %s" % (record.get("started_at") or "-", record.get("finished_at") or "-"),
            "耗时: %s s    有效吞吐率: %s KB/s" % (
                self.format_optional_float(record.get("duration_seconds"), 3),
                self.format_optional_float((record.get("throughput_bytes_per_second") or 0) / 1024.0, 3),
            ),
            "源CRC32: %s    输出CRC32: %s" % (crc_text(record.get("source_crc32")), crc_text(record.get("output_crc32"))),
            "",
            "【CRC失败定位 / 端到端误码】",
            "差异字节: %s    字节错率: %s    bit错率近似: %s" % (
                "-" if record.get("diff_bytes") is None else record.get("diff_bytes"),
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
            "【视频质量】",
            "PSNR: %s dB    SSIM: %s    VMAF: %s    可播放时长: %s s" % (
                self.format_optional_float(record.get("psnr_avg"), 3),
                self.format_optional_float(record.get("ssim_all"), 6),
                self.format_optional_float(record.get("vmaf"), 3),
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
                record.get("id"),
                record.get("created_at") or "",
                os.path.basename(record.get("source_file") or ""),
                "" if record.get("distance_m") is None else "%.2f" % record.get("distance_m"),
                record.get("antenna_name") or "",
                str(record.get("tx_gain") or "-"),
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
        try:
            return int(item.text())
        except ValueError:
            return None

    def delete_selected_measurement(self):
        record_id = self.selected_measurement_id()
        if record_id is None:
            Qt.QMessageBox.information(self, "未选择记录", "请先在历史记录表中选择一条测量记录。")
            return
        reply = Qt.QMessageBox.question(
            self,
            "删除测量记录",
            "只删除数据库中的测量记录 #%d，不会删除 input/output 里的视频文件。继续吗？" % record_id,
            Qt.QMessageBox.Yes | Qt.QMessageBox.No,
            Qt.QMessageBox.No,
        )
        if reply != Qt.QMessageBox.Yes:
            return
        self.measurement_store.delete_record(record_id)
        self.load_measurement_history()
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText("已删除测量记录 #%d，视频文件未删除。" % record_id)

    def export_measurement_history(self):
        path = self.measurement_store.export_csv()
        if hasattr(self, "measurement_result_label"):
            self.measurement_result_label.setText("已导出 CSV: " + path)
        Qt.QMessageBox.information(self, "导出完成", "测量历史已导出到:\n" + path)

    def populate_video_combo(self, preferred_file=None):
        current = preferred_file or self.file_name
        self.video_files = self.scan_video_files()
        self.file_combo.blockSignals(True)
        self.file_combo.clear()
        if self.video_files:
            self.file_combo.addItems(self.video_files)
            index = self.video_files.index(current) if current in self.video_files else 0
            self.file_combo.setCurrentIndex(index)
            self.file_name = self.video_files[index]
            self.input_file_path = os.path.join(self.input_dir, self.file_name)
            self.output_file_name = self.output_path_for(self.file_name)
        else:
            self.file_name = ""
            self.input_file_path = None
            self.output_file_name = self.output_path_for("")
        self.file_combo.blockSignals(False)
        self.update_file_controls()
        self.update_output_label()

    def refresh_video_list(self):
        if self.transfer_active:
            return
        self.populate_video_combo()

    def start_selected_transfer(self):
        if self.transfer_active:
            return
        if self.pending_measurement:
            reply = Qt.QMessageBox.question(
                self,
                "有未保存的测量结果",
                "上一条测量结果还没有保存。丢弃它并开始新的传输吗？",
                Qt.QMessageBox.Yes | Qt.QMessageBox.No,
                Qt.QMessageBox.No,
            )
            if reply != Qt.QMessageBox.Yes:
                return
            self.discard_pending_measurement()
        self.set_button_msg(1)

    def check_transfer_complete(self):
        if not self.transfer_active:
            return
        if getattr(self, "is_streaming_transfer", False):
            return
        if not hasattr(self, "epy_block_1"):
            return
        now = time.time()
        if now - self.last_transfer_status_update >= 2.0:
            self.last_transfer_status_update = now
            elapsed = 0.0
            if self.current_measurement:
                elapsed = max(0.0, now - self.current_measurement.get("started_at_epoch", now))
            mode_label = self.current_transfer_profile().get("label", "传输")
            self.update_output_label(
                "正在发送(%s): 同步训练中，已 %.0f 秒；接收端识别文件头后将开始接收数据。"
                % (mode_label, elapsed)
            )
        if getattr(self.epy_block_1, "transfer_completed", False):
            self.transfer_active = False
            self.update_file_controls()
            self.update_output_label("发送完成，正在统计测量结果: " + self.file_name)
            QtCore.QTimer.singleShot(1000, self.finalize_completed_transfer)

    def finalize_completed_transfer(self):
        self.finish_measurement_session()
        self.update_output_label("发送完成: " + self.file_name + "    输出文件: " + self.output_file_name)

    def on_file_selection_changed(self, index):
        if index < 0 or self.transfer_active:
            return
        self.file_name = self.file_combo.itemText(index)
        self.input_file_path = os.path.join(self.input_dir, self.file_name)
        self.output_file_name = self.output_path_for(self.file_name)
        self.update_output_label()

    def update_file_controls(self):
        has_files = len(self.video_files) > 0
        can_change = (not self.transfer_active)
        if hasattr(self, "file_combo"):
            self.file_combo.setEnabled(has_files and can_change)
        if hasattr(self, "refresh_files_button"):
            self.refresh_files_button.setEnabled(can_change)
        if hasattr(self, "transfer_profile_combo"):
            self.transfer_profile_combo.setEnabled(can_change)
        if hasattr(self, "send_toggle_button"):
            self.send_toggle_button.setEnabled(has_files and can_change)
        if hasattr(self, "webcam_capture_button"):
            is_webcam = (getattr(self, "selected_transfer_profile_key", self.transfer_profile_key) == "webcam"
                         or self.transfer_profile_key == "webcam")
            self.webcam_capture_button.setEnabled(
                is_webcam and can_change and bool(self.selected_webcam_camera)
            )
        if hasattr(self, "streaming_start_btn"):
            is_streaming = (getattr(self, "selected_transfer_profile_key", self.transfer_profile_key) == "streaming"
                            or self.transfer_profile_key == "streaming")
            has_cam = bool(getattr(self, "selected_webcam_camera", None))
            self.streaming_start_btn.setEnabled(
                is_streaming and can_change and has_cam and not getattr(self, "is_streaming_transfer", False)
            )
            self.streaming_save_cb.setEnabled(is_streaming and can_change and not getattr(self, "is_streaming_transfer", False))

    def update_output_label(self, message=None):
        if not hasattr(self, "output_path_label"):
            return
        if message is not None:
            self.output_path_label.setText(message)
        elif self.file_name:
            details = ""
            if self.input_file_path and os.path.isfile(self.input_file_path):
                size = os.path.getsize(self.input_file_path)
                profile = self.current_transfer_profile()
                estimated_seconds = size / max(1, profile["frame_rate_factor"]*profile["payload_data_len"])
                details = "    大小: %s    预计约: %s" % (self.format_file_size(size), self.format_duration(estimated_seconds))
            self.output_path_label.setText("输出文件: " + self.output_file_name + details)
        else:
            self.output_path_label.setText("input 文件夹中没有可发送视频。请放入 mp4/mkv/avi/mov/wmv/flv/ts/m4v/webm 后点击刷新。")
        self.update_measurement_current_info()

    def prepare_selected_transfer(self):
        if getattr(self, "is_streaming_transfer", False):
            return True
        if not self.file_name or not self.input_file_path or not os.path.isfile(self.input_file_path):
            self.populate_video_combo()
            self.update_output_label("未找到可发送视频。请检查 input 文件夹后点击刷新。")
            return False

        self.output_file_name = self.output_path_for(self.file_name)
        if not self.epy_block_1.load_file(self.input_file_path):
            self.update_output_label("加载发送视频失败: " + self.input_file_path)
            return False

        self.begin_measurement_session()
        self.update_output_label("正在发送: " + self.file_name + "    输出文件: " + self.output_file_name)
        return True

    def closeEvent(self, event):
        self.settings = Qt.QSettings("gnuradio/flowgraphs", "qpsk_tx")
        self.settings.setValue("geometry", self.saveGeometry())
        self.stop()
        self.wait()

        # Clean up stale webcam/streaming temp files (older than 1 hour)
        try:
            import glob
            import time as _time
            now = _time.time()
            for pattern in ["webcam_capture_*.mp4", "streaming_*.h264", "sdr_streaming_*.h264"]:
                for f in glob.glob(os.path.join(self.input_dir, pattern)):
                    try:
                        if now - os.path.getmtime(f) > 3600:
                            os.remove(f)
                    except OSError:
                        pass
                for f in glob.glob(os.path.join(tempfile.gettempdir(), pattern)):
                    try:
                        if now - os.path.getmtime(f) > 3600:
                            os.remove(f)
                    except OSError:
                        pass
        except Exception:
            pass

        event.accept()

    def get_repet(self):
        return self.repet

    def set_repet(self, repet):
        self.repet = repet
        self.set_one_frame_data(len(self.preamble)+4*self.repet+(self.payload_data_len)*self.repet)
        if hasattr(self, "epy_block_1"):
            self.epy_block_1.configure(repet=self.repet)

    def get_preamble(self):
        return self.preamble

    def set_preamble(self, preamble):
        self.preamble = preamble
        self.set_one_frame_data(len(self.preamble)+4*self.repet+(self.payload_data_len)*self.repet)

    def get_payload_data_len(self):
        return self.payload_data_len

    def set_payload_data_len(self, payload_data_len):
        self.payload_data_len = payload_data_len
        self.set_one_frame_data(len(self.preamble)+4*self.repet+(self.payload_data_len)*self.repet)
        if hasattr(self, "epy_block_1"):
            self.epy_block_1.configure(payload_data_len=self.payload_data_len)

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
        if hasattr(self, "qtgui_time_sink_x_1_1_0"):
            self.qtgui_time_sink_x_1_1_0.set_samp_rate(int(self.bit_rate/8))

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

    def get_nfilts(self):
        return self.nfilts

    def set_nfilts(self, nfilts):
        self.nfilts = nfilts
        self.set_rrc_taps(firdes.root_raised_cosine(self.nfilts, self.nfilts, 1.0/float(self.sps), 0.35, 11*self.sps*self.nfilts))

    def get_file_name(self):
        return self.file_name

    def set_file_name(self, file_name):
        self.file_name = file_name
        self.input_file_path = os.path.join(self.input_dir, self.file_name) if self.file_name else None
        self.set_output_file_name(self.output_path_for(self.file_name))

    def get_tx_gain(self):
        return self.tx_gain

    def set_tx_gain(self, tx_gain):
        self.tx_gain = tx_gain
        if hasattr(self, "uhd_usrp_sink_0"):
            self.uhd_usrp_sink_0.set_gain(self.tx_gain, 0)
        self.update_measurement_current_info()

    def get_samp_rate_after_constellation(self):
        return self.samp_rate_after_constellation

    def set_samp_rate_after_constellation(self, samp_rate_after_constellation):
        self.samp_rate_after_constellation = samp_rate_after_constellation
        if hasattr(self, "blocks_throttle2_1"):
            self.blocks_throttle2_1.set_sample_rate(self.samp_rate_after_constellation)
        if hasattr(self, "uhd_usrp_sink_0"):
            self.uhd_usrp_sink_0.set_samp_rate(self.samp_rate_after_constellation)
        self.update_measurement_current_info()

    def get_rrc_taps(self):
        return self.rrc_taps

    def set_rrc_taps(self, rrc_taps):
        self.rrc_taps = rrc_taps

    def get_output_file_name(self):
        return self.output_file_name

    def set_output_file_name(self, output_file_name):
        self.output_file_name = output_file_name
        self.update_measurement_current_info()

    def get_freq(self):
        return self.freq

    def set_freq(self, freq):
        self.freq = freq
        self.uhd_usrp_sink_0.set_center_freq(int(self.freq), 0)
        self.update_measurement_current_info()

    def get_excess_bw(self):
        return self.excess_bw

    def set_excess_bw(self, excess_bw):
        self.excess_bw = excess_bw

    def get_button_msg(self):
        return self.button_msg

    def set_button_msg(self, button_msg):
        self.button_msg = button_msg
        if not hasattr(self, "epy_block_1"):
            return

        msg = pmt.cons(pmt.PMT_NIL, pmt.from_long(int(button_msg)))
        if int(button_msg) == 1:
            if not getattr(self, "is_streaming_transfer", False):
                if not self.apply_transfer_profile_for_start():
                    return
                if not self.prepare_selected_transfer():
                    self.transfer_active = False
                    self.epy_block_1.handle_msg(pmt.cons(pmt.PMT_NIL, pmt.from_long(0)))
                    self.update_file_controls()
                    return
            self.transfer_active = True
            self.update_file_controls()
            self.epy_block_1.handle_msg(msg)
        else:
            self.transfer_active = False
            self.epy_block_1.handle_msg(msg)
            self.update_file_controls()
            self.update_output_label()

    def get_bandwidth(self):
        return self.bandwidth

    def set_bandwidth(self, bandwidth):
        self.bandwidth = bandwidth


def main(top_block_cls=qpsk_tx, options=None):

    qapp = Qt.QApplication(sys.argv)

    try:
        print("正在初始化 B210 发射端 (serial=JIAQSGL)...")
        tb = top_block_cls()
    except RuntimeError as exc:
        print("\n错误: 无法初始化 UHD/USRP 设备。", file=sys.stderr)
        print("预期设备地址: serial=JIAQSGL", file=sys.stderr)
        print("请确认 B210 已连接、未被其他程序占用、uhd_find_devices 能看到该设备。", file=sys.stderr)
        print("原始错误: %s" % exc, file=sys.stderr)
        input("按 Enter 键退出...")
        return 1
    except Exception as exc:
        print("\n未预期的错误: %s" % exc, file=sys.stderr)
        import traceback
        traceback.print_exc()
        input("按 Enter 键退出...")
        return 1

    print("B210 初始化完成，启动发射流图...")
    tb.start()
    tb.flowgraph_started.set()

    tb.show()
    print("发射控制台已启动。")

    def sig_handler(sig=None, frame=None):
        tb.stop()
        tb.wait()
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
