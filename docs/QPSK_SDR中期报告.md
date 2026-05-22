# 基于 GNU Radio + USRP B210 的 QPSK 无线图像传输系统

## 大学生创新创业训练计划 — 中期报告

---

## 摘要

本项目设计并实现了一套完整的 QPSK 无线图像/视频传输系统，基于软件定义无线电（SDR）平台 USRP B210 和开源信号处理框架 GNU Radio，构建了从视频编码、QPSK 调制、射频发射、无线信道接收、符号同步、自适应均衡、载波恢复到视频重建的全链路通信系统。系统支持四种传输模式（原始兼容、高速、摄像头采集、实时流式），最高有效吞吐量约 70 KiB/s（空中速率约 1.9 Mbps），并配备完整的端到端测量验证体系，涵盖 CRC 校验、逐字节误码分析、PSNR/SSIM/VMAF 视频质量评估及 SQLite 持久化存储。本报告从物理层调制、接收端同步算法、自定义数据链路层协议、系统工作模式及测试验证体系五个维度，系统阐述平台的完整性与技术实现。

**关键词**：QPSK；软件定义无线电；GNU Radio；USRP B210；符号同步；自适应均衡；帧协议；视频质量评估

---

## 第一章  项目背景与意义

### 1.1 无线图像传输的应用需求

无线图像传输在应急通信、远程监控、无人机图传、野外科学考察等场景中具有不可替代的作用。传统专用图传设备（如 DJI OcuSync、COFDM 图传模块）通常采用封闭的硬件和私有协议，研究者无法深入理解或定制底层通信机制。在高校教学与科研场景中，亟需一套**开放、可观测、可定制的无线传输实验平台**，使学习者能够直观理解从信源编码到射频发射的完整通信链路。

### 1.2 软件定义无线电（SDR）的技术优势

软件定义无线电的核心理念是将传统由专用硬件实现的通信功能（调制、滤波、同步、均衡等）迁移到可编程的通用处理器或 FPGA 上，通过软件定义波形和协议。这一范式带来了三重优势：

1. **可观测性**：信号处理链上任意节点的 I/Q 数据、星座图、频谱均可实时可视化，通信过程不再是一个"黑盒"
2. **可重构性**：调制方式（QPSK → 16QAM）、符号速率、滤波器参数等均可通过修改软件参数实时切换，无需更换硬件
3. **教学价值**：每一个信号处理模块（脉冲成形、时钟同步、载波恢复）都有对应的 GNU Radio 模块和可视化输出，与通信理论教材（如 Proakis《数字通信》）中的公式一一对应

选择 USRP B210 作为硬件平台，是因为其在成本（相较于 USRP X310/N310）、带宽（最大 56 MHz 瞬时带宽）和频率覆盖（70 MHz–6 GHz）之间取得了良好的平衡，且拥有成熟的 UHD 驱动和 GNU Radio 集成支持。

### 1.3 本项目的研究目标

本项目旨在构建一个**功能完整、具备实际传输能力的 QPSK 图像传输实验平台**，围绕以下目标展开：

- 实现基于 B210 的端到端 QPSK 无线图像/视频传输
- 设计并实现自定义的数据链路层帧协议（含帧同步、纠错编码、丢帧补偿）
- 建立系统化的测量与评估体系，覆盖传输性能、误码特性和视频质量三个维度
- 提供友好的 GUI 控制台，降低操作门槛

---

## 第二章  系统总体方案

### 2.1 硬件架构

系统采用双 B210 独立收发架构，两台 USRP B210 分别连接至两台 Windows 11 主机，通过 2.0 GHz 无线信道通信。

```
┌──────────────────┐                        ┌──────────────────┐
│   发送端主机       │                        │   接收端主机       │
│   Windows 11      │                        │   Windows 11      │
│   Python 3.10     │                        │   Python 3.10     │
│   GNU Radio 3.10  │                        │   GNU Radio 3.10  │
│   UHD 4.x         │                        │   UHD 4.x         │
│   PyQt5 GUI       │                        │   PyQt5 GUI       │
└────────┬──────────┘                        └────────┬──────────┘
         │ USB 3.0                                    │ USB 3.0
    ┌────┴─────┐                                ┌────┴─────┐
    │  B210 TX  │  ═════ 2.0 GHz 无线信道 ═════   │  B210 RX  │
    │  LPLWGFG  │                                │  JIAQSGL  │
    └──────────┘                                └──────────┘
```

