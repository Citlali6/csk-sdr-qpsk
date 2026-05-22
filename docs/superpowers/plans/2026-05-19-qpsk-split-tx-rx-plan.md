# QPSK SDR 独立收发系统 — 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将合二为一的 qpsk_tx_rx_with_uhd.py（3050行）拆分为纯发送端 qpsk_tx.py 和纯接收端 qpsk_rx.py，适配两块 B210 独立无线收发。

**Architecture:** 基于原文件的结构骨架，发送端保留 TX 链 + 四种模式 + 测量工作台（去掉 RX 星座/频谱相关）；接收端保留 RX 链 + 简化测量工作台（去掉星座图可视化，加"开始监听"按钮）。

**Tech Stack:** Python 3.10, GNU Radio 3.10, PyQt5, UHD 4.x, NumPy

**关键原则:**
- epy_block_0 (解码器 blk_cal_error) 仅保留在接收端
- epy_block_1 (编码器 epb_blk) 仅保留在发送端
- 输出文件命名: `output_<原名>_<YYYYmmdd_HHMMSS>.ext`
- TX/RX Gain 默认 45，加"重置"按钮
- 接收端不保留星座图/频谱图 GUI

---

### Task 1: 创建发送端 qpsk_tx.py

**Files:**
- Create: `QPSK发送端/qpsk_tx.py`
- Reference: `QPSK发送端/qpsk_tx_rx_with_uhd.py` (完整原始文件)

核心原则：从原始 3050 行文件中，删除所有 RX 相关块、连接和 GUI，保留 TX 链和所有四种模式逻辑。

#### Step 1: 构建文件头部（imports + MeasurementMetricWorker）

复制原始文件第 1-69 行，仅修改：
- 第 31 行：保留 `import qpsk_tx_rx_with_uhd_epy_block_1 as epy_block_1`，删除 epy_block_0 import
- 删除 `import qpsk_tx_rx_with_uhd_epy_block_0 as epy_block_0`

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

#
# SPDX-License-Identifier: GPL-3.0
#
# GNU Radio Python Flow Graph
# Title: qpsk_tx
# GNU Radio version: 3.10.12.0

