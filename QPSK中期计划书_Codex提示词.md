# Codex Prompt: 撰写 QPSK SDR 图像传输系统中期计划书

## 任务目标

基于以下项目资料，撰写一份**大学生创新创业训练计划中期报告/计划书**，需包含：
1. 项目背景与目标
2. 核心技术原理说明
3. 系统架构设计
4. 关键代码/流图分析
5. 已完成工作与阶段性成果
6. 后续计划

要求：语言正式、学术化但不过度晦涩，适合本科大创中期评审，篇幅约 3000-5000 字。代码分析部分需引用实际代码并解释原理。

---

## 项目概要

**项目名称**: 基于 GNU Radio + USRP B210 的 QPSK 无线图像传输系统

**硬件平台**: 两台 USRP B210 (Ettus Research，SDR 硬件板)，两台 Windows 11 电脑

**软件环境**:
- Python 3.10，GNU Radio 3.10.12.0，UHD 4.x
- PyQt5（GUI控制台），NumPy
- 关键的 GNU Radio 模块：`digital`（数字调制解调）、`uhd`（B210 驱动）、`filter`（滤波器）、`qtgui`（GUI组件）
- FFmpeg（摄像头采集与视频质量分析）
- 使用 radioconda conda 环境管理依赖

**系统功能**: 通过 QPSK 调制，将视频文件或实时摄像头画面通过 B210 无线传输，接收端解码并重建视频。支持四种工作模式。

---

## 系统架构

### 目录结构

```
QPSK/
├── QPSK发送端/                # TX 发射端程序
│   ├── qpsk_tx.py             # 主流图程序（发射控制台 GUI，约 2300 行）
│   ├── qpsk_tx.grc            # GNU Radio Companion 流图定义文件
│   ├── qpsk_tx_rx_with_uhd_epy_block_1.py  # TX 编码器（Embedded Python Block）
│   ├── run_qpsk_tx.bat        # 启动脚本（自动激活 conda 环境）
│   ├── input/                 # 输入视频文件夹
│   ├── output/                # 输出参考文件（可选）
│   ├── scripts/
│   │   ├── run_transfer.py    # 无头模式批量传输测试
│   │   └── run_webcam.py      # 无头模式摄像头采集测试
│   └── measurements/
│       ├── tools/
│       │   ├── measurement_store.py    # 测量数据存储（SQLite 数据库）
│       │   ├── measurement_analysis.py # 误码分析与视频质量分析
│       │   └── webcam_capture.py       # 摄像头采集/实时流
│       └── tools/ffmpeg/              # 自带 ffmpeg/ffprobe/ffplay
├── QPSK接收端/                # RX 接收端程序
│   ├── qpsk_rx.py             # 主流图程序（接收控制台 GUI，约 1860 行）
│   ├── qpsk_rx.grc            # GNU Radio Companion 流图定义文件
│   ├── qpsk_tx_rx_with_uhd_epy_block_0.py  # RX 解码器（Embedded Python Block）
│   └── measurements/          # 同发送端的测量工具
└── scripts/
    ├── probe_sdr_link_power.py           # SDR 链路功率探测
    ├── test_endpoint_device_config.py    # 端点设备配置测试
    ├── test_filename_metadata.py         # 文件名元数据传输测试
    └── test_split_link_sanity.py         # 分离链路完整性测试
```

### 数据流架构 (总体链路)

```
┌───────────────────────────────────────────────────────────────────────┐
│                           发送端 (TX)                                  │
│                                                                        │
│   视频文件 ──→ [文件编码器] ──→ [QPSK调制器] ──→ [RRC脉冲成形]  │
│                                       │                                │
│                             [Throttle 限速]                            │
│                                       │                                │
│                             [UHD Sink → B210 发射]                     │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                        2.0GHz 无线信道
                                    │
┌───────────────────────────────────┴────────────────────────────────────┐
│                           接收端 (RX)                                  │
│                                                                        │
│   B210 ──→ [UHD Source] ──→ [PFB 符号同步] ──→ [CMA 线性均衡]     │
│                                     │                                  │
│                  [Costas Loop 载波恢复] ──→ [QPSK 星座解码]          │
│                                     │                                  │
│                  [差分解码] ──→ [符号映射] ──→ [Unpack 2bits/byte]   │
│                                     │                                  │
│                  [文件解码器] ──→ [输出视频文件]                      │
│                                     │                                  │
│                  [GUI 进度/链路状态显示]                               │
└───────────────────────────────────────────────────────────────────────┘
```