**关键硬件参数**：

| 参数 | 取值 |
|------|------|
| SDR 型号 | Ettus USRP B210 (2 块) |
| 频率范围 | 70 MHz – 6 GHz |
| 最大瞬时带宽 | 56 MHz |
| 主机接口 | USB 3.0 SuperSpeed |
| ADC/DAC 分辨率 | 12 bit |
| 双工能力 | 全双工 (2T2R) |

### 2.2 软件栈

| 组件 | 版本/说明 |
|------|-----------|
| Python | 3.10 (通过 radioconda 管理) |
| GNU Radio | 3.10.12.0 |
| UHD | 4.x (USRP Hardware Driver) |
| GUI 框架 | PyQt5 |
| 数值计算 | NumPy |
| 视频处理 | FFmpeg (ffmpeg/ffprobe/ffplay 自包含) |
| Conda 环境 | `qpsk-radio` |

### 2.3 系统目录结构

```
QPSK/
├── QPSKtx/                                    # 发送端
│   ├── qpsk_tx.py                             # 主程序 (~2300 行, GUI 控制台)
│   ├── qpsk_tx.grc                            # GNU Radio Companion 流图
│   ├── qpsk_tx_rx_with_uhd_epy_block_1.py    # TX 帧编码器 (Embedded Python Block)
│   ├── run_qpsk_tx.bat                        # 一键启动脚本
│   ├── input/                                 # 待发送视频
│   ├── scripts/
│   │   ├── run_transfer.py                    # 无头模式批量传输
│   │   └── run_webcam.py                      # 无头模式摄像头采集
│   └── measurements/
│       └── tools/
│           ├── measurement_store.py           # SQLite 存储
│           ├── measurement_analysis.py        # 误码+视频质量分析
│           └── webcam_capture.py              # 摄像头采集
├── QPSKrx/                                    # 接收端
│   ├── qpsk_rx.py                             # 主程序 (~1860 行, GUI 控制台)
│   ├── qpsk_rx.grc                            # GNU Radio Companion 流图
│   ├── qpsk_tx_rx_with_uhd_epy_block_0.py    # RX 帧解码器 (Embedded Python Block)
│   └── measurements/                          # 同 TX 端测量工具
└── scripts/
    ├── probe_sdr_link_power.py                # 链路功率探测
    ├── test_endpoint_device_config.py         # 设备配置验证
    ├── test_filename_metadata.py              # 文件名元数据测试
    └── test_split_link_sanity.py              # 端到端完整性测试
```

### 2.4 端到端数据流

```
┌─ 发送端 ─────────────────────────────────────────────────────────────┐
│                                                                       │
│  视频文件 ──→ [文件编码器] ──→ [QPSK 调制器] ──→ [RRC 脉冲成形]     │
│     │              │                   │                │              │
│     │        帧协议封装        差分编码+星座映射    根升余弦滤波       │
│     │        重复编码          每符号 4 采样点      α=0.35            │
│     │        行程编码                                              │
│     │                                       │                        │
│                               [Throttle 限速] ──→ [UHD Sink → B210]  │
└────────────────────────────────────┬───────────────────────────────────┘
                                     │
                             2.0 GHz 无线信道
                           (多径衰落 + AWGN + 频偏)
                                     │
┌─ 接收端 ───────────────────────────┴───────────────────────────────────┐
│                                                                         │
│  B210 ──→ [UHD Source] ──→ [PFB 时钟同步] ──→ [CMA 线性均衡(15阶)]    │
│                                  │                     │                │
│                            Gardner 定时恢复      自适应信道补偿         │
│                                  │                                      │
│           [Costas Loop 载波恢复] ──→ [QPSK 星座解码] ──→ [差分解码]    │
│           [符号映射] ──→ [Unpack 2bits/byte] ──→ [文件解码器]          │
│                                                       │                │
│                                       帧检测→多数判决→行程解码→写文件  │
│                                                       │                │
│                                              [输出视频文件]             │
└───────────────────────────────────────────────────────────────────────┘
```

---

## 第三章  QPSK 调制解调原理与实现

### 3.1 QPSK 星座映射

QPSK（Quadrature Phase Shift Keying，四相移键控）将每 2 个比特映射到复平面上的 4 个星座点之一。本项目采用 Gray 编码 QPSK，星座点定义如下：