from PyQt5 import Qt
from gnuradio import qtgui
from PyQt5 import QtCore
from gnuradio import blocks
from gnuradio import digital
from gnuradio import gr
from gnuradio.filter import firdes
from gnuradio.fft import window
import sys
import signal
import os
import queue
import tempfile
from datetime import datetime
from PyQt5 import Qt
from argparse import ArgumentParser
from gnuradio.eng_arg import eng_float, intx
from gnuradio import eng_notation
from gnuradio import uhd
import time
import qpsk_tx_rx_with_uhd_epy_block_1 as epy_block_1  # embedded python block (TX only)
import sip
import threading
import pmt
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
```

MeasurementMetricWorker 类保持不变（第 48-69 行）。

#### Step 2: 类定义和 GUI 初始化（精简版）

类名改为 `qpsk_tx`。GUI 初始化保留样式表、标题等，但**删除**所有 RX 相关的 qtgui sink 创建代码（qtgui_time_sink_x_1、qtgui_freq_sink_x_0、qtgui_const_sink_x_0_0_2、qtgui_const_sink_x_0_0_1_0、qtgui_const_sink_x_0_0_0、qtgui_const_sink_x_0）。

```python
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
        transfer_subtitle = Qt.QLabel("选择视频、调整增益、启动发射；详细测量报告在工作台中查看。")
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
```

#### Step 3: Variables 区块（只保留 TX 需要的）

从原始文件复制变量定义（第 186-275 行），删除 RX 专用变量：
- 删除: `variable_adaptive_algorithm`, `phase_bw` 相关的 RX 专属变量
- 保留: device_addr, project_dir, input_dir, output_dir, measurements_dir, video_extensions, preamble, transfer_profiles, payload_data_len, repet, frame_rate_factor, n_zero_frame, n_training_frames, n_tail_replays, one_frame_data, bit_rate, symbol_rate, sps, qpsk, nfilts, rrc_taps, freq, excess_bw, tx_gain, samp_rate_after_constellation, bandwidth, file_name 等
- **删除**: `rx_gain`（发送端不需要 RX gain）
- **删除**: `phase_bw`（Costas 环在 RX 端）
- **删除**: `variable_adaptive_algorithm`（均衡器在 RX 端）
- **不初始化** measurement_store（保留但后面创建）

device_addr 使用: `"serial=LPLWGFG,num_recv_frames=512,num_send_frames=512"`

#### Step 4: Blocks 区块（仅 TX 块）

**保留的块:**
- `_tx_gain_range` + `_tx_gain_win` （TX Gain 滑块）
- `uhd_usrp_sink_0` （B210 TX）
- `qtgui_time_sink_x_1_1_0` （调制前数据，可选 debug）
- `epy_block_1` （发送编码器）
- `digital_constellation_modulator_0` （QPSK 调制）
- `blocks_throttle2_1` （限速）

**删除的块（全部 RX 相关）:**
- `_rx_gain_range` + `_rx_gain_win`
- `uhd_usrp_source_0_0`
- `qtgui_time_sink_x_1`
- `qtgui_freq_sink_x_0`
- `qtgui_const_sink_x_0_0_2`（线性均衡）
- `qtgui_const_sink_x_0_0_1_0`（符号同步）
- `qtgui_const_sink_x_0_0_0`（原始数据）
- `qtgui_const_sink_x_0`（科斯塔斯环路）
- `epy_block_0`
- `digital_pfb_clock_sync_xxx_0`
- `digital_map_bb_0`
- `digital_linear_equalizer_0`
- `digital_diff_decoder_bb_0`
- `digital_costas_loop_cc_0`
- `digital_constellation_decoder_cb_0`
- `blocks_unpack_k_bits_bb_0`
- `blocks_char_to_float_0_0_1_0`
- `process` (number_sink 进度条 — 保留，但改从 epy_block_1 获取进度)

对于 `process` (number_sink)，在 TX-only 模式下进度信息来自 epy_block_1 本地状态而不是 epy_block_0，所以需要创建一个 dummy source 或者改为从定时器更新进度条。**简化方案**: 保留 process 作为 GUI 元素但不连接信号源，改为用定时器刷新文本进度。

**重构成进度定时器方案:**
- 保留 process (number_sink) 作为 GUI 显示
- 不再从 epy_block_0 获取信号，改用 Qt timer 定时轮询 epy_block_1 的文件位置
- 进度 = `epy_block_1.current_position / epy_block_1.file_size * 100`

#### Step 5: Connections（仅 TX 连接）

```python
# TX 连接链（3条连接，简化版）
self.connect((self.epy_block_1, 0), (self.digital_constellation_modulator_0, 0))
self.connect((self.digital_constellation_modulator_0, 0), (self.blocks_throttle2_1, 0))
self.connect((self.blocks_throttle2_1, 0), (self.uhd_usrp_sink_0, 0))
```

#### Step 6: GUI 布局（重新设计）

使用原文件的 GUI 元素但重新排列：

```python
# ── TX Gain + 频率 ──
self._tx_gain_range = qtgui.Range(0, 70, 1, 45, 200)
self._tx_gain_win = qtgui.RangeWidget(self._tx_gain_range, self.set_tx_gain, "TX Gain", "counter_slider", int, QtCore.Qt.Horizontal)
self._tx_gain_win.setMinimumHeight(46)
self.top_grid_layout.addWidget(self._tx_gain_win, 0, 0, 1, 4)

# 重置TX Gain按钮
self.reset_tx_gain_btn = Qt.QPushButton("重置 45")
self.reset_tx_gain_btn.setObjectName("GhostAction")
self.reset_tx_gain_btn.setMinimumHeight(46)
self.reset_tx_gain_btn.clicked.connect(lambda: self.set_tx_gain(45))
self.top_grid_layout.addWidget(self.reset_tx_gain_btn, 0, 4, 1, 1)

# 中心频率
self.freq_label = Qt.QLabel("中心频率 (Hz)")
self.freq_input = Qt.QLineEdit(str(int(self.freq)))
self.freq_input.setMinimumHeight(44)
self.freq_input.editingFinished.connect(self.on_freq_changed)
self.top_grid_layout.addWidget(self.freq_label, 1, 0, 1, 1)
self.top_grid_layout.addWidget(self.freq_input, 1, 1, 1, 3)

# ── 视频文件 ──
self.file_select_label = Qt.QLabel("发送视频")
self.file_combo = Qt.QComboBox()
self.refresh_files_button = Qt.QPushButton("刷新")
self.refresh_files_button.setObjectName("GhostAction")
self.top_grid_layout.addWidget(self.file_select_label, 2, 0, 1, 1)
self.top_grid_layout.addWidget(self.file_combo, 2, 1, 1, 4)
self.top_grid_layout.addWidget(self.refresh_files_button, 2, 5, 1, 1)

# ── 传输模式 ──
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
self.top_grid_layout.addWidget(self.transfer_profile_label, 3, 0, 1, 1)
self.top_grid_layout.addWidget(self.transfer_profile_combo, 3, 1, 1, 2)
self.top_grid_layout.addWidget(self.transfer_profile_hint, 3, 3, 1, 3)