---

## 核心原理详解

### 1. 关键系统参数

以下参数定义在 `qpsk_tx.py` 和 `qpsk_rx.py` 的 Variables 区块中：

| 参数 | 默认值 | 含义 |
|-----|-------|------|
| `samp_rate` / `samp_rate_after_constellation` | 3,776,000 S/s | 符号速率 × sps，由帧结构自动计算得出 |
| `freq` | 2.0e9 Hz | 中心频率 2.0 GHz（S 波段） |
| `tx_gain` | 45 dB | TX 发射增益，范围 0-70 |
| `rx_gain` | 45 dB | RX 接收增益，范围 0-70 |
| `sps` | 4 | 每符号采样数（Samples Per Symbol） |
| `excess_bw` | 0.35 | 根升余弦滤波器滚降因子（α） |
| `nfilts` | 32 | PFB 时钟同步滤波器组数量 |
| `phase_bw` | 0.0628 (TX) / 0.125 (RX) | Costas 环路带宽（RX 端更宽以容忍时钟差异） |

### 2. QPSK 星座定义

在 `qpsk_tx.grc` 第 152-189 行定义：

```xml
<key>variable_constellation_rect</key>
<param>
  <key>constellation_points</key>
  <value>[0.707+0.707j, -0.707+0.707j, -0.707-0.707j, 0.707-0.707j]</value>
</param>
```

对应 Python 代码 (`qpsk_tx.py` 第 255 行)：
```python
self.qpsk = digital.constellation_rect(
    [0.707+0.707j, -0.707+0.707j, -0.707-0.707j, 0.707-0.707j],
    [0, 1, 2, 3], 4, 2, 2, 1, 1
).base()
```

这是标准 Gray 编码 QPSK，四个星座点幅度归一化为 1（√(0.707² + 0.707²) = 1），每符号携带 2 比特，频谱效率高且抗干扰能力强。

### 3. 发射端信号处理链

#### 3a. 文件编码器 (epy_block_1 / epb_blk) — `qpsk_tx_rx_with_uhd_epy_block_1.py`

这是 TX 端最核心的嵌入式 Python block，继承自 `gr.sync_block`。主要功能：

**帧格式定义** (第 47-56 行):
```
一帧 = Preamble (8字节) + Header (4字节×repet) + Payload (payload_data_len×repet)
```
- **Preamble**: 8 字节固定同步序列 `[0xac, 0xdd, 0xa4, 0xe2, 0xf2, 0x8c, 0x20, 0xfc]`，用于接收端帧同步
- **Header**: 4 字节无符号整数（大端序），含义：
  - SN=1: 文件信息帧，payload 前 8 字节包含 `[file_size(4B), file_crc32(4B)]`，后续可选文件名元数据（以 `QFN1` 魔术字标识）
  - SN=0: 流结束帧 (EOS)，payload 全 `0xFF`
  - SN≥2: 数据帧，payload 为编码后的文件数据
- **repet**: 重复编码倍数（抗干扰冗余，默认 3），头和数据都重复传输

**零值行程编码** (第 359-381 行 `_fill_encoded_buffer`):
为解决二进制文件中连续零值导致的问题，采用行程编码：遇到零值时计零，遇到非零时输出 `[0, zero_count, data_byte]` 三元组。这是接收端写回零值的依据。

**关键方法**:
- `load_file(path)`: 计算文件大小和 CRC32
- `_make_header_frame()`: 构造文件信息帧（含文件名元数据）
- `_make_data_frame(frame_num, payload)`: 构造数据帧
- `work()`: GNU Radio 调度的核心函数，产生输出采样：
  - 训练阶段：循环发送 test_data（preamble + 零帧）
  - 发送阶段：先用 header_frames_remaining 个零帧做保护，然后逐个数据帧，最后发送尾部重放（tail replay，增加冗余）
  - 训练帧数量：高速模式 20000 帧，原始兼容模式 8000 帧

