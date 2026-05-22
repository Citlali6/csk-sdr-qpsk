---
name: qpsk-project
description: Use when working on the QPSK SDR image/video wireless transmission system (GNU Radio + USRP B210), including editing Python flowgraph code, tuning RF parameters, debugging transmission issues, analyzing measurements, or modifying the frame protocol
---

# QPSK SDR 无线图像传输系统

## Overview

基于 GNU Radio 3.10 + USRP B210 的 QPSK 无线图像/视频传输系统。两台 B210 分别作为发送端和接收端，通过 2.0 GHz 无线信道传输视频文件或实时摄像头画面。项目为大创（大学生创新创业训练计划）项目。

- **硬件**: 两台 Ettus USRP B210，两台 Windows 11 电脑
- **软件栈**: Python 3.10, GNU Radio 3.10.12.0, UHD 4.x, PyQt5, FFmpeg
- **Conda 环境**: `qpsk-radio`（通过 radioconda 管理）

## 项目结构

```
QPSK/
├── QPSKtx/                          # 发送端 (TX)
│   ├── qpsk_tx.py                   # ★ 主程序, ~2300 行, 含 GUI 控制台
│   ├── qpsk_tx.grc                  # GNU Radio Companion 流图定义
│   ├── qpsk_tx_rx_with_uhd_epy_block_1.py  # ★ TX 编码器 Embedded Python Block
│   ├── run_qpsk_tx.bat              # 启动脚本 (自动激活 conda 环境)
│   ├── input/                       # 输入视频文件夹
│   ├── output/                      # 输出参考文件
│   ├── scripts/
│   │   ├── run_transfer.py          # 无头模式批量传输测试
│   │   └── run_webcam.py            # 无头模式摄像头采集测试
│   └── measurements/
│       ├── tools/
│       │   ├── measurement_store.py       # ★ SQLite 数据库存储
│       │   ├── measurement_analysis.py    # ★ 误码分析 + 视频质量分析(PSNR/SSIM/VMAF)
│       │   └── webcam_capture.py          # 摄像头采集/实时流
│       └── tools/ffmpeg/                  # 自带 ffmpeg/ffprobe/ffplay
├── QPSKrx/                          # 接收端 (RX)
│   ├── qpsk_rx.py                   # ★ 主程序, ~1860 行, 含 GUI 控制台
│   ├── qpsk_rx.grc                  # GNU Radio Companion 流图定义
│   ├── qpsk_tx_rx_with_uhd_epy_block_0.py  # ★ RX 解码器 Embedded Python Block
│   ├── run_qpsk_rx.bat              # 启动脚本
│   └── measurements/                # 同 TX 端的测量工具
└── scripts/
    ├── probe_sdr_link_power.py            # SDR 链路功率探测
    ├── test_endpoint_device_config.py     # 端点设备配置测试
    ├── test_filename_metadata.py          # 文件名元数据传输测试
    └── test_split_link_sanity.py          # 分离链路完整性测试
```

★ = 日常开发最常涉及的文件

## 快速启动

### 发送端 (TX)

```bash
# 方式1: 双击批处理文件
QPSKtx/run_qpsk_tx.bat

# 方式2: 手动启动
conda activate qpsk-radio
cd QPSKtx
python qpsk_tx.py
```

B210 FPGA 加载约需 10 秒，GUI 窗口弹出后即可操作。

### 接收端 (RX)

```bash
# 方式1: 双击批处理文件
QPSKrx/run_qpsk_rx.bat

# 方式2: 手动启动
conda activate qpsk-radio
cd QPSKrx
python qpsk_rx.py
```

### 无头模式 (批量测试)

```bash
conda activate qpsk-radio
cd QPSKtx/scripts
python run_transfer.py    # 批量传输 input/ 下所有视频
python run_webcam.py      # 摄像头采集并传输
```

## 核心参数速查

所有关键参数定义在 `qpsk_tx.py` 和 `qpsk_rx.py` 的 Variables 区块中:

| 参数 | 默认值 | 位置 | 说明 |
|------|--------|------|------|
| `freq` | 2.0e9 Hz | TX/RX | 中心频率 2.0 GHz |
| `samp_rate` | 3,776,000 S/s | TX/RX | 由帧结构自动计算 |
| `sps` | 4 | TX/RX | 每符号采样数 |
| `excess_bw` | 0.35 | TX/RX | RRC 滚降因子 |
| `tx_gain` | 45 dB | TX | 发射增益 (0-70), GUI 可调 |
| `rx_gain` | 45 dB | RX | 接收增益 (0-70), GUI 可调 |
| `nfilts` | 32 | TX/RX | PFB 滤波器组数量 |
| `phase_bw` | 0.0628(TX) / 0.125(RX) | Costas Loop | 环路带宽, RX 更宽以容忍晶振差异 |

修改 `sps`, `excess_bw`, `nfilts` 需要同步修改 `.grc` 和 `.py` 文件，并在 GNU Radio Companion 中重新生成。

## 四种传输模式

定义在 `qpsk_tx.py` 的 `transfer_profiles` 字典中:

| 模式 | payload_size | repet | 帧率因子 | 用途 |
|------|-------------|-------|----------|------|
| **compat** | 36 B | 3 | 250 | 原始兼容模式, 帧小抗干扰 |
| **fast2x** | 72 B | 3 | 1000 | 高速模式, 吞吐量约 2× |
| **webcam** | 72 B | 3 | 1000 | 先录制后传输 |
| **streaming** | 72 B | 3 | 1000 | 实时采集实时传输, 不走 RLE |

