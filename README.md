# 跨扫视视觉稳定｜实验报告与可复现代码

**组号** 10  
**组员** 邓凌波、彭旭炀、王雯迪、高俪萌

本项目用 512 × 384 的虚拟眼睛（针孔眼部相机），检验提前提供伴随放电转角能否帮助神经网络区分自身转眼引起的视网膜位移和目标物体的真实运动。完整网络（CD+）接收伴随放电模拟信号，指令置零对照（CD−）用于估计该通路的贡献；并补充了前代低分辨率模型（64 × 48）上的转角/几何/学习三层归因、压力测试与混合微调探索性分析。

## 一、阅读报告

[REPORT.md](REPORT.md)（及导出的 [REPORT.pdf](REPORT.pdf)）包含以下核心部分：

1. **生物学机制**（七小节 + 脑区解剖与时序配图）：扫视环路、伴随放电、眼位本体感觉、预测重映射、增益场、扫视抑制、位移抑制与空白效应；
2. **神经网络架构与配对实验设计**：512 × 384 双帧重投影网络与五档眼位延迟因子留出实验；
3. **核心实验结果**：确认性主检验（+2.0608 d′）、早/晚期读出恢复对照、移动蓝球陷阱/跨形状泛化/静止微跳边界检验；
4. **归因分析（探索性，前代低分辨率模型）**：直接帧差 → 带噪指令几何 → 冻结网络 → 画面估计转角 → 混合局部微调与压力测试；
5. **生物学贴合度与结论边界**，以及完整参数与分档数值附录。

冻结结果、预注册参数、设计常量、文献参考与前代归因数据可在 [artifacts/](project/artifacts/) 查看。

## 二、复现实验

需要 64 位 Python 3.12。从仓库根目录运行以下 PowerShell 命令，所有快速复现均可在 CPU 上离线完成：

```powershell
py -3.12 -m venv project/.venv
.\project\.venv\Scripts\python.exe -m pip install -r project/requirements.txt

# 1. 复现本代 512×384 确认性主检验（核对 12 项数值，生成森林图）
.\project\.venv\Scripts\python.exe -B project/src/reproduce.py

# 2. 复现前代 64×48 归因分析、压力测试与混合局部微调（quick 约 10 秒；完整 32 房间可加 --mode full）
.\project\.venv\Scripts\python.exe -B project/src/reproduce_attribution.py --mode quick

# 3. 核对报告全部标注数值与相对链接
.\project\.venv\Scripts\python.exe -B project/src/verify_report.py
```

- [主检验快速复现](project/src/reproduce.py)：读取已保存的冻结预测缓存，核对主检验及三种子 12 项数值，在 `project/repro_out/` 生成 `primary_comparison.json` 与 `vis06_primary.png`（支持 `--output-dir`）。
- [归因与混合微调复现](project/src/reproduce_attribution.py)：离线复现直接帧差、带噪指令几何、背景带画面估计、真值转角几何、指令定中心 ±5° 局部微调与兜底规则，以及大转角/低纹理/背景带干扰/平移压力测试，在 `project/repro_out/` 生成 `attribution_repro.json`（支持 `--mode quick|full` 与 `--output-dir`）。
- [数值与链接校验](project/src/verify_report.py)：校验 `REPORT.md` 全部 `metric` 标注及相对链接，结果写入本地归档目录。

### 从头训练与评估（本代 512×384 模型）

完整训练需要 NVIDIA GPU。请先按驱动及平台安装 **PyTorch 2.5.1 的 CUDA 版本**，再安装其余依赖。从仓库根目录运行以下 PowerShell 命令，指定 `project/runs/` 下一个尚不存在的运行目录和一个新的房间起始种子。程序用连续四个种子分别生成训练、开发及两个留出划分，并拒绝与已登记的原实验、历史或演示种子重叠。新运行的留出集在开发校准通过后只评分一次，评估入口在评分前写入排他锁。由于房间和硬件可不同，新训练的数值会有变化。 [PyTorch 官方安装指南](https://pytorch.org/get-started/locally/) · [PyTorch 历史版本](https://pytorch.org/get-started/previous-versions/)

```powershell
$env:VIS06_RUN_DIR = 'runs/run-01'
$env:VIS06_ROOM_SEED = '170600001'
$python = '.\project\.venv\Scripts\python.exe'
& $python -B project/src/train.py
if ($LASTEXITCODE -ne 0) { throw '训练或开发校准失败' }
& $python -B project/src/evaluate.py
if ($LASTEXITCODE -ne 0) { throw '留出评估失败' }
& $python -B project/src/score_cache.py --write project/runs/run-01/results/main_test.json
```

原实验整流程耗时约 22 分钟，实际取决于显卡和磁盘。公开包附带两份训练种子 0 的演示权重；完整训练会生成六份权重。 [训练入口](project/src/train.py) · [单次留出评估](project/src/evaluate.py) · [缓存统计](project/src/score_cache.py)

## 三、运行本地交互演示

安装依赖后，在 Windows 双击 [启动演示.bat](启动演示.bat)。启动器优先使用 `VIS06_PYTHON`，再尝试仓库的 `project/.venv` 和系统 Python 启动器。默认使用 CPU，服务只监听本机，自动选择 8770 起的空闲端口。关闭启动窗口即可停止服务。

在 A 区设置扫视幅角、红蓝球运动和本体眼位反馈延迟，点击 **运行实验** 后才生成真实输入和模型判决。B 区可重播或逐帧查看扫视，C 区并列显示 CD+、CD− 的结果和机制解读。实时对照使用独立演示房间。 [演示服务](project/demo/server.py) · [种子划分核查](project/demo/demo_seeds.json)

根目录可双击启动演示，也可直接打开 README 与报告。代码、依赖清单、配图、冻结数据和本机归档集中放在 `project/`。过程文件、原始数据、本地 Python 环境和运行输出由 Git 忽略。