#### 3b. QPSK 调制器

代码 (`qpsk_tx.py` 第 422-430 行):
```python
self.digital_constellation_modulator_0 = digital.generic_mod(
    constellation=qpsk,
    differential=True,       # 差分解码，消除相位模糊
    samples_per_symbol=sps,  # 每符号 4 个采样点
    pre_diff_code=True,
    excess_bw=excess_bw,     # 滚降因子 0.35
)
```

此块接受字节输入，映射到 QPSK 星座点，进行差分编码（消除 90° 相位模糊），并以 RRC 脉冲成形滤波后输出复数基带信号。RRC（根升余弦）滤波器由 `firdes.root_raised_cosine()` 生成 (`qpsk_tx.py` 第 263 行)：
```python
self.rrc_taps = firdes.root_raised_cosine(
    nfilts, nfilts, 1.0/float(sps), 0.35, 11*sps*nfilts
)
```

滚降因子 α=0.35 在频谱效率和 ISI（符号间干扰）抑制之间取得平衡，11*sps*nfilts 为滤波器阶数（4 × 11 × 32 = 1408 阶）。

#### 3c. Throttle 与 UHD Sink

```python
# Throttle: 限制数据流速率，防止 USRP 缓冲区溢出
self.blocks_throttle2_1 = blocks.throttle(
    gr.sizeof_gr_complex*1, samp_rate_after_constellation, True, 0
)

# UHD Sink: B210 发射
self.uhd_usrp_sink_0 = uhd.usrp_sink(
    uhd_device_addr,  # serial=LPLWGFG
    uhd.stream_args(cpu_format="fc32", ...),
    "",
)
self.uhd_usrp_sink_0.set_samp_rate(samp_rate_after_constellation)
self.uhd_usrp_sink_0.set_center_freq(int(freq), 0)
self.uhd_usrp_sink_0.set_gain(tx_gain, 0)
```

### 4. 接收端信号处理链

#### 4a. UHD Source → PFB 时钟同步

```python
self.uhd_usrp_source_0_0 = uhd.usrp_source(
    "serial=JIAQSGL", ...  # 另一块 B210
)
self.uhd_usrp_source_0_0.set_antenna("RX2", 0)  # 使用 RX2 端口

self.digital_pfb_clock_sync_xxx_0 = digital.pfb_clock_sync_ccf(
    sps, 2*3.14/100.0, rrc_taps, nfilts, 0, 0.5, 2
)
```

**PFB（Polyphase Filterbank）时钟同步** 是接收端最关键的子模块之一：
- 每符号 sps=4 个采样，但发射机和接收机的晶振必然存在频率偏差
- PFB 通过多相滤波器组（32 相）内插出最佳采样时刻，配合 Gardner 定时误差检测算法（环路带宽 0.0628），持续修正采样时钟偏移
- 输出的信号被降采样到每符号 2 个采样点，为后续均衡和判决做准备

#### 4b. CMA 线性均衡器

```python
self.variable_adaptive_algorithm = digital.adaptive_algorithm_cma(
    qpsk, 0.001, 4
).base()
self.digital_linear_equalizer_0 = digital.linear_equalizer(
    15,           # 15 阶 FIR 均衡器
    2,            # 每符号 2 采样
    variable_adaptive_algorithm,
    True,         # 自适应使能
    [], 'corr_est'
)
```

**CMA（Constant Modulus Algorithm，恒模算法）** 自适应均衡器：
- 无线信道存在多径效应，造成频率选择性衰落和 ISI
- CMA 利用 QPSK 的恒包络特性，通过 15 阶 FIR 滤波器补偿信道失真
- 步长 0.001 在收敛速度和稳态误差间取平衡
- 初始化采用 `corr_est`（相关估计）方法，收敛更快

#### 4c. Costas Loop 载波恢复

```python
self.digital_costas_loop_cc_0 = digital.costas_loop_cc(
    phase_bw,    # 环路带宽 0.125
    4,           # 4 阶（QPSK 专用）
    False        # 不使用二阶环路滤波器
)
```