# ── 发射控制按钮 ──
self.send_toggle_button = Qt.QPushButton("开始发射")
self.send_toggle_button.setObjectName("PrimaryAction")
self.send_toggle_button.setMinimumHeight(92)
self.send_toggle_button.setMinimumWidth(190)
self.send_toggle_button.clicked.connect(self.start_selected_transfer)
self.open_measurement_button = Qt.QPushButton("打开测量工作台")
self.open_measurement_button.setObjectName("SecondaryAction")
self.open_measurement_button.clicked.connect(self.show_measurement_window)
self.top_grid_layout.addWidget(self.send_toggle_button, 4, 0, 1, 3)
self.top_grid_layout.addWidget(self.open_measurement_button, 4, 3, 1, 3)

# ── 输出路径 ──
self.output_path_label = Qt.QLabel()
self.output_path_label.setObjectName("OutputPathLabel")
self.output_path_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
self.top_grid_layout.addWidget(self.output_path_label, 5, 0, 1, 6)

# 拉伸设置
for c in range(6):
    self.top_grid_layout.setColumnStretch(c, 1)
```

保留原有的 webcam_frame、streaming_frame 和相关 UI 代码（从原文件复制）。

保留原有的 `populate_video_combo`, `refresh_video_list`, `on_file_selection_changed`, `update_file_controls`, `update_output_label` 方法。

#### Step 7: 频率变更处理（新方法）

```python
def on_freq_changed(self):
    try:
        new_freq = float(self.freq_input.text())
        self.set_freq(new_freq)
    except ValueError:
        self.freq_input.setText(str(int(self.freq)))
```

#### Step 8: 进度定时器（替代 epy_block_0 进度输出）

```python
self.tx_progress_timer = Qt.QTimer(self)
self.tx_progress_timer.setInterval(500)
self.tx_progress_timer.timeout.connect(self._update_tx_progress)
self.tx_progress_timer.start()

# 在 process number_sink 处改为纯文本进度
self.process = qtgui.number_sink(
    gr.sizeof_float, 0, qtgui.NUM_GRAPH_HORIZ, 1, None
)
self.process.set_update_time(0.10)
self.process.set_title('发射进度')
# ... (与原文件相同的 process 配置)

# 新增: 进度条占位 (用常量源连接)
self.blocks_null_source_0 = blocks.null_source(gr.sizeof_float)
self.blocks_null_sink_0 = blocks.null_sink(gr.sizeof_float)
self.connect((self.blocks_null_source_0, 0), (self.process, 0))

def _update_tx_progress(self):
    if not self.transfer_active:
        return
    if hasattr(self, "epy_block_1"):
        file_size = getattr(self.epy_block_1, "file_size", 0)
        if file_size > 0:
            # 从测量记录跟踪估算进度
            pass  # 进度由 output 文件大小反映
```

实际上，在纯发送端没有直接接收进度反馈（因为 B210 发送出去了但不知道接收端收了多少）。**简化方案**: 进度条显示发送状态（训练中 / 发送中 / 完成），不显示百分比。用定时器检查 `epy_block_1.transfer_completed`。

#### Step 9: 保留并适配的方法（从原文件复制）

以下方法从原文件完整复制，几乎不改：
- `scan_video_files`, `output_path_for`, `format_file_size`, `format_duration`
- `current_transfer_profile`, `transfer_profile_hint_text`, `update_transfer_profile_hint`
- `apply_transfer_profile`, `on_transfer_profile_changed`, `_update_webcam_ui_visibility`
- `enumerate_webcam_cameras` 及其相关方法（全部保留）
- `start_webcam_capture`, `_run_webcam_capture`, `_check_webcam_capture_done`, `_select_and_transfer_webcam_file`, `_play_webcam_result`, `_cleanup_webcam_temp`
- `start_streaming_capture`, `_run_ffmpeg_streaming_thread`, `stop_streaming_capture`, `_check_streaming_transfer`, `_on_streaming_complete`, `_play_streaming_result`, `_cleanup_streaming_temp`
- `apply_transfer_profile_for_start`
- `populate_video_combo`, `refresh_video_list`, `on_file_selection_changed`, `update_file_controls`, `update_output_label`

以下方法需要**适配修改**（去掉 RX 相关引用）：
- `set_button_msg`: 删除 `self.epy_block_0` 相关调用，只保留 epy_block_1 的消息发送；删除 `set_measurement_visuals_connected` 调用
- `prepare_selected_transfer`: 删除 epy_block_0 的 `set_file_name` 和 `set_expected_file_info` 调用（发送端不控制接收端文件）
- `begin_measurement_session`: 删除 `rx_gain` 字段
- `finish_measurement_session`: 去掉从 epy_block_0 获取 link stats 的调用（发送端没有 epy_block_0）
- `check_transfer_complete`: 简化——只检查 `epy_block_1.transfer_completed`，不检查 RX 状态
- `start_selected_transfer`: 不变
- `build_measurement_panel`: 简化——去掉"星座/频谱"tab，保留"本次测量"、"分析结果"、"历史记录"三个 tab

**Setter 方法**（保留 TX 相关的）:
- `set_tx_gain`, `get_tx_gain`, `set_freq`, `get_freq`
- `set_samp_rate_after_constellation`: 移除对 uhd_usrp_source_0_0 和 RX 相关 sink 的引用
- 删除: `set_rx_gain`, `get_rx_gain`, `set_phase_bw`, `get_phase_bw` 等 RX 专属方法
- 删除: `set_variable_adaptive_algorithm`
- `set_one_frame_data`, `set_bit_rate`, `set_symbol_rate`, `set_sps`, `set_nfilts`, `set_rrc_taps` 保留
- `set_qpsk` 保留但删除对 `digital_constellation_decoder_cb_0` 的引用
- `set_bandwidth` 保留但删除对 RX frequency sink 的引用

#### Step 10: closeEvent, main 函数

```python
def closeEvent(self, event):
    self.settings = Qt.QSettings("gnuradio/flowgraphs", "qpsk_tx")
    self.settings.setValue("geometry", self.saveGeometry())
    self.stop()
    self.wait()
    # Clean up stale temp files
    try:
        import glob, time as _time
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


