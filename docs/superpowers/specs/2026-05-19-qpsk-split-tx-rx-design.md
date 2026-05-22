# QPSK SDR 独立收发系统 — 设计文档

日期: 2026-05-19 | 状态: 已确认

## 目标

将当前单板自发自收回路模式，改造为两台电脑 + 两块 B210 的独立无线收发系统。

- 本台电脑: B210 serial=JIAQSGL, 运行纯接收端
- 另一台电脑: B210 serial=LPLWGFG, 运行纯发送端
- 发送端文件夹整体复制到另一台电脑即可运行

## 文件变更清单

### 发送端 (QPSK发送端/)

| 操作 | 文件 | 说明 |
|------|------|------|
| 重写 | `qpsk_tx_rx_with_uhd.py` → `qpsk_tx.py` | 纯 TX 流图，移除所有 RX 链 |
| 保留 | `qpsk_tx_rx_with_uhd_epy_block_1.py` | 编码器，不改 |
| 删除 | `qpsk_tx_rx_with_uhd_epy_block_0.py` | RX 解码器，TX 不需要 |
| 重写 | `qpsk_tx_rx_with_uhd.grc` → `qpsk_tx.grc` | 纯 TX 流图 |
| 保留 | `measurements/` | 测量工具 |
| 保留 | `measurements/tools/ffmpeg/` | ffmpeg |
| 保留 | `input/` | 输入视频 |
| 保留 | `output/` | (可能不需要，但保留) |
| 适配 | `scripts/run_transfer.py` | 改 import 新文件名 |
| 适配 | `scripts/run_webcam.py` | 改 import 新文件名 |
| 删除 | `scripts/test_link_sanity.py` | 收发一体测试，不适用 |
| 删除 | `scripts/test_streaming_latency.py` | 收发一体测试，不适用 |
| 适配 | `run_qpsk.bat` → `run_qpsk_tx.bat` | 改为启动 qpsk_tx.py, 检测 LPLWGFG |

### 接收端 (QPSK接收端/)

| 操作 | 文件 | 说明 |
|------|------|------|
| 重写 | `qpsk_tx_rx_with_uhd.py` → `qpsk_rx.py` | 纯 RX 流图，移除所有 TX 链 |
| 保留 | `qpsk_tx_rx_with_uhd_epy_block_0.py` | 解码器(blk_cal_error)，不改 |
| 删除 | `qpsk_tx_rx_with_uhd_epy_block_1.py` | TX 编码器，RX 不需要 |
| 重写 | `qpsk_tx_rx_with_uhd.grc` → `qpsk_rx.grc` | 纯 RX 流图 |
| 保留 | `measurements/` | 测量工具 |
| 保留 | `measurements/tools/ffmpeg/` | ffmpeg |
| 保留 | `input/` | (可能不需要，但保留) |
| 保留 | `output/` | 接收文件输出目录 |
| 删除 | `scripts/` 下所有 | 收发一体脚本不适用 |
| 适配 | `run_qpsk.bat` → `run_qpsk_rx.bat` | 改为启动 qpsk_rx.py, 检测 JIAQSGL |

## 发送端 GUI 布局

从上到下:

- 标题: "SDR 视频发射控制台" + 副标题
- 传输模式选择: 下拉菜单 (compat / fast2x / 摄像头采集 / 实时摄像头)
- 视频文件区域 (compat/fast2x 模式显示):
  - 文件下拉列表 + 刷新按钮
  - 所选文件大小显示
- 发射参数:
  - TX Gain 滑块 (0-70, 默认 45) + "重置"按钮
  - 中心频率输入框 (默认 2.0e9 Hz)
- 摄像头设置区域 (摄像头/实时流模式显示):
  - 摄像头下拉列表 + 刷新按钮
- 发射控制:
  - [开始发射] [停止]
- 进度:
  - 进度条 + 已发送字节 / 总字节
  - 预计剩余时间
- 底部状态栏: B210 设备序列号 / 连接状态 / CRC32