$$
s_i \in \left\{ \frac{\sqrt{2}}{2} + j\frac{\sqrt{2}}{2},\; -\frac{\sqrt{2}}{2} + j\frac{\sqrt{2}}{2},\; -\frac{\sqrt{2}}{2} - j\frac{\sqrt{2}}{2},\; \frac{\sqrt{2}}{2} - j\frac{\sqrt{2}}{2} \right\}
$$

对应的代码实现（`qpsk_tx.py` 第 255 行）：

```python
self.qpsk = digital.constellation_rect(
    [0.707+0.707j, -0.707+0.707j, -0.707-0.707j, 0.707-0.707j],
    [0, 1, 2, 3], 4, 2, 2, 1, 1
).base()
```

四个星座点幅度归一化为 1（$\sqrt{0.707^2 + 0.707^2} = 1$），相邻星座点仅相差 1 比特（Gray 编码），使符号判决错误时平均比特错误最小化。

**调制方式选择 QPSK 的理由**：在 B210 有限的发射功率和无线信道条件下，QPSK 在频谱效率（2 bps/Hz）与误码率性能（在相同 $E_b/N_0$ 下优于 16QAM）之间提供了良好的折衷。相较于 BPSK（1 bps/Hz），QPSK 在相同带宽下吞吐量翻倍；相较于高阶 QAM，QPSK 对相位噪声和非线性失真具有更强的鲁棒性。

### 3.2 差分编码消除相位模糊

接收端的 Costas 环在锁定载波相位时存在 90° 整数倍的相位模糊，即恢复的星座图可能旋转 $0°, 90°, 180°, 270°$ 中的任一角度。若直接进行绝对星座判决，将导致严重的突发误码。

本系统在发射端采用差分编码解决此问题：

```python
self.digital_constellation_modulator_0 = digital.generic_mod(
    constellation=qpsk,
    differential=True,       # 差分解码，消除相位模糊
    samples_per_symbol=sps,
    pre_diff_code=True,
    excess_bw=excess_bw,
)
```

差分编码的原理是传输相邻符号之间的相位差而非绝对相位。接收端通过模 4 差分译码（`digital.diff_decoder_bb(4, ...)`）恢复原始符号序列，有效消除了 Costas 环的相位模糊。

### 3.3 根升余弦（RRC）脉冲成形

矩形脉冲的频谱旁瓣衰减缓慢（~13 dB/decade），会引起严重的邻道干扰。RRC 滤波器通过控制滚降因子 α 在频谱效率和符号间干扰（ISI）抑制之间取得平衡。

RRC 滤波器的频率响应为：

$$
H_{RRC}(f) = \begin{cases}
\sqrt{T_s}, & |f| \leq \frac{1-\alpha}{2T_s} \\[6pt]
\sqrt{\frac{T_s}{2}\left[1 + \cos\left(\frac{\pi T_s}{\alpha}\left(|f| - \frac{1-\alpha}{2T_s}\right)\right)\right]}, & \frac{1-\alpha}{2T_s} < |f| \leq \frac{1+\alpha}{2T_s} \\[6pt]
0, & |f| > \frac{1+\alpha}{2T_s}
\end{cases}
$$

其中 $T_s$ 为符号周期，α 为滚降因子。

本项目参数：α = 0.35，滤波器阶数 = 11 × sps × nfilts = 11 × 4 × 32 = **1408 阶**。

```python
self.rrc_taps = firdes.root_raised_cosine(
    nfilts,                 # 增益归一化
    nfilts,                 # 采样率因子 (32 相滤波器组)
    1.0/float(sps),         # 归一化截止频率
    0.35,                   # 滚降因子 α
    11*sps*nfilts           # 滤波器阶数
)
```

发射端和接收端**各使用一个 RRC 滤波器**，二者级联等效于升余弦（RC）滤波器，在最佳采样时刻实现零 ISI（满足 Nyquist 第一准则），同时最大化接收信噪比（匹配滤波）。

---

## 第四章  接收端同步算法

在实际无线通信中，发射机和接收机的本振（LO）由各自独立的晶振驱动，不可避免地存在**频率偏移**（通常数百 Hz 到数 kHz）和**相位偏移**。此外，无线信道的多径效应导致频率选择性衰落，破坏子载波间的正交性。接收端需要三个级联的同步模块来恢复出可靠的符号序列。

### 4.1 PFB 时钟同步（符号定时恢复）

**问题**：发射端 DAC 和接收端 ADC 的采样时钟来自不同晶振，即使标称值相同，实际仍存在 ppm 级的频率偏差。这种偏差会随时间累积，导致采样时刻逐渐偏离最佳判决点（"眼图"的中心开口位置），最终造成符号间干扰和误码率骤升。