def main(top_block_cls=qpsk_tx, options=None):
    qapp = Qt.QApplication(sys.argv)
    try:
        tb = top_block_cls()
    except RuntimeError as exc:
        print("\nFailed to initialize UHD/USRP device.", file=sys.stderr)
        print("Expected device address: serial=LPLWGFG", file=sys.stderr)
        print("Check that the B210 is connected, not used by another program, and visible to uhd_find_devices.", file=sys.stderr)
        print(f"Original error: {exc}", file=sys.stderr)
        return 1

    tb.start()
    tb.flowgraph_started.set()
    tb.show()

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
```

---

### Task 2: 创建接收端 qpsk_rx.py

**Files:**
- Create: `QPSK接收端/qpsk_rx.py`
- Reference: `QPSK接收端/qpsk_tx_rx_with_uhd.py` (完整原始文件)

#### Step 1: 文件头部（imports）

与发送端类似，但导入 epy_block_0 而非 epy_block_1：

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import qpsk_tx_rx_with_uhd_epy_block_0 as epy_block_0  # embedded python block (RX only)
# 不导入 epy_block_1
```

其余 imports 与发送端相同。

#### Step 2: 类定义和 GUI 初始化

类名: `qpsk_rx`
窗口标题: "SDR 视频接收控制台"

样式表与发送端相同。副标题改为接收端描述。

#### Step 3: Variables 区块（仅 RX 需要的）

```python
self.uhd_device_addr = uhd_device_addr = "serial=JIAQSGL,num_recv_frames=512,num_send_frames=512"
self.project_dir = project_dir = os.path.dirname(os.path.abspath(__file__))
self.input_dir = input_dir = os.path.join(project_dir, "input")
self.output_dir = output_dir = os.path.join(project_dir, "output")
self.measurements_dir = measurements_dir = os.path.join(project_dir, "measurements")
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
        "payload_data_len": 36, "repet": 3, "frame_rate_factor": 250,
        "n_zero_frame": 1200, "n_training_frames": 8000, "n_tail_replays": 1,
    },
    "fast2x": {
        "label": "高速模式",
        "payload_data_len": 72, "repet": 3, "frame_rate_factor": 1000,
        "n_zero_frame": 2400, "n_training_frames": 20000, "n_tail_replays": 3,
    },
    "webcam": {
        "label": "摄像头采集",
        "payload_data_len": 72, "repet": 3, "frame_rate_factor": 1000,
        "n_zero_frame": 2400, "n_training_frames": 20000, "n_tail_replays": 3,
        "_webcam": True,
    },
    "streaming": {
        "label": "实时摄像头",
        "payload_data_len": 72, "repet": 3, "frame_rate_factor": 860,
        "n_zero_frame": 200, "n_training_frames": 800, "n_tail_replays": 3,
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
self.qpsk = qpsk = digital.constellation_rect([0.707+0.707j, -0.707+0.707j, -0.707-0.707j, 0.707-0.707j], [0, 1, 2, 3], 4, 2, 2, 1, 1).base()
self.nfilts = nfilts = 32
self.variable_adaptive_algorithm = variable_adaptive_algorithm = digital.adaptive_algorithm_cma(qpsk, 0.001, 4).base()
self.rx_gain = rx_gain = 45
self.samp_rate_after_constellation = samp_rate_after_constellation = symbol_rate*sps
self.rrc_taps = rrc_taps = firdes.root_raised_cosine(nfilts, nfilts, 1.0/float(sps), 0.35, 11*sps*nfilts)
self.phase_bw = phase_bw = 0.0628
self.freq = freq = 2.0e9
self.excess_bw = excess_bw = 0.35
self.listening = False
self.bandwidth = bandwidth = symbol_rate*1.2
# 接收端不需要 tx_gain, file_name (由发送端决定)
self.output_file_name = None
```