## 接收端 GUI 布局

从上到下:

- 标题: "SDR 视频接收控制台" + 副标题
- 接收模式选择: 下拉菜单 (compat / fast2x / 摄像头采集 / 实时摄像头)
- 接收参数:
  - RX Gain 滑块 (0-70, 默认 45) + "重置"按钮
  - 中心频率输入框 (默认 2.0e9 Hz)
- 接收控制:
  - [开始监听] [停止监听]
- 链路状态:
  - 解码帧数 / 丢帧数 / 重复帧数
  - 帧丢失率
  - 最大连续丢帧数
- 接收进度:
  - 进度条 + 已接收字节 / 总字节
  - 输出文件路径
- 底部状态栏: B210 设备序列号 / 文件接收状态 / CRC32 校验结果

注: 不保留星座图、频谱图等实时可视化 (用户确认不需要)。

## 信号处理链

### TX 链 (发送端唯一)
```
epy_block_1 (文件→帧编码)
  → Stream to Tagged Stream
  → Burst Shaper (按需发射)
  → Constellation Modulator (QPSK)
  → RRC Filter (脉冲成形)
  → Multiply Const (增益)
  → UHD Sink (B210 TX)
```

### RX 链 (接收端唯一)
```
UHD Source (B210 RX)
  → AGC
  → RRC Filter (匹配滤波)
  → Costas Loop (载波恢复)
  → Constellation Decoder
  → epy_block_0 (帧→文件解码, 输出进度)
```

## 参数配置 (两端独立设置，需保持一致)

| 参数 | 默认值 | 说明 |
|------|--------|------|
| 中心频率 | 2.0e9 Hz | 两端必须一致 |
| TX Gain | 45 dB | 发射端 |
| RX Gain | 45 dB | 接收端 |
| 传输模式 | fast2x | 两端必须选同一模式 |

四种模式帧格式不同 (payload_data_len, repet 等)，模式不匹配会导致解码失败。
当接收端长时间检测不到有效 preamble 时，在状态栏提示。

## 输出文件命名规则

接收端保存文件规则: `output_<原文件名>_<YYYYmmdd_HHMMSS>.ext`

例: 发送端发送 `video.mp4`, 接收端保存为 `output_video_20260519_143052.mp4`

如果发送端在"摄像头采集"模式下文件名为 `webcam_capture_20260519_143052.mp4`,
则接收端保存为 `output_webcam_capture_20260519_143052_20260519_143052.mp4`

## 接收端工作流程

1. 用户选择模式 (与发送端一致)
2. 用户点 [开始监听]
3. B210 初始化, 流图启动
4. epy_block_0 持续扫描 preamble
5. 检测到 preamble → 解码文件信息帧(SN=1) → 创建输出文件
6. 持续解码数据帧 → 写入文件 → 更新进度
7. 传输结束检测 (长时间无新帧或 CRC 匹配) → 自动完成
8. 用户点 [停止监听] → 关闭流图

## 另一台电脑环境清单

| 项目 | 说明 |
|------|------|
| OS | Windows 11 (同本机) |
| Python | 3.10.x |
| Anaconda/Miniconda | conda 环境管理 |
| conda env | `conda create -n qpsk-radio python=3.10` |
| GNU Radio 3.10 | `conda install -c conda-forge gnuradio` (含 gr-uhd, PyQt5, NumPy) |
| UHD 4.x | `conda install -c conda-forge uhd` |
| UHD 固件 | `uhd_images_downloader` |
| B210 驱动 | Zadig 安装 WinUSB 驱动 |
| 验证命令 | `uhd_find_devices` 应能看到 serial=LPLWGFG |
| USB | B210 接 USB 3.0 端口 (蓝色) |

## 不保留的功能

- 接收端实时星座图/频谱图 (用户说没用)
- 收发一体的测试脚本 (test_link_sanity, test_streaming_latency)
- 原合体主程序 `qpsk_tx_rx_with_uhd.py` (两端各自替换)
