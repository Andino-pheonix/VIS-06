# 跨扫视稳定｜VIS-06

这个项目用 512 × 384 的虚拟眼睛（针孔眼部相机），检验提前提供伴随放电转角能否帮助神经网络区分自身转眼引起的视网膜位移和目标物体的真实运动。完整网络（CD+）可接收伴随放电的模拟信号，指令置零对照（CD−）用来估计这条输入的贡献。

## 一、阅读报告

[REPORT.md](REPORT.md) 介绍跨扫视稳定与模型设计的对应关系、配对实验及早晚读出结果，并讨论蓝球干扰、跨形状泛化和实验边界。冻结结果、预注册参数、设计常量与派生指标可在 [artifacts/](project/artifacts/) 查看。

## 二、复现实验

下载仓库 ZIP 或克隆仓库。需要 64 位 Python 3.12。从仓库根目录运行以下 Windows PowerShell 命令。安装完成后，快速复现可离线在 CPU 上完成。它只读取已保存的预测，核对主检验及三个种子的 12 项数值，并在 `project/repro_out/` 生成比较 JSON 与 PNG 图。

```powershell
py -3.12 -m venv project/.venv
.\project\.venv\Scripts\python.exe -m pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu
.\project\.venv\Scripts\python.exe -m pip install -r project/requirements.txt
.\project\.venv\Scripts\python.exe -B project/src/reproduce.py
.\project\.venv\Scripts\python.exe -B project/src/verify_report.py
```

复现脚本支持 `--output-dir`。报告校验结果写入本地归档目录。 [快速复现入口](project/src/reproduce.py) · [数值与链接校验](project/src/verify_report.py)

### 从头训练与评估

完整流程需要 NVIDIA GPU。请按驱动及平台在训练用环境中安装 **PyTorch 2.5.1 的 CUDA 版本**，再装其余依赖。若复用上面安装了 CPU 版的环境，先卸载其中的 `torch`。从仓库根目录运行以下 PowerShell 命令，指定 `project/runs/` 下一个尚不存在的运行目录和一个新的房间起始种子。程序用连续四个种子分别生成训练、开发及两个留出划分，并拒绝与已登记的原实验、历史或演示种子重叠。新运行的留出集在开发校准通过后只评分一次，评估入口在评分前写入排他锁。由于房间和硬件可不同，新训练的数值会有变化。 [PyTorch 官方安装指南](https://pytorch.org/get-started/locally/) · [PyTorch 历史版本](https://pytorch.org/get-started/previous-versions/)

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

安装依赖后，在 Windows 双击 [启动演示.bat](启动演示.bat)。启动器优先使用 `VIS06_PYTHON`，再尝试仓库的 `project/.venv` 和系统 Python 启动器。默认使用 CPU，服务只监听本机，自动选择 8770 起的空闲端口。关闭启动窗口即可停止服务。也可以从仓库根目录运行 `.\project\.venv\Scripts\python.exe -B project/demo/server.py`。本演示由本机 Python 提供模型推理服务，下载后启动才可交互。

在 A 区设置扫视幅角、红蓝球运动和本体眼位反馈延迟，点击 **运行实验** 后才生成真实输入和模型判决。B 区可重播或逐帧查看扫视，C 区并列显示 CD+、CD− 的结果和机制解读。实时对照使用独立演示房间。 [演示服务](project/demo/server.py) · [种子划分核查](project/demo/demo_seeds.json)

代码、依赖清单、配图和冻结数据集中在 `project/`。按上面的步骤可生成本地环境、复现输出和报告校验记录。