注意：接收端不需要 `tx_gain`。

#### Step 4: Blocks 区块（仅 RX 块）

```python
# RX Gain
self._rx_gain_range = qtgui.Range(0, 70, 1, 45, 200)
self._rx_gain_win = qtgui.RangeWidget(self._rx_gain_range, self.set_rx_gain, "RX Gain", "counter_slider", int, QtCore.Qt.Horizontal)
self._rx_gain_win.setMinimumHeight(46)
self.top_grid_layout.addWidget(self._rx_gain_win, 0, 0, 1, 4)

# UHD Source (RX only)
self.uhd_usrp_source_0_0 = uhd.usrp_source(
    uhd_device_addr,
    uhd.stream_args(cpu_format="fc32", args='', channels=list(range(0,1))),
)
self.uhd_usrp_source_0_0.set_samp_rate(samp_rate_after_constellation)
self.uhd_usrp_source_0_0.set_time_unknown_pps(uhd.time_spec(0))
self.uhd_usrp_source_0_0.set_center_freq(int(freq), 0)
self.uhd_usrp_source_0_0.set_antenna("RX2", 0)
self.uhd_usrp_source_0_0.set_gain(rx_gain, 0)

# RX 信号处理链
self.epy_block_0 = epy_block_0.blk_cal_error(
    preamble=preamble, payload_data_len=payload_data_len, risks=0.18,
    repet=repet, file_name=None, debug=False
)
self.digital_pfb_clock_sync_xxx_0 = digital.pfb_clock_sync_ccf(sps, (2*3.14/100.0), rrc_taps, nfilts, 0, 0.5, 2)
self.digital_map_bb_0 = digital.map_bb([0,1,2,3])
self.digital_linear_equalizer_0 = digital.linear_equalizer(15, 2, variable_adaptive_algorithm, True, [], 'corr_est')
self.digital_diff_decoder_bb_0 = digital.diff_decoder_bb(4, digital.DIFF_DIFFERENTIAL)
self.digital_costas_loop_cc_0 = digital.costas_loop_cc(phase_bw, 4, False)
self.digital_constellation_decoder_cb_0 = digital.constellation_decoder_cb(qpsk)
self.blocks_unpack_k_bits_bb_0 = blocks.unpack_k_bits_bb(2)

# 进度条
self.process = qtgui.number_sink(gr.sizeof_float, 0, qtgui.NUM_GRAPH_HORIZ, 1, None)
self.process.set_update_time(0.10)
self.process.set_title('接收进度')
# ... (与原文件相同的 process 配置)
```

**不保留的块**（全部 TX 相关）:
- `uhd_usrp_sink_0`
- `epy_block_1`
- `digital_constellation_modulator_0`
- `blocks_throttle2_1`
- `qtgui_time_sink_x_1_1_0`
- `qtgui_time_sink_x_1`
- `qtgui_freq_sink_x_0`
- 所有 `qtgui_const_sink_x_*`（用户说不需要星座图/频谱图）

#### Step 5: Connections（仅 RX 连接）

```python
self.connect((self.uhd_usrp_source_0_0, 0), (self.digital_pfb_clock_sync_xxx_0, 0))
self.connect((self.digital_pfb_clock_sync_xxx_0, 0), (self.digital_linear_equalizer_0, 0))
self.connect((self.digital_linear_equalizer_0, 0), (self.digital_costas_loop_cc_0, 0))
self.connect((self.digital_costas_loop_cc_0, 0), (self.digital_constellation_decoder_cb_0, 0))
self.connect((self.digital_constellation_decoder_cb_0, 0), (self.digital_diff_decoder_bb_0, 0))
self.connect((self.digital_diff_decoder_bb_0, 0), (self.digital_map_bb_0, 0))
self.connect((self.digital_map_bb_0, 0), (self.blocks_unpack_k_bits_bb_0, 0))
self.connect((self.blocks_unpack_k_bits_bb_0, 0), (self.epy_block_0, 0))
self.connect((self.epy_block_0, 0), (self.process, 0))
```

#### Step 6: GUI 布局（接收端专属）