**解决方案**：多相滤波器组（Polyphase Filter Bank, PFB）联合 Gardner 定时误差检测算法。

```python
self.digital_pfb_clock_sync_xxx_0 = digital.pfb_clock_sync_ccf(
    sps,                # 每符号 4 个采样
    2*3.14/100.0,       # 环路带宽 ≈ 0.0628
    rrc_taps,           # 复用 RRC 作为匹配滤波器
    nfilts,             # 32 相滤波器组
    0,                  # 初始相位
    0.5,                # 最大定时偏差
    2                   # 输出每符号 2 个采样
)
```

**工作原理**：
1. PFB 包含 32 组不同相位的 RRC 滤波器，每组对应采样时刻的一个微调偏移
2. Gardner 定时误差检测器从接收信号中提取定时误差信号，不依赖载波同步（可在载波恢复前工作）
3. 反馈环路根据误差信号动态切换滤波器组相位，持续追踪最佳采样时刻
4. 输出信号被降采样到每符号 2 个采样点，为后续均衡和判决做准备

### 4.2 CMA 盲自适应均衡

**问题**：无线信道中的多径传播使接收信号包含多个延迟副本，频域表现为频率选择性衰落，时域表现为符号间干扰（ISI）。

**解决方案**：恒模算法（Constant Modulus Algorithm, CMA）是一种盲均衡算法，利用 QPSK 信号恒包络的特性，无需训练序列即可自适应调整均衡器系数。

```python
self.variable_adaptive_algorithm = digital.adaptive_algorithm_cma(
    qpsk,       # QPSK 星座对象
    0.001,      # 步长 μ (收敛速度 vs 稳态误差的折衷)
    4           # 滤波器阶数参数
).base()

self.digital_linear_equalizer_0 = digital.linear_equalizer(
    15,                 # 15 阶 FIR 均衡器
    2,                  # 每符号 2 采样
    variable_adaptive_algorithm,
    True,               # 自适应使能
    [], 'corr_est'      # 相关估计初始化 (加速收敛)
)
```

**CMA 的数学原理**：
CMA 通过最小化代价函数 $J(w) = E\left[\left(|y(n)|^2 - R_2\right)^2\right]$ 来更新均衡器系数 $w$，其中 $R_2 = E[|s(n)|^4] / E[|s(n)|^2]$ 为 QPSK 信号的恒模参考值。系数更新采用随机梯度下降：

$$
w(n+1) = w(n) - \mu \cdot \left(|y(n)|^2 - R_2\right) \cdot y(n) \cdot x^*(n)
$$

其中 μ = 0.001 为步长，在收敛速度（大步长）和稳态误差（小步长）之间取得平衡。15 阶 FIR 滤波器提供了足够的自由度来补偿典型室内多径信道（延迟扩展通常在数十纳秒量级）。

### 4.3 Costas 环载波恢复

**问题**：收发本振频偏导致接收星座图持续旋转，相位偏移导致星座图整体偏转。QPSK 对载波相位敏感——45° 的相位误差已足以使星座点跨过判决边界。

**解决方案**：Costas 环是一种经典的载波恢复锁相环（PLL），专门设计用于抑制调制信号的载波分量为零的通信体制（如 BPSK/QPSK）。

```python
self.digital_costas_loop_cc_0 = digital.costas_loop_cc(
    0.125,      # 环路带宽 — 比 TX 端默认值 0.0628 更宽
    4,          # 4 阶（QPSK 专用）
    False       # 不使用二阶环路滤波器
)
```

**RX 端环路带宽设为 0.125 的原因**：接收端本振与发射端本振之间存在未知的频率偏差（两台独立 B210 的晶振差异可达数 kHz），更宽的环路带宽使 Costas 环具有更大的捕获范围和更快的锁定速度，确保能在传输开始后迅速锁定载波相位。

---

## 第五章  自定义数据链路层协议

由于 GNU Radio 本身不提供成帧、纠错和重传机制，我们设计并实现了一套完整的自定义数据链路层协议。协议实现分为两个 GNU Radio Embedded Python Block：`epy_block_1`（TX 编码器）和 `blk_cal_error`（RX 解码器）。

### 5.1 空中帧格式