**Costas 环** 实现载波频率和相位的盲恢复（无需导频）：
- 发射机和接收机本振存在频率偏移（可能数百 Hz 到数 kHz）
- 4 阶 Costas 环适用于 QPSK，通过相位旋转补偿频偏和相偏
- RX 端环路带宽设为 0.125（宽于 TX 端默认的 0.0628），以容忍两台独立 B210 的晶振差异

#### 4d. QPSK 解调链路

```
Constellation Decoder → Differential Decoder → Symbol Map → Unpack 2 bits/byte
```

```python
self.digital_constellation_decoder_cb_0 = digital.constellation_decoder_cb(qpsk)
self.digital_diff_decoder_bb_0 = digital.diff_decoder_bb(4, digital.DIFF_DIFFERENTIAL)
self.digital_map_bb_0 = digital.map_bb([0,1,2,3])
self.blocks_unpack_k_bits_bb_0 = blocks.unpack_k_bits_bb(2)
```

- **星座解码器**: 将复数 I/Q 信号判决为最近的星座点索引 (0-3)
- **差分解码器**: 模 4 差分译码，恢复原始符号（与发射端差分编码对应）
- **符号映射**: [0,1,2,3] → 恢复 2 比特/符号
- **Unpack**: 一个字节（8 位）拆分为 8 个单比特流（每比特占 1 byte），因为后续文件解码器按 bit 流处理

#### 4e. 文件解码器 (epy_block_0 / blk_cal_error) — `qpsk_tx_rx_with_uhd_epy_block_0.py`

这是 RX 端最复杂的嵌入式 Python block，承担所有上层协议处理：

**preamble 检测** (第 243-263 行 `find_preamble`):
```python
def find_preamble(self, datas):
    for i in range(total_num - self.preamble_bits_num + 1):
        error_num = 0
        for j in range(self.preamble_bits_num):
            if (datas[i+j]-0.5)*(self.preamble_bits[j]-0.5) < 0:
                error_num = error_num + 1
                if error_num >= self.preamble_bits_num*self.risks:
                    break
        if error_num < self.preamble_bits_num*self.risks:
            return i
    return -1
```
采用软判决相关检测，容忍度 `risks=0.22`，即允许 preamble 64 位中最多 14 位出错（适用于有干扰信道）。

**多数判决重复解码** (第 266-282 行 `repet_dcode`):
```python
def repet_dcode(self, datas, repet_num):
    # ... 
    for idx in range(o_datas_len):
        zero_num = 0
        for x in range(repet_num):
            if int_datas[o_datas_len*x+idx] == 0:
                zero_num += 1
        if repet_num >= 2*zero_num:  # 多数判决
            o_datas[idx] = 1
```
对 repet=3 的场景，若同一位置 3 份副本中至少 2 份为 0，则判决为 1（否则为 0）。

**文件重建与 CRC 校验**:
- SN=1 帧: 提取文件大小和 CRC32，创建输出文件
- SN≥2 帧: 零值行程解码 → 写入文件
- SN=0 帧（Streaming EOS）: 关闭流式文件
- 丢帧处理: 检测到帧序号跳跃时，自动填充零字节补偿
- 重复帧纠正: 利用历史帧缓存 (`recent_frame_records`) 和多数投票纠正重复帧中的数据错误

---

## 四种传输模式

定义在 `qpsk_tx.py` 第 202-241 行的 `transfer_profiles` 字典中：

| 模式 | payload_data_len | repet | frame_rate_factor | n_zero_frame | n_training_frames | n_tail_replays |
|------|-----------------|-------|-------------------|--------------|-------------------|----------------|
| compat (原始兼容) | 36 B | 3 | 250 | 1200 | 8000 | 1 |
| fast2x (高速模式) | 72 B | 3 | 1000 | 2400 | 20000 | 3 |
| webcam (摄像头采集) | 72 B | 3 | 1000 | 2400 | 20000 | 3 |
| streaming (实时摄像头) | 72 B | 3 | 1000 | 2400 | 20000 | 3 |

**速率计算**: bit_rate = frame_rate_factor × one_frame_data × 8，其中 one_frame_data = len(preamble) + 4×repet + payload_data_len×repet = 8 + 12 + 72×3 = 236 字节（fast2x）。因此 bit_rate = 1000 × 236 × 8 = 1,888,000 bps ≈ 1.9 Mbps。有效数据吞吐 = 1000 × 72 = 72,000 B/s ≈ 70 KiB/s。