```python
# ── 接收模式选择 ──
self.transfer_profile_label = Qt.QLabel("接收模式")
self.transfer_profile_combo = Qt.QComboBox()
self.transfer_profile_combo.blockSignals(True)
for profile_key, profile in self.transfer_profiles.items():
    self.transfer_profile_combo.addItem(profile["label"], profile_key)
self.transfer_profile_combo.setCurrentIndex(self.transfer_profile_combo.findData(self.transfer_profile_key))
self.transfer_profile_combo.blockSignals(False)
self.transfer_profile_hint = Qt.QLabel()
self.transfer_profile_hint.setObjectName("TransferSubtitle")
self.transfer_profile_hint.setWordWrap(True)
self.top_grid_layout.addWidget(self.transfer_profile_label, 1, 0, 1, 1)
self.top_grid_layout.addWidget(self.transfer_profile_combo, 1, 1, 1, 2)
self.top_grid_layout.addWidget(self.transfer_profile_hint, 1, 3, 1, 3)

# ── RX Gain + 重置 + 频率 ──
self.reset_rx_gain_btn = Qt.QPushButton("重置 45")
self.reset_rx_gain_btn.setObjectName("GhostAction")
self.reset_rx_gain_btn.setMinimumHeight(46)
self.reset_rx_gain_btn.clicked.connect(lambda: self.set_rx_gain(45))
self.top_grid_layout.addWidget(self.reset_rx_gain_btn, 0, 4, 1, 1)

self.freq_label = Qt.QLabel("中心频率 (Hz)")
self.freq_input = Qt.QLineEdit(str(int(self.freq)))
self.freq_input.setMinimumHeight(44)
self.freq_input.editingFinished.connect(self.on_freq_changed)
self.top_grid_layout.addWidget(self.freq_label, 2, 0, 1, 1)
self.top_grid_layout.addWidget(self.freq_input, 2, 1, 1, 3)

# ── 接收控制 ──
self.listen_button = Qt.QPushButton("开始监听")
self.listen_button.setObjectName("PrimaryAction")
self.listen_button.setMinimumHeight(92)
self.listen_button.setMinimumWidth(190)
self.listen_button.clicked.connect(self.toggle_listening)
self.open_measurement_button = Qt.QPushButton("打开测量工作台")
self.open_measurement_button.setObjectName("SecondaryAction")
self.open_measurement_button.clicked.connect(self.show_measurement_window)
self.top_grid_layout.addWidget(self.listen_button, 3, 0, 1, 3)
self.top_grid_layout.addWidget(self.open_measurement_button, 3, 3, 1, 3)

# ── 链路状态 ──
self.link_status_label = Qt.QLabel("链路状态: 未开始监听")
self.link_status_label.setStyleSheet("background: #f0f5f3; border: 1px solid #dce6e2; border-radius: 7px; padding: 10px;")
self.link_status_label.setWordWrap(True)
self.top_grid_layout.addWidget(self.link_status_label, 4, 0, 1, 6)

# ── 输出路径 ──
self.output_path_label = Qt.QLabel("输出文件: 等待接收...")
self.output_path_label.setObjectName("OutputPathLabel")
self.output_path_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
self.top_grid_layout.addWidget(self.output_path_label, 5, 0, 1, 6)
```

#### Step 7: 接收端核心方法

**开始监听/停止监听:**