```
┌──────────────────────────────────────────────────────────────────┐
│                       空中帧 (Air Frame)                          │
├──────────┬───────────────────────┬───────────────────────────────┤
│ Preamble │       Header          │          Payload              │
│   8 B    │  4 B × repet (×3)     │  payload_data_len × repet     │
│          │  SN (unsigned, BE)    │                                │
└──────────┴───────────────────────┴───────────────────────────────┘
```

**Preamble（前导序列）**：8 字节固定序列 `[0xAC, 0xDD, 0xA4, 0xE2, 0xF2, 0x8C, 0x20, 0xFC]`，用于接收端帧同步（帧起始位置检测）。通过精心选择的自相关特性良好的序列，使 preamble 在噪声中仍可被可靠检测。

**Header（帧头）**：4 字节无符号大端整数，表示帧序号（Sequence Number, SN）。因采用重复编码（repet = 3），header 实际占用 4 × 3 = 12 字节。SN 的语义：
- **SN = 1**：文件信息帧，payload 包含文件大小（4 字节）、CRC32（4 字节）及可选的文件名元数据（以 4 字节魔术字 `QFN1` 标识）
- **SN = 0**：流结束帧 (End of Stream)，payload 全为 `0xFF`
- **SN ≥ 2**：数据帧，payload 为经过零值行程编码的文件数据

**Payload**：在 fast2x 模式下 payload_data_len = 72 字节，经 repet = 3 重复后实际占用 72 × 3 = 216 字节。

**单帧总长（fast2x）**：8 + 12 + 216 = **236 字节（1888 比特）**

### 5.2 重复编码 (Repetition Coding)

为对抗无线信道中的突发误码，每帧的 Header 和 Payload 均进行 rep = 3 次重复传输。接收端通过**多数判决**（majority voting）恢复原始数据：

```python
def repet_dcode(self, datas, repet_num):
    for idx in range(o_datas_len):
        zero_num = 0
        for x in range(repet_num):
            if int_datas[o_datas_len * x + idx] == 0:
                zero_num += 1
        if repet_num >= 2 * zero_num:  # 3 份中至少 2 份为 0 → 判为 1
            o_datas[idx] = 1
```

对于 repet = 3 的场景，同一位置的 3 份副本中至少 2 份为 0 时判为 1（否则为 0），可在 3 份中容忍 1 份出错。这种简单编码以 3 倍冗余换取约 4.8 dB 的编码增益（在 AWGN 信道下），适合低成本实现。

### 5.3 零值行程编码 (Zero-Run-Length Encoding)

视频文件常包含大量连续零值区域（压缩后的 I 帧、静音区等）。直接传输零值在处理中会引发问题。本方案采用行程编码：遇到零值时计零，遇到非零时输出 `[0, zero_count, data_byte]` 三元组，接收端据此还原原始数据。

此编码在视频文件上的压缩效率显著——对典型的 H.264 编码视频，零值占比甚高，行程编码可有效减少需处理的特殊数据模式。

### 5.4 Preamble 软判决检测

接收端需在连续比特流中定位 preamble 位置。采用**软判决相关检测**，允许一定的比特容错：

```python
def find_preamble(self, datas):
    for i in range(total_num - self.preamble_bits_num + 1):
        error_num = 0
        for j in range(self.preamble_bits_num):
            if (datas[i+j] - 0.5) * (self.preamble_bits[j] - 0.5) < 0:
                error_num += 1
                if error_num >= self.preamble_bits_num * self.risks:
                    break
        if error_num < self.preamble_bits_num * self.risks:
            return i
    return -1
```

容忍度 `risks = 0.22`，即允许 64 位 preamble 中最多 **14 位**出错。在有干扰的实际信道中，这一容错设计显著提高了帧同步的成功率，避免了因个别比特错误导致的整帧丢失。

### 5.5 丢帧补偿与重复帧纠正

无线传输不可避免地存在帧丢失（由深度衰落或突发干扰导致）。接收端实现了两级修复策略：

**丢帧检测与补偿**：通过 SN 序列号的连续性监控丢帧。当检测到 SN 跳跃（例如从 SN=5 直接跳到 SN=8，丢失了 SN=6 和 SN=7），自动在输出文件中填充对应数量的零字节，保持文件长度与原始一致，防止文件结构损坏。

**重复帧纠正**：在噪声较高的场景下，同一帧可能被重复接收（例如因重传或 preamble 误触发）。接收端维护一个最近 2000 帧的历史缓存（`recent_frame_records`），对疑似重复帧进行多数投票纠错，提取多个副本中最可靠的数据。