**有效吞吐**: fast2x 模式约 70 KiB/s (~1.9 Mbps 空中速率)。

streaming 模式数据不经过行程编码 (RLE)，直接以原始字节传输。

## 帧协议

```
空中帧 = Preamble(8B) + Header(4B×repet) + Payload(payload_data_len×repet)
```

- **Preamble**: 固定 8 字节 `0xAC,0xDD,0xA4,0xE2,0xF2,0x8C,0x20,0xFC`，用于帧同步
- **Header**: 4 字节大端无符号整数 SN
  - SN=1: 文件信息帧 (file_size + CRC32 + 可选文件名元数据，魔术字 `QFN1`)
  - SN=0: 流结束帧 (EOS), payload 全 `0xFF`
  - SN≥2: 数据帧, payload 为行程编码的文件数据
- **repet**: 重复编码倍数 (默认 3)，头和数据都重复传输

## 信号处理链路

### 发射端
```
文件 → [文件编码器] → [QPSK 调制 + 差分解码 + RRC 脉冲成形] → [Throttle] → [UHD Sink → B210]
```

### 接收端
```
B210 → [UHD Source] → [PFB 符号同步] → [CMA 线性均衡(15阶)] → [Costas Loop 载波恢复]
     → [星座解码] → [差分解码] → [符号映射] → [Unpack 2bits/byte] → [文件解码器] → 输出视频
```

关键模块说明:
- **PFB 时钟同步**: 32 相滤波器组 + Gardner 定时误差检测, 补偿收发晶振偏差
- **CMA 均衡器**: 15 阶 FIR, 步长 0.001, 补偿多径信道失真
- **Costas Loop**: 4 阶 (QPSK 专用), 盲载波恢复, 无需导频

## 测量与分析系统

### 数据库
SQLite 数据库位于 `measurements/data/measurements.sqlite3`。

### 测量指标
- **传输指标**: 耗时、吞吐率、CRC32 校验
- **链路指标**: 解码帧数、丢帧数、重复帧数、PER 近似值
- **文件差异**: 差异字节总数、字节错误率、前/中/尾三段差异分布
- **视频质量**: PSNR (dB)、SSIM (0-1)、VMAF (0-100)

### GUI 测量工作台
TX/RX 主程序的 "本次测量/分析结果/历史记录" 三 Tab 界面，支持指标重算和 CSV 导出。

## 常见问题排查

### B210 未检测到
```bash
# 检查 UHD 是否识别设备
uhd_find_devices
# 或
python -c "from gnuradio import uhd; print(uhd.find_devices())"
```
确保 USB 3.0 线缆连接牢固，B210 电源指示灯亮。

### 接收端无数据/大量丢帧
1. 确认 TX/RX 频率一致 (默认 2.0 GHz)
2. 逐步增大 `rx_gain` (GUI 滑块)
3. 检查天线是否正确安装 (RX 使用 RX2 端口)
4. 检查两台 B210 的 serial 号与代码中 `uhd_device_addr` 一致
5. 尝试 compat 模式 (抗干扰更强)

### 溢出 (Overflows) — "O" 字符
UHD 缓冲区溢出，数据来不及处理:
- 降低 `samp_rate` 或使用更高性能的电脑
- 确保没有大量后台程序占用 CPU

### CRC 不匹配但文件可播放
视频文件对少量误码有一定容忍度，低误码场景下 CRC 不匹配仍可能可播放。检查 measurement_analysis 中的字节错误率。

### 修改流图后如何同步
1. 在 GNU Radio Companion 中打开 `.grc` 文件修改
2. 生成 Python 代码 (F5 或 Execute)
3. 生成的 `.py` 文件会覆盖旧版
4. 手动修改的参数 (如 transfer_profiles) 需在生成后重新合并

## 代码导航

### 要修改帧格式
- **TX 编码器**: `QPSKtx/qpsk_tx_rx_with_uhd_epy_block_1.py`
  - `PREAMBLE` 常量 (第 ~47 行)
  - `_make_header_frame()`: 文件信息帧构造
  - `_make_data_frame()`: 数据帧构造
  - `work()`: 主调度函数
- **RX 解码器**: `QPSKrx/qpsk_tx_rx_with_uhd_epy_block_0.py`
  - `find_preamble()`: preamble 检测 (软判决，容忍度 `risks=0.22`)
  - `repet_dcode()`: 多数判决重复解码
  - `work()`: 主调度函数

### 要修改传输模式/速率
- `QPSKtx/qpsk_tx.py` 中的 `transfer_profiles` 字典 (第 ~202 行)
- 同步修改 RX 端的对应逻辑

### 要修改 GUI
- 发送端 GUI: `QPSKtx/qpsk_tx.py` 中的 `__init__` 和 `_setup_gui` 区域
- 接收端 GUI: `QPSKrx/qpsk_rx.py` 中的对应区域

### 要添加测量指标
- `measurements/tools/measurement_analysis.py`: 分析计算逻辑
- `measurements/tools/measurement_store.py`: 数据库存储逻辑

## 测试脚本

```bash
cd scripts

# 链路功率探测 (检查 B210 发射/接收链路工作状态)
python probe_sdr_link_power.py

# 分离链路完整性测试 (验证 TX→RX 端到端基本连通性)
python test_split_link_sanity.py

# 文件名元数据传输测试
python test_filename_metadata.py

# 端点设备配置测试
python test_endpoint_device_config.py
```