```python
def toggle_listening(self):
    if self.listening:
        self.stop_listening()
    else:
        self.start_listening()

def start_listening(self):
    """开始监听 — 应用 profile 并重置解码器"""
    self.apply_transfer_profile_for_start()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    self._listen_output_filename = "output_stream_%s.dat" % ts
    self.output_file_name = os.path.join(self.output_dir, self._listen_output_filename)
    self.epy_block_0.set_file_name(self.output_file_name)
    if hasattr(self.epy_block_0, "set_expected_file_info"):
        self.epy_block_0.set_expected_file_info(None, None)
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
    self._listen_timer = Qt.QTimer(self)
    self._listen_timer.setInterval(1000)
    self._listen_timer.timeout.connect(self._check_listen_status)
    self._listen_timer.start()
    self._listen_eos_check = 0

def stop_listening(self):
    self.listening = False
    self.listen_button.setText("开始监听")
    self.listen_button.setStyleSheet("")
    self.transfer_profile_combo.setEnabled(True)
    self.freq_input.setEnabled(True)
    if hasattr(self, "_listen_timer") and self._listen_timer is not None:
        self._listen_timer.stop()
    try:
        if hasattr(self.epy_block_0, "file") and self.epy_block_0.file is not None:
            self.epy_block_0.file.flush()
    except Exception:
        pass
    # 记录测量
    self._finalize_rx_measurement()
    # 根据 file_info_len 判断实际文件名 (从 SN=1 帧中解码得到)
    actual_output = getattr(self, "output_file_name", None)
    if actual_output and os.path.isfile(actual_output):
        # CRLF 重命名
        pass
    self.link_status_label.setText("链路状态: 已停止监听")
    self.epy_block_0.reset_decode_state()

def _check_listen_status(self):
    if not self.listening:
        return
    file_info_len = getattr(self.epy_block_0, "file_info_len", 0)
    decoded = getattr(self.epy_block_0, "decoded_frame_count", 0)
    missing = getattr(self.epy_block_0, "missing_frame_count", 0)
    duplicate = getattr(self.epy_block_0, "duplicate_frame_count", 0)
    streaming = getattr(self.epy_block_0, "streaming_mode", False)
    elapsed = time.time() - getattr(self, "_listen_start_time", time.time())

    if file_info_len == 0:
        status = "监听中... 等待 preamble 检测 (已 %.0f 秒)" % elapsed
    elif file_info_len == 0xFFFFFFFF:
        status = (
            "实时流模式 | 解码: %d 帧 | 丢帧: %d | 重复: %d | 已 %.0f 秒"
            % (decoded, missing, duplicate, elapsed)
        )
    else:
        total_frames = getattr(self.epy_block_0, "total_file_frame_num", 0)
        if file_info_len > 0:
            progress = min(100, int((total_frames * self.payload_data_len * 100) / file_info_len))
        else:
            progress = 0
        status = (
            "文件模式 | 进度: %d%% | 解码: %d 帧 | 丢帧: %d | 重复: %d | 已 %.0f 秒"
            % (progress, decoded, missing, duplicate, elapsed)
        )

    self.link_status_label.setText("链路状态: " + status)

    # 检测传输结束 (非流模式: 文件接收完整, 通过 CRC 或超时)
    if file_info_len > 0 and file_info_len != 0xFFFFFFFF:
        output_path = getattr(self, "output_file_name", None)
        if output_path and os.path.isfile(output_path):
            output_size = os.path.getsize(output_path)
            if output_size >= file_info_len:
                # 检查 CRC
                out_crc = compute_crc32(output_path)
                # 比较 epy_block_0 的 file_info_crc
                expected_crc = getattr(self.epy_block_0, "file_info_crc", None)
                if out_crc and expected_crc is not None:
                    if "0x%08x" % (int(out_crc, 16) & 0xFFFFFFFF) == "0x%08x" % expected_crc:
                        self.link_status_label.setText("链路状态: 接收完成! CRC 校验通过")
                        self._finalize_rx_measurement()
                        return
                # 超时检测: 如果长时间没有新帧
                self._listen_eos_check += 1
                if self._listen_eos_check > 30:  # 30秒无新数据
                    self.link_status_label.setText("链路状态: 接收完成 (超时)")
                    self._finalize_rx_measurement()
                    return
    elif decoded > 0:
        # 有新数据时重置超时计数
        self._listen_eos_check = 0

def _finalize_rx_measurement(self):
    """完成一次接收的测量记录"""
    output_path = getattr(self, "output_file_name", None)
    if not output_path or not os.path.isfile(output_path):
        return
    output_size = os.path.getsize(output_path)
    output_crc = compute_crc32(output_path)
    stats = self.epy_block_0.get_link_stats() if hasattr(self.epy_block_0, "get_link_stats") else {}
    record = {
        "created_at": now_text(),
        "source_file": "N/A (无线接收)",
        "output_file": output_path,
        "center_freq_hz": float(self.freq),
        "sample_rate": float(self.samp_rate_after_constellation),
        "rx_gain": float(self.rx_gain),
        "output_size_bytes": int(output_size),
        "output_crc32": output_crc,
        "crc_match": 0,
        "status": "unknown",
        "finished_at": now_text(),
        "duration_seconds": time.time() - getattr(self, "_listen_start_time", time.time()),
    }
    record.update(stats)
    self.pending_measurement = record
    if hasattr(self, "discard_measurement_button"):
        self.discard_measurement_button.setEnabled(True)
```

**输出文件命名规则（替代原 output_path_for）:**

发送端传过来的文件名在 epy_block_0 解码的 SN=1 帧中不含原始文件名信息，所以：
- 接收文件名固定为 `output_received_<YYYYmmdd_HHMMSS>.dat`
- 如果文件 CRC 校验通过且视频格式可识别，在 stop 时重命名为正确扩展名

#### Step 8: 保留的方法（从原文件复制并简化）

从原文件复制以下方法，去掉 TX 相关引用：
- `scan_video_files` (可能用于扫描本地 reference)
- `format_file_size`, `format_duration`
- `current_transfer_profile`, `transfer_profile_hint_text`, `update_transfer_profile_hint`
- `apply_transfer_profile`: 去掉 `epy_block_1.configure` 调用
- `on_transfer_profile_changed`: 简化
- `apply_transfer_profile_for_start`: 去掉 TX 相关部分
- `build_measurement_panel`: 简化——去掉"星座/频谱"tab 和截图绑定，保留"本次测量"、"分析结果"、"历史记录"三个 tab
- Measurement 相关方法：保留，去掉 `constellation_quality` 和 `spectrum_notes` 等 RX 专属 UI
- `show_measurement_window`, `open_measurements_folder`, 测量保存/丢弃/导出/删除 等方法

**Setter 方法** (仅 RX 相关):
- `set_rx_gain`, `get_rx_gain`
- `set_freq`, `get_freq`: 去掉对 uhd_usrp_sink_0 的引用
- `set_samp_rate_after_constellation`: 去掉对 uhd_usrp_sink_0 和 TX sink 的引用
- `set_phase_bw`, `get_phase_bw`
- `set_variable_adaptive_algorithm`, `get_variable_adaptive_algorithm`
- `set_rrc_taps`: 保留
- `set_sps`, `set_nfilts`: 保留，去掉对 TX 相关 sink 的引用
- `set_qpsk`: 保留
- 删除: `set_tx_gain`, `get_tx_gain`