### 5.6 传输时序控制

发射端的传输流程经过精细的时序编排：

1. **训练阶段**：循环发送 test_data（preamble + 全零 header + 测试 payload），训练帧数量：fast2x 模式 20,000 帧，compat 模式 8,000 帧。此阶段旨在让接收端的 CMA 均衡器和 Costas 环充分收敛
2. **保护间隔**：发送 `n_zero_frame` 个保护帧（fast2x 模式 2,400 帧），为接收端提供稳定的参考
3. **数据传输**：先发送 SN=1 文件信息帧，随后逐个发送数据帧（SN≥2），最后发送尾部重放（tail replay，fast2x 模式重放 3 次）增加冗余
4. **流结束**：SN=0 的 EOS 帧标识传输完成

---

## 第六章  系统工作模式

系统设计了四种传输模式，通过 `transfer_profiles` 字典统一管理，支持 GUI 一键切换：

| 参数 | compat（原始兼容） | fast2x（高速） | webcam（摄像头） | streaming（实时流） |
|------|-------------------|----------------|------------------|---------------------|
| payload_data_len | 36 B | 72 B | 72 B | 72 B |
| repet | 3 | 3 | 3 | 3 |
| frame_rate_factor | 250 | 1000 | 1000 | 1000 |
| n_zero_frame | 1200 | 2400 | 2400 | 2400 |
| n_training_frames | 8000 | 20000 | 20000 | 20000 |
| n_tail_replays | 1 | 3 | 3 | 3 |
| 有效吞吐 | ~17.5 KiB/s | ~70 KiB/s | ~70 KiB/s | ~70 KiB/s |
| 数据编码 | RLE | RLE | RLE | 原始字节 |

**compat 模式**：帧小（36 B payload），训练帧少（8000），启动快，适合干扰较强或需要快速验证基本连通性的场景。

**fast2x 模式**：帧大（72 B），帧率高（1000 fps），训练充分（20000 训练帧 + 3 次尾部重放），吞吐量约 compat 的 4 倍，是主要的文件传输模式。空中速率计算如下：

$$R_{air} = 1000 \times 236 \times 8 = 1{,}888{,}000 \text{ bps} \approx 1.9 \text{ Mbps}$$

$$R_{payload} = 1000 \times 72 = 72{,}000 \text{ B/s} \approx 70 \text{ KiB/s}$$

**webcam 模式**：先通过摄像头录制完整视频文件，再以 fast2x 参数进行无线传输。适用于不需要实时性的录像传输场景（如录制一段监测视频后回传）。

**streaming 模式**：摄像头实时采集（320×240, 15 fps, ~500 kbps）、实时编码、实时传输。与前三者的关键差异在于：数据不经过行程编码（RLE），直接以原始字节流传输，以降低编码延迟。接收端实时播放重建的视频流。

---

## 第七章  测试验证体系

为全面评估系统性能，我们构建了多层级的测量与验证体系，覆盖传输性能、误码特性和视频质量三个维度。

### 7.1 测量指标体系

**传输层指标**：

| 指标 | 说明 |
|------|------|
| duration_seconds | 传输总耗时 |
| throughput_bytes_per_second | 有效数据吞吐率 |
| source_crc32 / output_crc32 | 源文件与输出文件的 CRC32 校验值 |
| crc_match | CRC 是否完全匹配 |
| decoded_frame_count | 成功解码的帧数 |
| missing_frame_count | 丢失的帧数 |
| duplicate_frame_count | 重复接收的帧数 |
| max_consecutive_missing_frames | 最大连续丢帧数（反映链路突发中断情况） |
| per_proxy | 帧错误率近似值 = missing / (decoded + missing) |

**文件差异分析**（`measurement_analysis.py`）：

| 指标 | 说明 |
|------|------|
| diff_bytes | 差异字节总数 |
| byte_error_rate | 字节错误率（BER 在字节层面的近似） |
| first_diff_offset / last_diff_offset | 首个/最后一个差异偏移 |
| diff_span_bytes | 差异影响跨度 |
| diff_head/middle/tail_bytes | 文件前/中/尾三段差异分布 |
| diff_region | 差异集中区域判定（集中在前部/中部/尾部/分散） |

差异分布的三段定位具有重要的诊断价值：若错误集中在前部，可能暗示接收端同步收敛前的初始误码；集中在尾部则可能指向传输提前终止；均匀分布则通常指向信道噪声。

**视频质量分析**（基于 FFmpeg）：