**关键差异**:
- compat 模式帧小（每帧 payload 36B），适合有干扰环境
- fast2x 模式帧大（72B），吞吐量约 2×，尾部重发 3 次提高可靠性
- webcam 模式先录制后传输；streaming 模式实时采集实时传输
- streaming 模式的数据不经过行程编码（RLE），直接以原始 8 位字节传输

---

## 协议帧结构总结

```
┌──────────────────────────────────────────────────────────────┐
│                   空中帧格式 (Air Frame)                      │
├──────────┬──────────────────┬───────────────────────────────┤
│ Preamble │    Header         │        Payload                │
│  8 bytes │  4 bytes × repet  │  payload_data_len × repet     │
│  0xACDD  │  SN (Big-Endian)  │  SN=1: file_size+crc32+name  │
│  A4E2F2  │                   │  SN≥2: 行程编码的文件数据     │
│  8C20FC  │                   │  SN=0: EOS (全0xFF)          │
└──────────┴──────────────────┴───────────────────────────────┘
```

---

## 测量分析系统

系统配备完整的端到端测量体系：

### 测量指标
1. **传输指标**: 耗时、吞吐率、源/输出 CRC32 校验、CRC 匹配状态
2. **链路指标**: 解码帧数、丢失帧数、重复帧数、最大连续丢帧、PER 近似值
3. **文件差异分析** (`measurement_analysis.py`):
   - 差异字节总数、字节错误率 (Byte Error Rate)
   - 首个差异偏移、最后差异偏移、影响跨度
   - 前/中/尾三段差异分布（定位错误集中位置）
4. **视频质量分析**:
   - PSNR（峰值信噪比，dB）
   - SSIM（结构相似性指数，0-1）
   - VMAF（Netflix 主观质量模型，0-100）
   - 可播放时长验证

### 数据存储
- SQLite 数据库 (`measurements/data/measurements.sqlite3`)
- CSV 导出功能
- GUI 历史记录管理（CRUD + 报告生成）

### GUI 控制台
- 发送端: TX Gain 滑块、中心频率输入、传输模式选择、文件选择/摄像头设置、发射/停止按钮、输出路径显示
- 接收端: RX Gain 滑块、中心频率输入、接收模式选择、开始/停止监听、链路状态实时显示、进度条
- 测量工作台: 本次测量/分析结果/历史记录 三 Tab 界面，支持指标重算和导出

---

## 请生成的报告应包含以下章节

1. **项目背景与意义**: 无线图像传输的应用场景（应急通信、远程监控等），SDR 技术的优势
2. **系统总体方案**: 双 B210 独立收发架构，硬件平台，软件栈
3. **QPSK 调制解调原理**:
   - QPSK 星座图与星座映射
   - 差分解码消除相位模糊
   - RRC 脉冲成形（根升余弦滤波器原理，滚降因子 α）
4. **接收端同步算法**:
   - PFB 时钟同步（Gardner 算法原理）
   - CMA 盲均衡（恒模算法原理）
   - Costas 环载波恢复（锁相环原理）
5. **自定义数据链路层协议**:
   - 帧结构设计（preamble、header、payload）
   - 重复编码纠错
   - 零值行程编码
   - 文件信息帧和文件名元数据
   - 丢帧补偿和重复帧纠正策略
6. **系统工作模式**: 四种模式的设计考量与性能对比
7. **测试验证体系**: CRC 校验、误码率分析、视频质量评估
8. **已完成工作**: 当前项目状态
9. **后续计划**: 后续优化方向

---

## 注意事项

- 报告中引用代码时使用 Python 语法高亮，并简要解释其作用
- 原理部分要结合代码实例（如 preamble 检测的软判决算法、repet 多数判决）
- 图表说明可使用 ASCII art 或文字描述（最终排版由 Word 完成）
- 论文风格：结合通信理论（来自教材如 Proakis《数字通信》）和工程实践（来自 GNU Radio/UHD）
- 不要写得像操作手册——要像学术报告
- 文件中包含的所有相关源码路径和行号引用仅供参考，报告中不需逐行标注