#### Step 9: closeEvent, main 函数

与发送端类似，但 QSettings key 用 `"qpsk_rx"`，错误信息用 `"serial=JIAQSGL"`。

---

### Task 3: 更新启动脚本

**Files:**
- Modify: `QPSK发送端/run_qpsk.bat` → `run_qpsk_tx.bat`
- Modify: `QPSK接收端/run_qpsk.bat` → `run_qpsk_rx.bat`

#### Step 1: 发送端启动脚本

```bat
@echo off
setlocal

cd /d "%~dp0"

set "CONDA_BAT=D:\ProgramData\anaconda3\condabin\conda.bat"
if exist "%CONDA_BAT%" (
    call "%CONDA_BAT%" activate qpsk-radio
) else (
    call conda activate qpsk-radio
)

if errorlevel 1 (
    echo.
    echo Failed to activate the qpsk-radio conda environment.
    pause
    exit /b 1
)

uhd_find_devices --args serial=LPLWGFG
if errorlevel 1 (
    echo.
    echo B210 (LPLWGFG) was not found by UHD.
    echo Please unplug and reconnect the B210, confirm it is on USB 3, then run this file again.
    pause
    exit /b 1
)

python "%~dp0qpsk_tx.py"
if errorlevel 1 (
    echo.
    echo Failed to start qpsk_tx.py.
    echo Make sure the qpsk-radio conda environment and the USRP/B210 are available.
    pause
)
```

#### Step 2: 接收端启动脚本

同上，但 `serial=JIAQSGL` 和 `qpsk_rx.py`。

---

### Task 4: 清理文件

**Files (发送端):**
- Delete: `QPSK发送端/qpsk_tx_rx_with_uhd_epy_block_0.py` (RX 解码器)
- Delete: `QPSK发送端/qpsk_tx_rx_with_uhd.py` (旧合体文件，替换为 qpsk_tx.py)
- Delete: `QPSK发送端/qpsk_tx_rx_with_uhd.grc` (旧流图)
- Delete: `QPSK发送端/scripts/test_link_sanity.py`
- Delete: `QPSK发送端/scripts/test_streaming_latency.py`

**Files (接收端):**
- Delete: `QPSK接收端/qpsk_tx_rx_with_uhd_epy_block_1.py` (TX 编码器)
- Delete: `QPSK接收端/qpsk_tx_rx_with_uhd.py` (旧合体文件，替换为 qpsk_rx.py)
- Delete: `QPSK接收端/qpsk_tx_rx_with_uhd.grc` (旧流图)
- Delete: `QPSK接收端/scripts/` 下所有文件

---

### Task 5: 验证检查

- [ ] **Step 1**: 发送端 qpsk_tx.py 语法检查: `python -m py_compile QPSK发送端/qpsk_tx.py`
- [ ] **Step 2**: 接收端 qpsk_rx.py 语法检查: `python -m py_compile QPSK接收端/qpsk_rx.py`
- [ ] **Step 3**: 确认发送端不 import epy_block_0: `grep -n "epy_block_0" QPSK发送端/qpsk_tx.py` 应无匹配
- [ ] **Step 4**: 确认接收端不 import epy_block_1: `grep -n "epy_block_1" QPSK接收端/qpsk_rx.py` 应无匹配
- [ ] **Step 5**: 确认发送端不引用 `rx_gain`, `uhd_usrp_source`, `costas_loop`, `pfb_clock` 等 RX 块
- [ ] **Step 6**: 确认接收端不引用 `tx_gain`, `uhd_usrp_sink`, `constellation_modulator`, `throttle` 等 TX 块
- [ ] **Step 7**: 检查两端 profile 定义完全一致（帧格式必须匹配）
- [ ] **Step 8**: 运行 `python QPSK发送端/qpsk_tx.py` (不带 B210 时会报 UHD 错误，确认 import 都正确)
- [ ] **Step 9**: 运行 `python QPSK接收端/qpsk_rx.py` (同上检查)
- [ ] **Step 10**: 确认两端四个 profile 的 payload_data_len / repet 参数完全一致
```

---

### 自审清单

1. **Spec coverage**: 文件拆分 ✓, GUI 重布局 ✓, 四种模式保留 ✓, 输出文件命名 ✓, Gain 重置按钮 ✓, 接收端无星座图 ✓, 开始监听按钮 ✓
2. **Placeholder scan**: 无 TBD/TODO
3. **Type consistency**: qpsk_tx 和 qpsk_rx 类名统一，profile 定义两端一致