| 指标 | 范围 | 说明 |
|------|------|------|
| PSNR (Peak Signal-to-Noise Ratio) | dB，越高越好 | 逐像素均方误差的对数度量，> 40 dB 通常认为接近无损 |
| SSIM (Structural Similarity Index) | 0–1，越接近 1 越好 | 基于人眼视觉感知的结构相似性模型 |
| VMAF (Video Multi-method Assessment Fusion) | 0–100，越高越好 | Netflix 开发的主观质量融合模型，93+ 表示优秀 |
| playable_duration_seconds | 秒 | 输出视频的可播放时长验证 |

三指标互为补充：PSNR 对像素级误差敏感，SSIM 考量人类视觉的结构感知，VMAF 融合多模型逼近主观评分（MOS）。

### 7.2 数据持久化架构

所有测量数据通过 `measurement_store.py` 存储至 SQLite 数据库（`measurements/data/measurements.sqlite3`），表结构包含 16 个基础字段 + 21 个扩展字段，覆盖上述全部指标。

```sql
CREATE TABLE IF NOT EXISTS measurements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    source_file TEXT NOT NULL,
    output_file TEXT NOT NULL,
    center_freq_hz REAL,
    sample_rate REAL,
    tx_gain REAL, rx_gain REAL,
    input_size_bytes INTEGER, output_size_bytes INTEGER,
    -- ... 传输指标 ...
    diff_bytes INTEGER, byte_error_rate REAL,
    -- ... 误码分析指标 ...
    psnr_avg REAL, ssim_all REAL, vmaf REAL,
    -- ... 视频质量指标 ...
);
```

支持 CSV 导出功能，方便用 Excel/Python 进行进一步的统计分析。

### 7.3 GUI 测量工作台

主程序的测量工作台采用三 Tab 布局：

- **本次测量**：显示最近一次传输的即时结果（耗时、吞吐率、CRC 状态）
- **分析结果**：显示文件差异分析（逐字节比对）和视频质量分析（PSNR/SSIM/VMAF）
- **历史记录**：SQLite 全量记录的表格视图，支持搜索、排序、删除和 CSV 导出

分析计算在后台线程（`MeasurementMetricWorker`, QThread）中执行，避免阻塞 GUI 主线程。

### 7.4 辅助测试工具

除主程序内置的测量功能外，系统还提供了四个独立的测试脚本：

| 脚本 | 用途 |
|------|------|
| `probe_sdr_link_power.py` | 探测 B210 收发链路的功率和基本工作状态 |
| `test_split_link_sanity.py` | 分离链路完整性测试，验证 TX→RX 端到端基本连通性 |
| `test_filename_metadata.py` | 验证文件名元数据（`QFN1` 魔术字）的正确传输 |
| `test_endpoint_device_config.py` | 验证 B210 设备配置（serial、antenna、gain 等）的一致性 |

---

## 第八章  已完成工作与阶段性成果

### 8.1 核心功能完成情况

| 模块 | 状态 | 说明 |
|------|------|------|
| QPSK 调制器 | 完成 | Gray 编码，差分编码，RRC 脉冲成形（α=0.35，1408 阶） |
| QPSK 解调器 | 完成 | 星座解码 + 差分解码 + 符号映射 + 比特解包 |
| UHD 收发接口 | 完成 | B210 配置（频率、增益、采样率、天线端口），支持环境变量覆盖 |
| PFB 时钟同步 | 完成 | 32 相滤波器组 + Gardner 定时恢复 |
| CMA 自适应均衡 | 完成 | 15 阶 FIR，步长 0.001，corr_est 初始化 |
| Costas 环载波恢复 | 完成 | 4 阶 QPSK 专用 PLL，环路带宽 0.125 |
| 自定义帧协议 | 完成 | Preamble 同步 + Header + Payload，repet=3 重复编码 |
| 零值行程编码 | 完成 | RLE 编解码（file 模式），streaming 模式原始字节直通 |
| 丢帧补偿 | 完成 | SN 跳跃检测 + 零值填充 + 重复帧多数纠错 |
| 四种传输模式 | 完成 | compat / fast2x / webcam / streaming，GUI 一键切换 |
| TX GUI 控制台 | 完成 | 增益滑块、频率输入、模式选择、文件选择、进度显示 |
| RX GUI 控制台 | 完成 | 增益滑块、频率输入、链路状态、进度条 |
| 测量数据库 | 完成 | SQLite 16+21 字段完整 schema |
| 文件差异分析 | 完成 | 逐字节比对 + 三段分布定位 |
| 视频质量评估 | 完成 | PSNR + SSIM + VMAF 三指标 |
| 测量 GUI 工作台 | 完成 | 本次测量 / 分析结果 / 历史记录 三 Tab |
| 无头批量模式 | 完成 | `run_transfer.py`（文件批量传输）、`run_webcam.py`（摄像头采集传输） |
| 测试脚本 | 完成 | 4 个独立验证脚本（链路探测、设备配置、元数据、端到端） |

### 8.2 软件工程质量

- **代码规模**：发送端主程序 ~2,300 行，接收端主程序 ~1,860 行，TX 编码器 ~560 行，RX 解码器 ~650 行，测量分析 ~400 行，总计约 **5,800 行** Python 代码（不含 GNU Radio 自动生成部分）
- **面向对象设计**：TX/RX 主程序采用 `gr.top_block` + `Qt.QWidget` 多重继承，测量分析在独立 QThread 中异步执行
- **错误处理**：流图异常捕获（`catch_exceptions=True`），UHD 设备检测与环境变量降级策略
- **环境管理**：radioconda conda 环境，`run_*.bat` 一键启动脚本，自动激活环境

### 8.3 关键 Bug 修复记录

通过 git 日志反映的迭代过程：

1. **flush 风暴修复**：解决了接收端在传输结束时产生的密集 flush 操作导致 CPU 飙升的问题
2. **模式切换崩溃**：修复了运行时切换传输模式导致的流图状态不一致
3. **B210 溢出优化**：通过调整 UHD 缓冲区参数（`num_send_frames=2048`）降低溢出率
4. **PFB 时钟同步 API 兼容**：移除了对不存在方法 `set_samp_rate` 的调用
5. **流式播放集成**：接收端添加了对 streaming 模式的实时视频播放支持

---

## 第九章  后续计划

### 9.1 近期优化（本学期剩余时间）

1. **信道编码升级**：当前 repet=3 的简单重复编码可用卷积码或 Turbo 码替代，在相同冗余度下获得 3–5 dB 的额外编码增益
2. **自动增益控制（AGC）**：当前 TX/RX 增益需手动调节，添加 AGC 模块可根据接收信号强度自动调整增益，提升易用性
3. **自适应调制**：在信道条件良好时自动切换到 16QAM，提升吞吐量；信道恶化时回退至 QPSK，实现速率-可靠性动态折衷
4. **射频性能标定**：使用矢量信号分析仪（VSA）或频谱仪实测 EVM、ACPR、相位噪声等射频指标，建立量化性能基线

### 9.2 中期扩展（下学期）

5. **OFDM 多载波传输**：将单载波 QPSK 升级为 OFDM，以对抗频率选择性衰落信道，向 4G/5G 和 WiFi 物理层靠拢
6. **跨平台部署**：将系统从 Windows 移植至 Linux（Ubuntu），利用 Linux 更成熟的 UHD/GNU Radio 生态获得更好的实时性能
7. **多天线 MIMO**：利用 B210 的 2T2R 能力实现 2×2 MIMO，通过空间复用提升频谱效率

---

## 参考文献

[1] Proakis, J. G., & Salehi, M. (2008). *Digital Communications* (5th ed.). McGraw-Hill.

[2] GNU Radio documentation. https://wiki.gnuradio.org/

[3] Ettus Research. USRP B210 Product Overview. https://www.ettus.com/all-products/UB210-KIT/

[4] Gardner, F. M. (1986). A BPSK/QPSK Timing-Error Detector for Sampled Receivers. *IEEE Transactions on Communications*, 34(5), 423–429.

[5] Godard, D. (1980). Self-Recovering Equalization and Carrier Tracking in Two-Dimensional Data Communication Systems. *IEEE Transactions on Communications*, 28(11), 1867–1875.

[6] Costas, J. P. (1956). Synchronous Communications. *Proceedings of the IRE*, 44(12), 1713–1718.

[7] Wang, Z., et al. (2004). Image Quality Assessment: From Error Visibility to Structural Similarity. *IEEE Transactions on Image Processing*, 13(4), 600–612.

[8] Netflix. VMAF: Video Multi-Method Assessment Fusion. https://github.com/Netflix/vmaf

---

*本报告由 QPSK SDR 图传系统开发团队撰写，代码版本基于 git commit `5da7c7d` 及后续迭代。*
