# 跨扫视稳定｜从虚拟眼睛的机制建模到运动判别

## 先说结论

**问题**：虚拟眼睛快速转一次眼，整幅画面都会跟着平移。眼前的红球在画面里换了位置，可能是它自己动了，也可能只是被转眼带过去的。要分清这两种情况，得知道眼睛到底转了多少。

**做法**：眼睛实际转到哪里，有一路“眼位反馈”会告诉网络，但这路信号可能来得晚，甚至一直不来。生物大脑在发出转眼命令时会同时留一份副本，称为**伴随放电（Corollary Discharge, CD）**。我们训练了两套结构相同的网络：**CD+** 能提前拿到“准备转多少度”的指令副本；**CD−** 的指令副本始终置零，只能依靠眼位反馈。

**结果**：落稳后不久，眼位反馈还没到或者仍然滞后。这时 CD+ 仍能分清红球动没动，CD− 则几乎把所有试次都判成“没动”，相当于瞎猜。等到晚期读出时，只要眼位反馈已经到达，CD− 也能恢复；如果眼位反馈从头到尾都没有，CD− 一直分不清。

| 读出时刻 | 眼位反馈情况 | CD+ 正确率 | CD− 正确率 |
| --- | --- | ---: | ---: |
| 早期（落稳后约 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.t_early_after_landing_ms -->33.3<!-- /metric --> ms） | 即时到达 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.0.aggregate.full.metric_accuracy.metric_value -->94.5%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.0.aggregate.zero.metric_accuracy.metric_value -->86.6%<!-- /metric --> |
| 早期 | 延迟 <!-- metric: project/artifacts/VIS-06_prereg.json#delays.2 -->6<!-- /metric --> 帧，眼位仍滞后 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.6.aggregate.full.metric_accuracy.metric_value -->87.8%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.6.aggregate.zero.metric_accuracy.metric_value -->50.0%<!-- /metric --> |
| 早期 | 全程缺失 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.-1.aggregate.full.metric_accuracy.metric_value -->88.3%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.-1.aggregate.zero.metric_accuracy.metric_value -->50.0%<!-- /metric --> |
| 晚期（落稳后约 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.t_late_after_landing_ms -->316.7<!-- /metric --> ms） | 延迟 <!-- metric: project/artifacts/VIS-06_prereg.json#delays.2 -->6<!-- /metric --> 帧，已到达 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.6.aggregate.full.metric_accuracy.metric_value -->94.7%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.6.aggregate.zero.metric_accuracy.metric_value -->86.8%<!-- /metric --> |
| 晚期 | 全程缺失 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.-1.aggregate.full.metric_accuracy.metric_value -->88.2%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.-1.aggregate.zero.metric_accuracy.metric_value -->50.0%<!-- /metric --> |

正确率按“动/静”各半的配对试次计算，所以对一半就是瞎猜的水平。

**严格的统计说法**：实验事先锁定了一项确认性主检验：比较“眼位缺失时 CD+ 比 CD− 强多少”和“眼位即时到达时 CD+ 比 CD− 强多少”。两者之差为 **<!-- metric: project/artifacts/main_test.json#confirmatory.metric_dprime_interaction.metric_value -->+2.0608<!-- /metric --> d′**，置信区间远离零，各训练种子方向一致（详见第四节）。d′ 衡量区分“动/静”的能力，为零表示完全分不清。

**适用范围**：结论只在程序生成的三维房间里成立。它说明提前提供转角对这个任务有工程上的帮助，不代表复现了大脑里的神经机制。

---

## 一、生物学现象与相关机制

把视线从桌上的杯子快速移向窗边，这次高速转眼称为**扫视（Saccade）**。扫视会在几十毫秒内让整个外部世界在视网膜上剧烈反向平移，但我们并不会觉得房间在晃动，同时还能立刻察觉窗外正在走动的人。视觉系统面临的核心计算难题是：**如何把自身转眼造成的视网膜整体位移，与外界目标物体的真实运动分离开来？**人类扫后短暂空白实验表明，改变扫视前后物体呈现的连续性，会显著影响人对位移的察觉 [Deubel、Schneider 与 Bridgeman，<!-- metric: project/artifacts/s4_supplementary.json#references.deubel.metric_year -->1996<!-- /metric -->，*Vision Research*](https://www.sciencedirect.com/science/article/pii/0042698995002030/pdf)。

大脑并不是靠一个“稳定器”解决这个问题，而是让好几路信号在不同时间先后到场：转眼命令的副本最早，眼位的本体感觉最晚；中间还有提前改变响应位置的神经元、按眼位改变响应强弱的神经元，以及在转眼瞬间被压低的视觉通路。图一把它们放在同一条时间轴上。下面逐项说明每个机制**在哪些脑区和细胞、收到什么信号、做什么计算、实验怎么证明**，最后写本模型对应了什么。这些机制各有实验证据，但它们是否严格接力完成运动判断，目前还没有定论；本节的模型对照是**功能借鉴**，不是已证实的神经通路。

![一次扫视前后各机制的作用时间](project/figures/bio_timeline.svg)

*图一 · 扫视前后的机制时间轴：上半是生物学时间（文献量级的示意，各条来自不同实验），下半是本模型的帧时间轴。快信号（伴随放电、重映射）覆盖扫前与落稳初期，慢信号（本体感觉、增益场）在落稳后逐步接手。*

### （一）命令从哪里来：扫视环路

- **在哪里**：FEF 与 LIP 选择目标、形成计划 → 上丘中间层与深层的运动地图把计划变成扫视向量（由群体活动编码，不是单个细胞存一个数）→ 脑干扫视发生器（水平方向 PPRF，垂直方向 riMLF）→ 动眼、滑车、外展神经核 → 眼外肌。
- **细胞怎么配合**：脑干的**全停神经元**（甘氨酸能抑制性细胞）在注视期间持续放电，把扫视“锁住”；扫视前它先暂停，**兴奋性爆发神经元**随即高频放电推动眼球，**抑制性爆发神经元**压住拮抗方向；**神经积分器**（水平方向为舌下前置核与前庭内侧核，垂直方向为 Cajal 间质核）把速度信号积分成位置信号，让眼睛停在新位置。
- **和本问题的关系**：这条链只负责把眼睛转过去。视觉系统要知道“刚才是我自己转了眼”，还需要一条从运动系统**回传**的通路。

![四条通路在猴脑中的位置与双步扫视](project/figures/bio_anatomy_circuit.svg)

*图一甲 · 左：猴脑左侧视示意，标出命令下行（蓝）、伴随放电上行（橙）、眼位本体感觉（紫，虚线）和图像上行（青）四条通路；虚线圈为丘脑、上丘、脑干等深部结构的投影位置，非精确解剖。右：双步扫视的几何逻辑与 MD 失活后的落点偏差。示意图，非实测数据。*

### （二）伴随放电：命令的副本先送到

- **在哪里**：上丘中间层的扫视相关神经元 → **丘脑背内侧核（MD）外侧部的中继神经元** → FEF。中继细胞在扫视开始前就放电，活动与扫视方向、幅度相关。下行通路执行扫视，上行通路提供内部监测信息。
- **送的是什么**：“这次要转多少、往哪转”，也就是眼位的变化量 ΔE。它是计划值，实际执行可能有误差。
- **怎么证明**：先用电刺激鉴定细胞：刺激上丘时 MD 细胞被顺向激活，刺激 FEF 时信号能逆向传回，再用碰撞检验确认它们正好架在这条通路上。随后在 MD 注射 muscimol 做可逆失活：单步扫视基本正常，双步扫视的第二跳却出现系统性偏差，落点偏向“没有扣除第一跳”的一侧（图一甲右，属部分损害而非完全丧失）[Sommer 与 Wurtz，<!-- metric: project/artifacts/s4_supplementary.json#references.sommer_science.metric_year -->2002<!-- /metric -->，*Science*](https://www.yorku.ca/jdc/documents/SommerWurtz2002_Science_April11_2013.pdf)。后续研究发现，MD 失活还会减弱 FEF 神经元对未来感受野的响应 [Sommer 与 Wurtz，<!-- metric: project/artifacts/s4_supplementary.json#references.sommer_nature.metric_year -->2006<!-- /metric -->，*Nature*](https://doi.org/10.1038/nature05279)。
- **本模型对应**：控制器在扫视前给出带独立噪声的转角指令，在扫视开始前就可用；网络用它把扫前图对齐到扫后视角。神经元、解剖中继和自主生成指令都没有建模。

### （三）眼位本体感觉：准确，但慢半拍

- **在哪里**：眼外肌的机械状态 → 肌腱处的栅栏状末梢与肌梭（人类有肌梭，猕猴典型肌梭很少，物种差异大）→ 三叉神经相关传入 → 脑干与丘脑中继 → 初级体感皮层 <!-- metric: project/artifacts/biology_reference.json#areas.s1_3a -->3<!-- /metric -->a 区。具体中继与突触连接尚不完全清楚。
- **送的是什么**：眼睛此刻在眼眶里的位置 E。<!-- metric: project/artifacts/biology_reference.json#areas.s1_3a -->3<!-- /metric -->a 区神经元有方向选择性，放电随偏好方向上的眼位偏心度增加；球后麻醉后信号消失，说明它来自外周（Wang 等，<!-- metric: project/artifacts/biology_reference.json#years.wang -->2007<!-- /metric -->）。
- **时间特性**：在追踪与前庭眼反射条件下，持续眼位信号典型滞后几十毫秒（Xu 等，<!-- metric: project/artifacts/biology_reference.json#years.xu_prop -->2011<!-- /metric -->；量级见图一）。它不能直接当作人类每次扫视后的固定延迟。
- **两路怎么合**：伴随放电提前但只是计划，本体感觉准确但滞后。计算上可以按两路的可靠性加权；两路对应的时刻不同时，要先做状态预测再对齐，类似卡尔曼滤波（图一乙左）。这是计算框架，不是已证实的大脑算法。
- **本模型对应**：另一路带独立噪声的眼位反馈，按几档设定延迟或全程缺失送达（见第三节）。

![伴随放电与本体感觉的时序、预测重映射](project/figures/bio_cd_proprio_remap.svg)

*图一乙 · 左：两路眼动信息的到达时间与内容，以及前向模型的补偿残差算例。右：预测重映射实验的三种条件。时间与幅度为示意。*

### （四）预测重映射：眼睛还没动，感受野先“搬家”

- **在哪里**：最早在 LIP 报道，之后在 FEF、上丘、V4、V3A 也有发现；早期视觉区的证据较弱或不一致。
- **做了什么**：先测某个神经元的感受野（RF），再让猴准备扫视，在“扫视后才会落进这个感受野”的位置，也就是未来感受野（FF），短暂闪光。部分神经元在眼睛还没动时就对 FF 处的闪光放电（图一乙右给了一个带角度的例子）[Duhamel、Colby 与 Goldberg，<!-- metric: project/artifacts/s4_supplementary.json#references.duhamel.metric_year -->1992<!-- /metric -->，*Science*](https://pubmed.ncbi.nlm.nih.gov/1553535/)。
- **怎么排除其他解释**：闪光在扫视前就熄灭，所以不是“扫后看到了新刺激”；部分细胞对已经消失的刺激留下的记忆痕迹也会响应。
- **依赖什么**：MD 失活会减弱 FEF 的部分重映射，说明它至少部分依赖伴随放电。
- **争议**：感受野是整块前移，还是在扫视前向扫视目标汇聚（Zirnsak 等，<!-- metric: project/artifacts/biology_reference.json#years.zirnsak -->2014<!-- /metric -->），或者只更新少数被注意目标的“位置指针”（Cavanagh 等，<!-- metric: project/artifacts/biology_reference.json#years.cavanagh -->2010<!-- /metric -->），目前没有定论，可能在不同脑区和任务中共存。
- **本模型对应**：用指令转角对整幅扫前图做确定性几何重投影。这是像素级的功能近似，不说明网络内部出现了感受野迁移。

### （五）增益场：位置不变，强弱随眼位变

- **在哪里**：后顶叶 <!-- metric: project/artifacts/biology_reference.json#areas.ppc_7a -->7<!-- /metric -->a 区与 LIP。
- **做了什么**：刺激始终落在视网膜同一位置，只改变眼睛朝向，神经元放电强度随之改变，而感受野中心不动，可近似写成 r(R, E) = f(R)·g(E)（图一丙 A）。
- **有什么用**：视网膜位置 R 和眼位 E 偏好各不相同的细胞群体，可以由下游解码出头部坐标 H = R + E。视网膜位置和眼位的不同组合可以对应同一个头部位置（图一丙 B）。训练网络做这种坐标变换，隐藏单元会自发出现类似增益场的响应 [Zipser 与 Andersen，<!-- metric: project/artifacts/s4_supplementary.json#references.zipser.metric_year -->1988<!-- /metric -->，*Nature*](https://www.cs.cmu.edu/afs/cs/academic/class/15883-f17/readings/zipser-1988.pdf)。
- **时间限制**：扫视后一段时间内 LIP 增益场并不可靠（量级见图一），猴却仍能准确完成空间更新，所以快速更新不完全依赖增益场（Xu、Karachi 与 Goldberg，<!-- metric: project/artifacts/biology_reference.json#years.xu_gain -->2012<!-- /metric -->）。
- **本模型对应**：眼位与指令作为标量提示，和视觉特征拼接后送入读出层。拼接不等于乘性增益，本实验也没有测隐藏单元的增益调制。

![增益场与空白效应](project/figures/bio_gain_suppression.svg)

*图一丙 · A、B：增益场与群体解码。C：连续呈现与扫后空白的时序对比。示意图，非实测数据。*

### （六）扫视抑制：转眼瞬间压低部分视觉通路

![视觉通路的解剖位置与扫视抑制](project/figures/bio_visual_pathway.svg)

*图一丁 · 左：从上往下看的脑，画出右半球接收的视觉通路，蓝为大细胞（M）通路，紫为小细胞（P）通路。右：外侧膝状体六层与 V1 输入层的分层放大，以及扫视附近亮度条纹与颜色条纹的敏感度变化。示意图，非精确解剖，非实测数据。*

- **哪条通路**：主要是**大细胞（M）通路**：视网膜伞状节细胞 → 外侧膝状体第 <!-- metric: project/artifacts/biology_reference.json#areas.lgn_m_first -->1<!-- /metric -->–<!-- metric: project/artifacts/biology_reference.json#areas.lgn_m_last -->2<!-- /metric --> 层 → V1 第 <!-- metric: project/artifacts/biology_reference.json#areas.v1_layer4 -->4<!-- /metric -->Cα 层 → MT/MST，对亮度、快速变化和低空间频率（粗轮廓）敏感。**小细胞（P）通路**（侏儒节细胞 → 外侧膝状体第 <!-- metric: project/artifacts/biology_reference.json#areas.lgn_p_first -->3<!-- /metric -->–<!-- metric: project/artifacts/biology_reference.json#areas.lgn_p_last -->6<!-- /metric --> 层 → V1 第 <!-- metric: project/artifacts/biology_reference.json#areas.v1_layer4 -->4<!-- /metric -->Cβ 层 → V2/V4）受影响较弱。皮层里两路广泛交互，不能与背侧、腹侧通路简单等同。
- **怎么证明**：人在扫视附近检测低空间频率亮度条纹的能力明显下降，等亮度红绿条纹却几乎不受影响，这是 M 通路选择性抑制的间接心理物理证据 [Burr、Morrone 与 Ross，<!-- metric: project/artifacts/s4_supplementary.json#references.burr.metric_year -->1994<!-- /metric -->，*Nature*](https://win.pisavisionlab.org/downloads/nature_1994.pdf)。在猕猴微扫视实验中，上丘深层视觉运动神经元也表现出依赖空间频率的抑制（Chen 与 Hafed，<!-- metric: project/artifacts/biology_reference.json#years.chen_hafed -->2017<!-- /metric -->）。
- **机制不止一种**：运动相关信号的视网膜外调控、扫前扫后清晰画面造成的视觉掩蔽，以及视网膜自身对快速图像变化的抑制（Idrees 等，<!-- metric: project/artifacts/biology_reference.json#years.idrees -->2020<!-- /metric -->）。抑制在扫视开始前就已出现，视觉也没有完全关闭。
- **本模型对应**：网络只读扫前和落稳两帧，中间不读图，相当于硬门控；渲染没有运动模糊，所以没有独立检验扫视抑制。

### （七）位移抑制与空白效应：默认“世界没动”

- **现象**：扫视途中把目标挪一点，人往往察觉不到；落稳后让目标先短暂消失再出现，位移辨别反而显著改善（图一丙 C）[Deubel、Schneider 与 Bridgeman，<!-- metric: project/artifacts/s4_supplementary.json#references.deubel.metric_year -->1996<!-- /metric -->，*Vision Research*](https://www.sciencedirect.com/science/article/pii/0042698995002030/pdf)。
- **一种解释**：视觉系统有很强的“世界稳定”先验，补偿后剩下的小残差被归给自己的眼动；空白打断物体连续性，促使系统认真比对预期位置。用信号检测论的话说，这更像决策标准 c 偏向“静止”，不一定是辨别力 d′ 下降。
- **证据层级**：目前只有行为证据，完整因果通路尚未确定，也不能断言改善只来自伴随放电。
- **本模型对应**：动静二分类任务本身；稳定性先验和空白效应都没有建模。

---

## 二、神经网络设计

为直接检验“提前提供的伴随放电转角在本体反馈延迟窗口中究竟起多大作用”，我们为虚拟眼睛构建了一套轻量、透明、可做严格消融对照的判别网络 [网络源码](project/src/e2_model.py)。其核心思路非常直观：**先把扫视前后的画面按两种不同的眼动估计（本体眼位 vs 伴随放电指令）分别对齐，再让卷积网络与残差统计共同观察“对齐后还剩下什么局部变化”**。

![跨扫视运动判别网络架构与双模型对照](project/figures/network_architecture.svg)

*图二 · 网络架构与消融对照总图：左侧输入两帧原生高清图像与眼动信号，中间完成三路几何差分与并行特征编码，右侧经融合与三层多层感知机在共同阈值下输出目标运动判决。*

### 网络怎么工作

- **输入**：扫视前一帧、刚落稳一帧，共两张清晰图像；外加眼动信息，包括扫前眼位、当前读到的眼位、伴随放电指令，以及“这一档是否配置了眼位反馈”和“现在是早期还是晚期读出”两个标记。
- **先对齐，再找差别**：分别用三种方式比较两张图。一是直接相减，不做任何补偿；二是按眼位反馈算出眼睛转了多少，把扫前图转到扫后视角再相减；三是按伴随放电指令做同样的对齐再相减。新露出的视野边缘不参与比较。如果某一路对齐得准，背景就会基本抵消，剩下的差别主要来自真的动了的物体。
- **看差别**：卷积网络看两张原图和三张差别图，另一个分支统计画面中央差别最大的那些像素，眼动信息单独作为一组提示。
- **做判断**：三组特征拼在一起，经过一个小的全连接网络，输出“目标动了”的概率。
- **对照怎么做**：CD+ 和 CD− 的结构、训练设置和随机种子完全一样，唯一区别是 CD− 在训练和测试中都拿不到指令（置零）。所以比较的是“有和没有伴随放电通路的两套独立训练系统”，而不是把同一个网络临时断线。

每层的通道数、卷积核、池化方式、优化器和训练轮数见文末[附录：网络参数](#附录网络参数)。

---

## 三、实验设计

为了让检验聚焦于“伴随放电能否在本体眼位反馈空档期稳定分辨物体真实运动”，实验在受控三维环境中构建了严格配对的虚拟眼睛试次与延迟时间轴 [场景渲染](project/src/render_dataset.py) · [试次协议](project/src/e2_data.py) · [冻结参数](project/artifacts/VIS-06_prereg.json)。

![实验设计总览：虚拟眼睛配对试次与眼位反馈时间轴](project/figures/experiment_design.svg)

*图三 · 实验设计总图：左图为程序生成三维房间内虚拟眼睛的视角偏转与“动/静”严格配对构造；右图为单试次时间轴上五档本体反馈延迟在早/晚期读出时的到达进度。*

### 虚拟眼睛与三维房间

虚拟眼睛是一台只转动、不平移的针孔相机，放在程序生成的三维房间里。墙面带随机底色和周期纹理，两侧摆着静止背景球，正前方悬挂红色目标球；目标移动时沿垂直于视线的平面位移。干扰测试集另在侧方加一个蓝色干扰球。每次扫视的起点和幅度、方向都随机。具体参数见[附录：实验参数](#附录实验参数)。

### 单次试验的时间轴与眼位反馈延迟

实验按固定帧率记录一次扫视前后的画面。指令副本在扫视前就可用；网络读扫前一帧和落稳帧；扫视与物体运动由同一条平滑曲线驱动。我们在两个时点读出判断：**早期读出**在落稳后不久，这时较长延迟档的眼位反馈还没到或仍滞后；**晚期读出**在所有有限延迟反馈都已到达之后。图三右侧画出了各延迟档在两个读出时点的到达进度；逐帧时点与数值见[附录：实验参数](#附录实验参数)。

### 配对试次、独立噪声与压力测试

- **因子网格与配对真值**：每个房间内交叉组合多档转角噪声与多档目标位移，每格成对渲染“目标移动”与“目标静止”两条试次。同一对内房间几何、扫前帧、扫视转角及两路信号误差逐项一致，唯一差别是红球是否位移，杜绝网络通过背景或眼动偷看答案。取值见[附录：实验参数](#附录实验参数)。
- **为何指令噪声与眼位噪声必须独立采样**：如果指令与眼位共享同一误差，在反馈完整到达时“扫后减扫前眼位”就能精确反推出本被置零的指令，令对照组失效。将两路高斯噪声相互独立采样并引入延迟，才能在早期反馈空档期真正分离出伴随放电的贡献。
- **房间隔离划分与冻结检验**：训练、开发、两个留出集的房间指纹两两无交集。开发集前一半房间用 **CD+** 确定最大平衡正确率的共同阈值，并同时用于两套模型；后一半检验训练是否有效。留出集在全部设置冻结后只开启评估一次 [阈值冻结](project/artifacts/selection_freeze.json) · [开启锁](project/artifacts/holdout_opened.json) · [完成记录](project/artifacts/holdout_completed.json)。
- **主检验与压力测试逻辑**：确认性主检验采用双重差分交互效应 `[(CD+ − CD−)缺失 − (CD+ − CD−)即时]`，先扣除即时反馈下两模型的一般性差异，再按房间配对重采样（种子等权）计算 d′ 的置信区间 [统计实现](project/src/score_cache.py)。干扰留出集另测未见目标形状、仅蓝球移动的干扰，以及目标静止时的小幅微跳。

---

## 四、核心实验结果

以下按科学问题分层呈现冻结留出集结果，明确区分**确认性主检验**、**预设辅助分析**与**探索性压力测试** [冻结主结果](project/artifacts/main_test.json) · [派生指标](project/artifacts/derived_readout_metrics.json)。

### 确认性主发现：眼位缺失时，伴随放电带来显著辨别增益

在早期读出时，“眼位缺失时伴随放电带来的收益”明显大于“眼位即时到达时的收益”，置信区间远离零点，三个独立训练种子方向一致，**确认性主检验通过**。数值见下表与图四。

| 检验 | 交互效应 d′ | <!-- metric: project/artifacts/s4_supplementary.json#method.metric_ci_level -->95%<!-- /metric --> 置信区间 |
| --- | ---: | ---: |
| 早期读出，三种子等权（确认性主检验） | <!-- metric: project/artifacts/main_test.json#confirmatory.metric_dprime_interaction.metric_value -->+2.0608<!-- /metric --> | [<!-- metric: project/artifacts/main_test.json#confirmatory.metric_dprime_interaction.metric_ci95.0 -->1.7576<!-- /metric -->, <!-- metric: project/artifacts/main_test.json#confirmatory.metric_dprime_interaction.metric_ci95.1 -->2.4560<!-- /metric -->] |
| 种子 <!-- metric: project/artifacts/VIS-06_prereg.json#train_seeds.0 -->0<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#confirmatory.per_seed.0.metric_value -->+2.205<!-- /metric --> | 见图四 |
| 种子 <!-- metric: project/artifacts/VIS-06_prereg.json#train_seeds.1 -->1<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#confirmatory.per_seed.1.metric_value -->+2.157<!-- /metric --> | 见图四 |
| 种子 <!-- metric: project/artifacts/VIS-06_prereg.json#train_seeds.2 -->2<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#confirmatory.per_seed.2.metric_value -->+1.821<!-- /metric --> | 见图四 |
| 晚期读出，全程缺失（预设辅助） | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.interactions.late.-1.metric_dprime_interaction.metric_value -->+2.019<!-- /metric --> | — |

![主检验等权汇总和各种子估计及房间配对置信区间](project/figures/vis06_primary.png)

*图四 · 确认性主检验森林图：展示早期读出下“缺失减即时反馈”的 CD+ 减 CD− 辨别力交互增益，横线为按房间配对重采样置信区间。*

### 早期读出与晚期读出对比（预设辅助）

把早期读出与晚期读出并排对比，伴随放电的作用一目了然：

![核心发现：眼位反馈未到或滞后时靠伴随放电保持稳健，晚期读出时对照组已恢复](project/figures/results_early_late_recovery.svg)

*图五 · 早/晚期读出对照：左图显示早期读出时，长延迟档的眼位反馈未到或仍滞后，CD− 跌至瞎猜水平，CD+ 保持高正确率；右图显示到晚期读出时，有限延迟档的反馈已经到达，CD− 在这些档已恢复，只有全程缺失档仍停在瞎猜水平。*

- **早期读出**：眼位即时到达时，**CD−** 还能靠已到达的眼位判得不错。眼位一旦滞后或缺失，**CD−** 就跌到瞎猜水平，在最长延迟档和缺失档甚至把全部试次判为“静止”。这不只是阈值偏高：不依赖阈值的 AUC 也接近随机水平，说明缺少对齐线索时，真实位移已被转眼造成的整体平移淹没。同期 **CD+** 在各档都保持高正确率和高 AUC。
- **晚期读出**：有限延迟的眼位到达后，**CD−** 恢复到与即时反馈相当的水平；只有全程缺失档仍停在瞎猜水平，**CD+** 依旧稳定。逐档的正确率、命中率、误报率、d′ 与 AUC 见[附录：分延迟详细结果](#附录分延迟详细结果)。
- **注意**：早、晚读出是两次独立推理，各用自己冻结的阈值，所以本实验不能确定恢复发生在哪一帧，也不能把同档早晚的微小差异当成同一工作点上的提升。

### 边界检验：蓝球干扰、未见形状与静止微跳

除了模型擅长什么，也要看它在哪里会出错。干扰留出集测了三项边界：

![边界与局限检验：跨形状泛化稳健、微跳零误报，但移动蓝球干扰会诱发高误报](project/figures/results_stress_tests.svg)

*图六 · 边界与局限测试：左图展示仅蓝球移动干扰下的误报率，当前网络有时会把干扰物的运动当成目标在动；右图展示在眼位缺失下对未见立方体与八面体形状的泛化能力，以及孤立静止微跳的零误报表现。*

- **移动蓝球陷阱（预设辅助）**：红色目标静止、只有旁边蓝球在动时，**CD+** 误报明显，即时反馈时最高。这说明**当前网络有时会把干扰物的运动判成目标移动**。一种可能的原因是输入里没有目标掩码或注意门控，但本实验没有单独检验。**CD−** 在长延迟档误报为零，只是因为它无反馈时一律判“静止”，并不代表它学会了忽略蓝球。
- **未见目标形状（探索性）**：训练时只见过球体，但在早期读出、眼位缺失时，**CD+** 对立方体和正八面体的判别能力与球体接近。CNN、残差统计和眼动提示各贡献多少，本实验没有单独测量。
- **孤立静止微跳（探索性）**：只有小幅微跳、没有蓝球干扰时，两套模型都没有误报。这个结论只限于无干扰的孤立微跳。

各项数值见[附录：边界检验数值](#附录边界检验数值)。本实验协议此前经历过两轮迭代，过程见[附录：方法演进](#附录方法演进)。

### 归因分析：转角、几何、学习各贡献多少（探索性，前代低分辨率模型）

上面的“CD+ 对 CD−”只能说明指令**整体**有用：置零时，指令进入网络的三条路径（重投影残差图进入 CNN、同一残差的中央 Top-K 统计进入 MLP、角度标量进入 MLP）同时被拿掉，无法区分功劳在“几何对齐”还是在“学习”。为此，我们在**第二代低分辨率模型**上补做了一组不训练的对照：在一批新房间上，眼位反馈缺失、早期读出，把几种方法放在同一批试次上逐条比较；阈值和超参数只在另一组开发房间上确定。设置与补充表见[附录：前代模型归因补充](#附录前代模型归因补充)。

**以下数字均来自前代模型，不是本报告的高清模型，按高清模型重跑留作后续工作。**

![前代低分辨率模型的归因分析](project/figures/prior_gen_attribution.svg)

*图七 · 前代模型归因分析：左为同一批试次上的“功劳阶梯”，右为不同压力场景下各方法的 AUC。探索性结果。*

| 方法 | 有无学习 | AUC | d′ |
| --- | --- | ---: | ---: |
| 直接帧差 | 无 | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.raw.auc -->0.4911<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.raw.dprime -->-0.03<!-- /metric --> |
| 带噪指令几何对齐（中央 Top-K 残差） | 无 | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.command_geometry.auc -->0.7980<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.command_geometry.dprime -->1.65<!-- /metric --> |
| 冻结网络（同一条带噪指令） | 有 | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.network_command.auc -->0.9607<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.network_command.dprime -->2.52<!-- /metric --> |
| 画面估计转角几何对齐（不用指令） | 无 | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.visual_geometry.auc -->0.9973<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.visual_geometry.dprime -->3.88<!-- /metric --> |
| 真值转角几何对齐（理想上限） | 无 | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.oracle_geometry.auc -->0.9976<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.oracle_geometry.dprime -->4.07<!-- /metric --> |
| 冻结网络（输入换成画面估计转角） | 有 | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.network_visual.auc -->0.999995<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#ladder.network_visual.dprime -->5.61<!-- /metric --> |

- **几何对齐是主力**：不做补偿时接近瞎猜，用带噪指令对齐后就明显可分。
- **学习确有增量**：同一条带噪指令交给网络，比只做几何对齐明显更好，区间不含零。网络内部本来就含有“指令对齐后取 Top-K”这一路特征，所以这个差值是在几何分数之上**额外**学到的部分。
- **网络没学会自己估转角**：只用前后两帧的上下背景带做转角网格搜索（不读标签、指令或眼位），估出的转角比带噪指令还准，几何对齐的效果也超过网络。把这个更准的转角交给同一个冻结网络，不重训就接近满分，静止误报几乎降到零。

**按指令噪声分档（AUC）**：指令越不准，网络与画面估计的差距越大（分档数值见附录）。

**压力测试：两种转角来源各有失效场景（图七右）**

- **指令不怕的场景**：大转角、无纹理墙面、背景里有其他东西在动。画面估计在这些场景会估错转角，指令不受影响。
- **画面更准的场景**：纹理丰富、只有转动的常规场景。
- **混合方案**：用指令定搜索中心，只在其附近一小圈内用画面微调；画面匹配不够尖锐或残差过大时退回指令。这与生物上“伴随放电先给预期、视觉再修正”的分工相似，但只是工程类比。
- **必须说明的限制**：混合方案的兜底规则是在看过同批评测结果后调整的，分数偏乐观；固定阈值下，无纹理墙面、背景运动和小平移场景的静止误报仍偏高（见附录）。“背景运动”一行打分时用的是去掉干扰物的干净图，用于隔离背景运动对转角估计的影响，检测器对未遮罩运动的抗干扰能力仍有待检验。相机明显平移时，所有“只考虑转动”的方法都会失效。

---

## 五、生物学贴合度与结论边界

最后，用一张克制的边界表区分**本项目直接验证了什么**与**哪些生物神经机制尚未触及**：

| 生物学机制 | 本系统的工程借鉴 | 本实验直接测到的证据与未测边界 |
| --- | --- | --- |
| 伴随放电（CD） | 提前提供带独立噪声的扫视转角副本，用于扫前画面对齐与读出提示 | **已测**：隔离三维房间中，在本体反馈缺失或延迟的早期窗口内，提前提供转角显著提升运动辨别力（<!-- metric: project/artifacts/main_test.json#confirmatory.metric_dprime_interaction.metric_value -->+2.0608<!-- /metric --> d′），且晚期反馈到达后对照组可恢复。<br>**未测**：未模拟真实神经通路或由运动回路自发生成指令副本。 |
| 预测重映射 | 以 CD 转角驱动确定性相机重投影，预先补偿自身视角平移 | **已测**：带指令重投影通路的端到端运动判别行为表现。<br>**未测**：未记录扫视前的神经元感受野迁移或网络内部空间表征重排。 |
| 增益场 | 将视觉特征、残差统计与眼位/指令提示联合送入 MLP 读出 | **已测**：不同本体眼位反馈延迟与早/晚读出时刻下的行为对照。<br>**未测**：未测量同一视网膜刺激在不同眼位下对内部隐藏单元的乘性增益调制。 |
| 扫视抑制 | 判别器仅读取扫前与落稳清晰帧，避开扫视执行过程 | **已测**：两帧取样规则下的运动判别基线。<br>**未测**：未模拟动态运动模糊或测量不同空间频率刺激在扫视前后的选择性可见度下降。 |
| 眼位本体感觉 | 另一路带独立噪声、按设定帧数延迟或全程缺失的眼位反馈 | **已测**：反馈延迟越长、早期读出时 CD− 越接近瞎猜；反馈到达后可恢复。<br>**未测**：延迟档是实验设定值，不对应任何物种的实测传导时间；未建外周感受器或可靠性加权融合。 |
| 位移抑制与空白效应 | 动静二分类任务 | **已测**：无。<br>**未测**：未建“世界稳定”先验，未做扫后空白条件，无法与人类行为对照。 |

**总结**：在受控虚拟眼睛实验中，本模型验证了“**在本体眼位反馈尚未到达或仍然滞后的早期窗口内，提前传入的伴随放电转角能够大幅稳住跨扫视真实运动判别**”这一功能；同时，蓝球干扰下的高误报提示了下一步方向：把“消除自身眼动位移”与“选择目标、排除干扰物”结合起来，才更接近生物视觉在复杂动态场景中的跨扫视稳定能力。

前代模型的归因分析给这个结论加了一个前提：**伴随放电的价值取决于有没有更准的转角来源。**在纹理丰富、只有转动的场景里，单靠前后两帧的背景就能把转角估得比带噪指令更准；而在大转角、无纹理或背景有其他运动时，指令更可靠。两者互补，更接近“副本先给预期、视觉再修正”的分工。这部分结果尚未在高清模型上复核。

## 参考文献

- Deubel, H., Schneider, W. X., & Bridgeman, B. (<!-- metric: project/artifacts/s4_supplementary.json#references.deubel.metric_year -->1996<!-- /metric -->). Postsaccadic target blanking prevents saccadic suppression of image displacement. *Vision Research*. [DOI](https://doi.org/10.1016/0042-6989%2895%2900203-0)
- Sommer, M. A., & Wurtz, R. H. (<!-- metric: project/artifacts/s4_supplementary.json#references.sommer_science.metric_year -->2002<!-- /metric -->). A pathway in primate brain for internal monitoring of movements. *Science*. [DOI](https://doi.org/10.1126/science.1069590)
- Sommer, M. A., & Wurtz, R. H. (<!-- metric: project/artifacts/s4_supplementary.json#references.sommer_nature.metric_year -->2006<!-- /metric -->). Influence of the thalamus on spatial visual processing in frontal cortex. *Nature*. [DOI](https://doi.org/10.1038/nature05279)
- Burr, D. C., Morrone, M. C., & Ross, J. (<!-- metric: project/artifacts/s4_supplementary.json#references.burr.metric_year -->1994<!-- /metric -->). Selective suppression of the magnocellular visual pathway during saccadic eye movements. *Nature*. [DOI](https://doi.org/10.1038/371511a0)
- Duhamel, J. R., Colby, C. L., & Goldberg, M. E. (<!-- metric: project/artifacts/s4_supplementary.json#references.duhamel.metric_year -->1992<!-- /metric -->). The updating of the representation of visual space in parietal cortex by intended eye movements. *Science*. [DOI](https://doi.org/10.1126/science.1553535)
- Zipser, D., & Andersen, R. A. (<!-- metric: project/artifacts/s4_supplementary.json#references.zipser.metric_year -->1988<!-- /metric -->). A back-propagation programmed network that simulates response properties of a subset of posterior parietal neurons. *Nature*. [DOI](https://doi.org/10.1038/331679a0)
- Xu, B. Y., Karachi, C., & Goldberg, M. E. (<!-- metric: project/artifacts/design_constants.json#references.xu.metric_year -->2012<!-- /metric -->). The postsaccadic unreliability of gain fields renders it unlikely that the motor system can use them to calculate target position in space. *Neuron*. [DOI](https://doi.org/10.1016/j.neuron.2012.10.034)
- Wang, X., Zhang, M., Cohen, I. S., & Goldberg, M. E. (<!-- metric: project/artifacts/biology_reference.json#years.wang -->2007<!-- /metric -->). The proprioceptive representation of eye position in monkey primary somatosensory cortex. *Nature Neuroscience*. [DOI](https://doi.org/10.1038/nn1878)
- Xu, Y., Wang, X., Peck, C., & Goldberg, M. E. (<!-- metric: project/artifacts/biology_reference.json#years.xu_prop -->2011<!-- /metric -->). The time course of the tonic oculomotor proprioceptive signal in area <!-- metric: project/artifacts/biology_reference.json#areas.s1_3a -->3<!-- /metric -->a of somatosensory cortex. *Journal of Neurophysiology*. [DOI](https://doi.org/10.1152/jn.00668.2010)
- Cavanagh, P., Hunt, A. R., Afraz, A., & Rolfs, M. (<!-- metric: project/artifacts/biology_reference.json#years.cavanagh -->2010<!-- /metric -->). Visual stability based on remapping of attention pointers. *Trends in Cognitive Sciences*.
- Zirnsak, M., Steinmetz, N. A., Noudoost, B., Xu, K. Z., & Moore, T. (<!-- metric: project/artifacts/biology_reference.json#years.zirnsak -->2014<!-- /metric -->). Visual space is compressed in prefrontal cortex before eye movements. *Nature*. [DOI](https://doi.org/10.1038/nature13149)
- Chen, C.-Y., & Hafed, Z. M. (<!-- metric: project/artifacts/biology_reference.json#years.chen_hafed -->2017<!-- /metric -->). A neural locus for spatial-frequency specific saccadic suppression in visual-motor neurons of the primate superior colliculus. *Journal of Neurophysiology*. [DOI](https://doi.org/10.1152/jn.00911.2016)
- Idrees, S., Baumann, M. P., Franke, F., Münch, T. A., & Hafed, Z. M. (<!-- metric: project/artifacts/biology_reference.json#years.idrees -->2020<!-- /metric -->). Perceptual saccadic suppression starts in the retina. *Nature Communications*. [DOI](https://doi.org/10.1038/s41467-020-15890-w)

---

## 附录：网络参数

以下是第二节“网络怎么工作”的完整参数 [网络源码](project/src/e2_model.py)。

- **原始输入与归一化**：网络接收虚拟眼睛拍摄的 <!-- metric: project/artifacts/design_constants.json#network.input_frames_count -->2<!-- /metric --> 帧 <!-- metric: project/artifacts/VIS-06_prereg.json#dimensions.0 -->512<!-- /metric --> × <!-- metric: project/artifacts/VIS-06_prereg.json#dimensions.1 -->384<!-- /metric --> 原生 RGB 图像（扫前帧 t = <!-- metric: project/artifacts/VIS-06_prereg.json#inputs.0 -->-1<!-- /metric --> 与落稳帧 t = <!-- metric: project/artifacts/VIS-06_prereg.json#inputs.1 -->5<!-- /metric -->，像素值除以 <!-- metric: project/artifacts/design_constants.json#network.pixel_norm_divisor -->255<!-- /metric -->），以及扫前眼位、当前读出时刻的眼位读数、伴随放电转角指令（均为水平偏航 yaw 与俯仰 pitch 二维角，单位度）、“是否配置了眼位反馈”标志（有限延迟档为真，全程缺失档为假；只要该档配置了反馈，即使读出时刻反馈尚未更新，标志也为真）和读出时刻编码（区分早期与晚期读出）。早、晚读出使用同一对清晰图像，分别独立前向一次。
- **几何重投影与三路差分**：根据针孔相机光线投影，对落稳帧的每个像素反求它在扫前帧中的对应坐标并做双线性采样（重投影），并乘以有效视野掩码——把扫视后新露出的视野边缘残差置零，避免新背景被误当作运动物体。由此并行得到 <!-- metric: project/artifacts/design_constants.json#network.residual_branches -->3<!-- /metric --> 路差分图：
  - **通路 A（原始帧差）**：落稳帧直接减去扫前帧，保留未补偿的原始变化作基准参照；
  - **通路 B（眼位重投影残差）**：用当前读出时刻到达的本体眼位把扫前图对齐到扫后视角，再与落稳图求差；本体反馈未到达时，该路对齐不充分；
  - **通路 C（指令重投影残差）**：用“扫前眼位 + 伴随放电指令”把扫前图预先对齐到目标视角，再与落稳图求差；**CD+** 借此在反馈空档期抵消背景平移，而 **CD−** 因指令置零退化为近似恒等映射。
- **并行视觉特征提取与眼动线索**：
  - **三层卷积主干（CNN）**：将两帧原图与三路差分拼接成 <!-- metric: project/artifacts/design_constants.json#network.concat_channels -->15<!-- /metric --> 通道输入，依次经过三层步幅为 <!-- metric: project/artifacts/design_constants.json#network.conv1_stride -->2<!-- /metric --> 的卷积（<!-- metric: project/artifacts/design_constants.json#network.conv1_in -->15<!-- /metric --> → <!-- metric: project/artifacts/design_constants.json#network.conv1_out -->16<!-- /metric -->，核 <!-- metric: project/artifacts/design_constants.json#network.conv1_kernel -->5<!-- /metric --> × <!-- metric: project/artifacts/design_constants.json#network.conv1_kernel -->5<!-- /metric -->；<!-- metric: project/artifacts/design_constants.json#network.conv2_in -->16<!-- /metric --> → <!-- metric: project/artifacts/design_constants.json#network.conv2_out -->24<!-- /metric -->，核 <!-- metric: project/artifacts/design_constants.json#network.conv2_kernel -->3<!-- /metric --> × <!-- metric: project/artifacts/design_constants.json#network.conv2_kernel -->3<!-- /metric -->；<!-- metric: project/artifacts/design_constants.json#network.conv3_in -->24<!-- /metric --> → <!-- metric: project/artifacts/design_constants.json#network.conv3_out -->32<!-- /metric -->，核 <!-- metric: project/artifacts/design_constants.json#network.conv3_kernel -->3<!-- /metric --> × <!-- metric: project/artifacts/design_constants.json#network.conv3_kernel -->3<!-- /metric -->，每层后接 SiLU 激活），在 <!-- metric: project/artifacts/design_constants.json#network.conv3_h -->48<!-- /metric --> × <!-- metric: project/artifacts/design_constants.json#network.conv3_w -->64<!-- /metric --> 特征图上拼接全局均值池化与全局最大池化，输出 <!-- metric: project/artifacts/design_constants.json#network.cnn_pool_dim -->64<!-- /metric --> 维视觉表征；
  - **中央视野残差能量统计**：对三路残差图每侧裁去八分之一边沿（上下各 <!-- metric: project/artifacts/design_constants.json#network.central_crop_y_px -->48<!-- /metric --> 像素、左右各 <!-- metric: project/artifacts/design_constants.json#network.central_crop_x_px -->64<!-- /metric --> 像素，保留中央 <!-- metric: project/artifacts/design_constants.json#network.central_h_px -->288<!-- /metric --> × <!-- metric: project/artifacts/design_constants.json#network.central_w_px -->384<!-- /metric -->），计算每像素三通道绝对残差均值，分别取能量最大的前 <!-- metric: project/artifacts/design_constants.json#network.topk_counts.0 -->256<!-- /metric -->、<!-- metric: project/artifacts/design_constants.json#network.topk_counts.1 -->768<!-- /metric -->、<!-- metric: project/artifacts/design_constants.json#network.topk_counts.2 -->1600<!-- /metric -->、<!-- metric: project/artifacts/design_constants.json#network.topk_counts.3 -->3200<!-- /metric -->、<!-- metric: project/artifacts/design_constants.json#network.topk_counts.4 -->6400<!-- /metric --> 个像素均值并乘以缩放系数 <!-- metric: project/artifacts/design_constants.json#network.energy_scale -->4<!-- /metric -->，汇总为 <!-- metric: project/artifacts/design_constants.json#network.energy_dim -->15<!-- /metric --> 维局部残差峰特征；
  - **眼动与时间提示**：相对眼位差与转角指令分别除以 <!-- metric: project/artifacts/design_constants.json#network.angle_norm_divisor_deg -->20<!-- /metric -->，连同反馈配置标志与读出时刻编码构成 <!-- metric: project/artifacts/design_constants.json#network.hint_dim -->6<!-- /metric --> 维标量线索，不写硬编码切换规则，由读出层自主学习加权。
- **融合读出与双模型严格对照**：将上述三路特征拼接为 <!-- metric: project/artifacts/design_constants.json#network.fusion_dim -->85<!-- /metric --> 维向量，送入三层全连接读出头（<!-- metric: project/artifacts/design_constants.json#network.fusion_dim -->85<!-- /metric --> → <!-- metric: project/artifacts/design_constants.json#network.mlp_hidden1 -->64<!-- /metric --> → <!-- metric: project/artifacts/design_constants.json#network.mlp_hidden2 -->32<!-- /metric --> → <!-- metric: project/artifacts/design_constants.json#network.mlp_out -->1<!-- /metric -->，隐藏层 SiLU），推理时经 Sigmoid 输出目标运动分数。**CD+**（完整网络）与 **CD−**（指令置零对照）使用完全相同的架构、优化器（AdamW，学习率 <!-- metric: project/artifacts/VIS-06_prereg.json#adamw.lr -->0.0018<!-- /metric -->，权重衰减 <!-- metric: project/artifacts/VIS-06_prereg.json#adamw.weight_decay -->0.0005<!-- /metric -->）、批大小（<!-- metric: project/artifacts/VIS-06_prereg.json#batch_size -->96<!-- /metric -->）、训练轮数（<!-- metric: project/artifacts/VIS-06_prereg.json#epochs -->16<!-- /metric -->）和 <!-- metric: project/artifacts/design_constants.json#protocol_grid.train_seeds_count -->3<!-- /metric --> 个随机种子（<!-- metric: project/artifacts/VIS-06_prereg.json#train_seeds.0 -->0<!-- /metric -->、<!-- metric: project/artifacts/VIS-06_prereg.json#train_seeds.1 -->1<!-- /metric -->、<!-- metric: project/artifacts/VIS-06_prereg.json#train_seeds.2 -->2<!-- /metric -->），各自独立训练。**CD−** 在训练与测试全程均把指令向量置零，因此本实验比较的是“有/无伴随放电通路的两套独立训练系统”，而非对同一权重临时断线。

## 附录：实验参数

**表甲 · 相机、场景与扫视参数**

| 项目 | 取值 |
| --- | --- |
| 相机位置 | (<!-- metric: project/artifacts/design_constants.json#camera.eye_position_m.0 -->0<!-- /metric -->, <!-- metric: project/artifacts/design_constants.json#camera.eye_position_m.1 -->1.5<!-- /metric -->, <!-- metric: project/artifacts/design_constants.json#camera.eye_position_m.2 -->0<!-- /metric -->) m |
| 水平视场 | <!-- metric: project/artifacts/design_constants.json#camera.horizontal_fov_deg -->64<!-- /metric -->° |
| 分辨率 | <!-- metric: project/artifacts/VIS-06_prereg.json#dimensions.0 -->512<!-- /metric --> × <!-- metric: project/artifacts/VIS-06_prereg.json#dimensions.1 -->384<!-- /metric --> |
| 房间横向范围 | <!-- metric: project/artifacts/design_constants.json#scene.room_x_min_m -->-4.8<!-- /metric --> 至 <!-- metric: project/artifacts/design_constants.json#scene.room_x_max_m -->4.8<!-- /metric --> m |
| 房间高度 | <!-- metric: project/artifacts/design_constants.json#scene.room_y_max_range_m.0 -->2.8<!-- /metric -->–<!-- metric: project/artifacts/design_constants.json#scene.room_y_max_range_m.1 -->3.8<!-- /metric --> m |
| 房间最远纵深 | <!-- metric: project/artifacts/design_constants.json#scene.room_z_max_range_m.0 -->5.7<!-- /metric -->–<!-- metric: project/artifacts/design_constants.json#scene.room_z_max_range_m.1 -->8.5<!-- /metric --> m |
| 静止背景球 | 左右各 <!-- metric: project/artifacts/design_constants.json#scene.static_spheres_per_side -->4<!-- /metric --> 个，共 <!-- metric: project/artifacts/design_constants.json#scene.static_spheres_total -->8<!-- /metric --> 个，半径 <!-- metric: project/artifacts/design_constants.json#scene.static_sphere_radius_range_m.0 -->0.17<!-- /metric -->–<!-- metric: project/artifacts/design_constants.json#scene.static_sphere_radius_range_m.1 -->0.43<!-- /metric --> m |
| 红色目标球半径 | <!-- metric: project/artifacts/design_constants.json#scene.target_sphere_radius_m -->0.25<!-- /metric --> m |
| 蓝色干扰球半径 | <!-- metric: project/artifacts/design_constants.json#scene.distractor_sphere_radius_m -->0.21<!-- /metric --> m |
| 起始视线范围 | 偏航 ±<!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.start_yaw_abs_max_deg -->4<!-- /metric -->°，俯仰 ±<!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.start_pitch_abs_max_deg -->2<!-- /metric -->° |
| 单次扫视幅度 | 水平 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.turn_yaw_range_deg.0 -->8<!-- /metric -->–<!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.turn_yaw_range_deg.1 -->14<!-- /metric -->°，俯仰 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.turn_pitch_range_deg.0 -->2<!-- /metric -->–<!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.turn_pitch_range_deg.1 -->3.5<!-- /metric -->°，方向独立随机 |

**表乙 · 单次试验的关键时点**

| 时点 | 帧号 t | 说明 |
| --- | ---: | --- |
| 记录范围 | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.t_start -->-3<!-- /metric --> 至 <!-- metric: project/artifacts/VIS-06_prereg.json#readouts.late -->24<!-- /metric --> | 每秒 <!-- metric: project/artifacts/VIS-06_prereg.json#fps -->60<!-- /metric --> 帧，每帧约 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.ms_per_frame -->16.67<!-- /metric --> ms，共 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.total_span_ms -->450<!-- /metric --> ms |
| 指令副本可用 | <!-- metric: project/artifacts/VIS-06_prereg.json#cue_available -->-2<!-- /metric --> | 扫视开始之前 |
| 扫前帧 | <!-- metric: project/artifacts/VIS-06_prereg.json#inputs.0 -->-1<!-- /metric --> | 网络读取的第一张图 |
| 落稳 | <!-- metric: project/artifacts/VIS-06_prereg.json#landing -->5<!-- /metric --> | 扫视历时 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.pre_to_landing_ms -->100<!-- /metric --> ms；网络读取的第二张图 |
| 早期读出 | <!-- metric: project/artifacts/VIS-06_prereg.json#readouts.early -->7<!-- /metric --> | 含落稳帧计第 <!-- metric: project/artifacts/s4_supplementary.json#method.metric_early_frame_from_landing_inclusive -->3<!-- /metric --> 帧，落稳后约 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.t_early_after_landing_ms -->33.3<!-- /metric --> ms |
| 晚期读出 | <!-- metric: project/artifacts/VIS-06_prereg.json#readouts.late -->24<!-- /metric --> | 落稳后约 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.t_late_after_landing_ms -->316.7<!-- /metric --> ms |

| 本体反馈延迟档 | 名义延迟时长 | 早期读出（t = <!-- metric: project/artifacts/VIS-06_prereg.json#readouts.early -->7<!-- /metric -->）到达进度 | 晚期读出（t = <!-- metric: project/artifacts/VIS-06_prereg.json#readouts.late -->24<!-- /metric -->）到达进度 |
| --- | ---: | ---: | ---: |
| <!-- metric: project/artifacts/VIS-06_prereg.json#delays.0 -->0<!-- /metric --> 帧（即时） | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.0.shift_ms -->0<!-- /metric --> ms | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.0.early_t7_fraction -->100.0%<!-- /metric --> | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.0.late_t24_fraction -->100.0%<!-- /metric --> |
| <!-- metric: project/artifacts/VIS-06_prereg.json#delays.1 -->3<!-- /metric --> 帧 | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.3.shift_ms -->50<!-- /metric --> ms | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.3.early_t7_fraction -->92.6%<!-- /metric --> | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.3.late_t24_fraction -->100.0%<!-- /metric --> |
| <!-- metric: project/artifacts/VIS-06_prereg.json#delays.2 -->6<!-- /metric --> 帧 | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.6.shift_ms -->100<!-- /metric --> ms | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.6.early_t7_fraction -->25.9%<!-- /metric --> | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.6.late_t24_fraction -->100.0%<!-- /metric --> |
| <!-- metric: project/artifacts/VIS-06_prereg.json#delays.3 -->10<!-- /metric --> 帧 | 约 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.10.shift_ms -->166.7<!-- /metric --> ms | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.10.early_t7_fraction -->0.0%<!-- /metric --> | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.10.late_t24_fraction -->100.0%<!-- /metric --> |
| 缺失 | 全程缺失 | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.-1.early_t7_fraction -->0.0%<!-- /metric --> | <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.feedback_progress.-1.late_t24_fraction -->0.0%<!-- /metric --> |

**表丙 · 数据划分与检验设置**

| 项目 | 取值 |
| --- | --- |
| 转角噪声标准差 | <!-- metric: project/artifacts/VIS-06_prereg.json#noise_sigma_deg.0 -->0<!-- /metric -->、<!-- metric: project/artifacts/VIS-06_prereg.json#noise_sigma_deg.1 -->0.5<!-- /metric -->、<!-- metric: project/artifacts/VIS-06_prereg.json#noise_sigma_deg.2 -->1<!-- /metric -->、<!-- metric: project/artifacts/VIS-06_prereg.json#noise_sigma_deg.3 -->2<!-- /metric -->° |
| 目标位移 | <!-- metric: project/artifacts/VIS-06_prereg.json#target_movement_m.0 -->0.14<!-- /metric -->、<!-- metric: project/artifacts/VIS-06_prereg.json#target_movement_m.1 -->0.24<!-- /metric -->、<!-- metric: project/artifacts/VIS-06_prereg.json#target_movement_m.2 -->0.36<!-- /metric --> m |
| 每房因子试次 | <!-- metric: project/artifacts/design_constants.json#protocol_grid.factorial_trials_per_room -->24<!-- /metric --> 条（动静各半） |
| 训练集 | <!-- metric: project/artifacts/VIS-06_prereg.json#rooms.train.rooms -->48<!-- /metric --> 房 / <!-- metric: project/artifacts/VIS-06_prereg.json#rooms.train.trials -->1152<!-- /metric --> 试次 |
| 开发集 | <!-- metric: project/artifacts/VIS-06_prereg.json#rooms.dev.rooms -->16<!-- /metric --> 房 / <!-- metric: project/artifacts/VIS-06_prereg.json#rooms.dev.trials -->384<!-- /metric --> 试次；前 <!-- metric: project/artifacts/design_constants.json#protocol_grid.dev_threshold_rooms -->8<!-- /metric --> 房定阈值，后 <!-- metric: project/artifacts/design_constants.json#protocol_grid.dev_validity_rooms -->8<!-- /metric --> 房查有效性 |
| 因子留出集 | <!-- metric: project/artifacts/VIS-06_prereg.json#rooms.holdout_factorial.rooms -->32<!-- /metric --> 房 / <!-- metric: project/artifacts/VIS-06_prereg.json#rooms.holdout_factorial.trials -->768<!-- /metric --> 试次 |
| 干扰留出集 | <!-- metric: project/artifacts/VIS-06_prereg.json#rooms.holdout_interference.rooms -->24<!-- /metric --> 房 / <!-- metric: project/artifacts/VIS-06_prereg.json#rooms.holdout_interference.trials -->384<!-- /metric --> 试次；噪声 <!-- metric: project/artifacts/design_constants.json#protocol_grid.interference_noise_sigma_deg -->0.5<!-- /metric -->°，位移 <!-- metric: project/artifacts/design_constants.json#protocol_grid.interference_move_m -->0.24<!-- /metric --> m |
| 未见形状 | 立方体边长 <!-- metric: project/artifacts/design_constants.json#scene.cube_side_m -->0.4<!-- /metric --> m；正八面体边界 <!-- metric: project/artifacts/design_constants.json#scene.octahedron_l1_bound_m -->0.29<!-- /metric --> m |
| 静止微跳 | 每房 <!-- metric: project/artifacts/design_constants.json#protocol_grid.interference_micro_per_room -->4<!-- /metric --> 条，幅度 <!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.micro_jump_deg -->0.5<!-- /metric -->° |
| 共同阈值 | 早期 <!-- metric: project/artifacts/main_test.json#metric_thresholds.early -->0.7131<!-- /metric -->，晚期 <!-- metric: project/artifacts/main_test.json#metric_thresholds.late -->0.7311<!-- /metric --> |
| 训练有效性门槛 | 终点零噪声 AUC ≥ <!-- metric: project/artifacts/VIS-06_prereg.json#validity.roc_auc_min -->0.80<!-- /metric --> |
| 留出集开启次数 | <!-- metric: project/artifacts/holdout_opened.json#pass_number -->1<!-- /metric --> |
| 置信区间 | 按房间配对重采样 <!-- metric: project/artifacts/VIS-06_prereg.json#primary.bootstrap.replicates -->10000<!-- /metric --> 次，<!-- metric: project/artifacts/s4_supplementary.json#method.metric_ci_level -->95%<!-- /metric --> 区间 |

## 附录：分延迟详细结果

**表一 · 早期读出（t = <!-- metric: project/artifacts/VIS-06_prereg.json#readouts.early -->7<!-- /metric -->）因子留出集分延迟详细表现**（三随机种子等权汇总；命中率与 AUC 由冻结结果和预测缓存派生）

| 延迟档 | CD+ 正确率 / 命中率 / 误报率 | CD+ d′ / AUC | CD− 正确率 / 命中率 / 误报率 | CD− d′ / AUC |
| --- | ---: | ---: | ---: | ---: |
| <!-- metric: project/artifacts/VIS-06_prereg.json#delays.0 -->0<!-- /metric --> 帧 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.0.aggregate.full.metric_accuracy.metric_value -->94.5%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.0.full.metric_hit_rate -->96.0%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.0.aggregate.full.metric_fpr.metric_value -->7.0%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.0.aggregate.full.metric_dprime.metric_value -->3.21<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.0.full.metric_auc_mean -->0.987<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.0.aggregate.zero.metric_accuracy.metric_value -->86.6%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.0.zero.metric_hit_rate -->75.7%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.0.aggregate.zero.metric_fpr.metric_value -->2.4%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.0.aggregate.zero.metric_dprime.metric_value -->2.82<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.0.zero.metric_auc_mean -->0.978<!-- /metric --> |
| <!-- metric: project/artifacts/VIS-06_prereg.json#delays.1 -->3<!-- /metric --> 帧 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.3.aggregate.full.metric_accuracy.metric_value -->94.1%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.3.full.metric_hit_rate -->95.8%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.3.aggregate.full.metric_fpr.metric_value -->7.6%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.3.aggregate.full.metric_dprime.metric_value -->3.15<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.3.full.metric_auc_mean -->0.986<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.3.aggregate.zero.metric_accuracy.metric_value -->81.6%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.3.zero.metric_hit_rate -->66.3%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.3.aggregate.zero.metric_fpr.metric_value -->3.0%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.3.aggregate.zero.metric_dprime.metric_value -->2.40<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.3.zero.metric_auc_mean -->0.961<!-- /metric --> |
| <!-- metric: project/artifacts/VIS-06_prereg.json#delays.2 -->6<!-- /metric --> 帧 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.6.aggregate.full.metric_accuracy.metric_value -->87.8%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.6.full.metric_hit_rate -->89.6%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.6.aggregate.full.metric_fpr.metric_value -->14.0%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.6.aggregate.full.metric_dprime.metric_value -->2.34<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.6.full.metric_auc_mean -->0.939<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.6.aggregate.zero.metric_accuracy.metric_value -->50.0%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.6.zero.metric_hit_rate -->0.3%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.6.aggregate.zero.metric_fpr.metric_value -->0.3%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.6.aggregate.zero.metric_dprime.metric_value -->0.03<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.6.zero.metric_auc_mean -->0.525<!-- /metric --> |
| <!-- metric: project/artifacts/VIS-06_prereg.json#delays.3 -->10<!-- /metric --> 帧 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.10.aggregate.full.metric_accuracy.metric_value -->88.3%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.10.full.metric_hit_rate -->91.6%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.10.aggregate.full.metric_fpr.metric_value -->14.9%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.10.aggregate.full.metric_dprime.metric_value -->2.43<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.10.full.metric_auc_mean -->0.956<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.10.aggregate.zero.metric_accuracy.metric_value -->50.0%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.10.zero.metric_hit_rate -->0.0%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.10.aggregate.zero.metric_fpr.metric_value -->0.0%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.10.aggregate.zero.metric_dprime.metric_value -->0.00<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.10.zero.metric_auc_mean -->0.529<!-- /metric --> |
| 缺失 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.-1.aggregate.full.metric_accuracy.metric_value -->88.3%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.-1.full.metric_hit_rate -->92.4%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.-1.aggregate.full.metric_fpr.metric_value -->15.8%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.-1.aggregate.full.metric_dprime.metric_value -->2.45<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.-1.full.metric_auc_mean -->0.956<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.-1.aggregate.zero.metric_accuracy.metric_value -->50.0%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.-1.zero.metric_hit_rate -->0.0%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.-1.aggregate.zero.metric_fpr.metric_value -->0.0%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.early.-1.aggregate.zero.metric_dprime.metric_value -->0.00<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.early.-1.zero.metric_auc_mean -->0.530<!-- /metric --> |

**表二 · 晚期读出（t = <!-- metric: project/artifacts/VIS-06_prereg.json#readouts.late -->24<!-- /metric -->）因子留出集对比**（所有有限延迟档因反馈已完整到达，输入与表现完全一致）

| 延迟档 | CD+ 正确率 / 命中率 / 误报率 | CD+ d′ / AUC | CD− 正确率 / 命中率 / 误报率 | CD− d′ / AUC |
| --- | ---: | ---: | ---: | ---: |
| <!-- metric: project/artifacts/VIS-06_prereg.json#delays.0 -->0<!-- /metric --> / <!-- metric: project/artifacts/VIS-06_prereg.json#delays.1 -->3<!-- /metric --> / <!-- metric: project/artifacts/VIS-06_prereg.json#delays.2 -->6<!-- /metric --> / <!-- metric: project/artifacts/VIS-06_prereg.json#delays.3 -->10<!-- /metric --> 帧 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.0.aggregate.full.metric_accuracy.metric_value -->94.7%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.late.0.full.metric_hit_rate -->95.4%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.0.aggregate.full.metric_fpr.metric_value -->6.0%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.0.aggregate.full.metric_dprime.metric_value -->3.22<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.late.0.full.metric_auc_mean -->0.987<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.0.aggregate.zero.metric_accuracy.metric_value -->86.8%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.late.0.zero.metric_hit_rate -->76.0%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.0.aggregate.zero.metric_fpr.metric_value -->2.4%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.0.aggregate.zero.metric_dprime.metric_value -->2.83<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.late.0.zero.metric_auc_mean -->0.978<!-- /metric --> |
| 缺失 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.-1.aggregate.full.metric_accuracy.metric_value -->88.2%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.late.-1.full.metric_hit_rate -->91.1%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.-1.aggregate.full.metric_fpr.metric_value -->14.6%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.-1.aggregate.full.metric_dprime.metric_value -->2.41<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.late.-1.full.metric_auc_mean -->0.956<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.-1.aggregate.zero.metric_accuracy.metric_value -->50.0%<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.late.-1.zero.metric_hit_rate -->0.0%<!-- /metric --> / <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.-1.aggregate.zero.metric_fpr.metric_value -->0.0%<!-- /metric --> | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.factorial.late.-1.aggregate.zero.metric_dprime.metric_value -->0.00<!-- /metric --> / <!-- metric: project/artifacts/derived_readout_metrics.json#factorial.late.-1.zero.metric_auc_mean -->0.528<!-- /metric --> |

## 附录：边界检验数值

**表三 · 边界检验结果（早期读出，CD+）**

| 检验 | 题数 | 条件 | 结果 |
| --- | ---: | --- | --- |
| 移动蓝球陷阱 | <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.blue_only.metric_trials -->72<!-- /metric --> | 即时反馈 | 误报 <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.blue_only.metrics.early.0.aggregate.full.metric_fpr.metric_value -->48.6%<!-- /metric --> |
| 移动蓝球陷阱 | 同上 | 延迟 <!-- metric: project/artifacts/VIS-06_prereg.json#delays.2 -->6<!-- /metric --> 帧 | 误报 <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.blue_only.metrics.early.6.aggregate.full.metric_fpr.metric_value -->21.3%<!-- /metric --> |
| 移动蓝球陷阱 | 同上 | 延迟 <!-- metric: project/artifacts/VIS-06_prereg.json#delays.3 -->10<!-- /metric --> 帧 | 误报 <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.blue_only.metrics.early.10.aggregate.full.metric_fpr.metric_value -->19.9%<!-- /metric --> |
| 移动蓝球陷阱 | 同上 | 全程缺失 | 误报 <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.blue_only.metrics.early.-1.aggregate.full.metric_fpr.metric_value -->22.7%<!-- /metric -->（CD− 为 <!-- metric: project/artifacts/main_test.json#prespecified_auxiliary.blue_only.metrics.early.-1.aggregate.zero.metric_fpr.metric_value -->0.0%<!-- /metric -->，因一律判静止） |
| 球体（训练形状） | — | 全程缺失 | 正确率 <!-- metric: project/artifacts/main_test.json#exploratory.target_sphere.metrics.early.-1.aggregate.full.metric_accuracy.metric_value -->94.8%<!-- /metric -->，d′ <!-- metric: project/artifacts/main_test.json#exploratory.target_sphere.metrics.early.-1.aggregate.full.metric_dprime.metric_value -->3.58<!-- /metric --> |
| 立方体（未见） | <!-- metric: project/artifacts/main_test.json#exploratory.target_cube.metric_trials -->96<!-- /metric --> | 全程缺失 | 正确率 <!-- metric: project/artifacts/main_test.json#exploratory.target_cube.metrics.early.-1.aggregate.full.metric_accuracy.metric_value -->93.1%<!-- /metric -->，d′ <!-- metric: project/artifacts/main_test.json#exploratory.target_cube.metrics.early.-1.aggregate.full.metric_dprime.metric_value -->3.15<!-- /metric --> |
| 正八面体（未见） | 同上 | 全程缺失 | 正确率 <!-- metric: project/artifacts/main_test.json#exploratory.target_diamond.metrics.early.-1.aggregate.full.metric_accuracy.metric_value -->92.4%<!-- /metric -->，d′ <!-- metric: project/artifacts/main_test.json#exploratory.target_diamond.metrics.early.-1.aggregate.full.metric_dprime.metric_value -->3.09<!-- /metric --> |
| 静止微跳（<!-- metric: project/artifacts/design_constants.json#saccade_and_timeline.micro_jump_deg -->0.5<!-- /metric -->°） | <!-- metric: project/artifacts/main_test.json#exploratory.static_micro.metric_trials -->96<!-- /metric --> | 全部延迟档、早晚读出 | 正确率 <!-- metric: project/artifacts/main_test.json#exploratory.static_micro.metrics.early.-1.aggregate.full.metric_accuracy.metric_value -->100.0%<!-- /metric -->，误报 <!-- metric: project/artifacts/main_test.json#exploratory.static_micro.metrics.early.-1.aggregate.full.metric_fpr.metric_value -->0.0%<!-- /metric --> |

## 附录：方法演进

这一实验协议经历过两轮前置迭代才定型 [历史摘录](project/artifacts/s4_supplementary.json)。第一代模型相对纯几何对齐有明显优势，但相对“指令置零”的对照没有过线；核查发现，无延迟的眼位读数可以间接重建转角指令，对照失效。第二代模型把指令噪声与眼位噪声解耦并引入反馈延迟，首次通过确认性主检验。本代模型升级到原生高清分辨率复训，复现了同一效应方向；由于两轮留出房间不同，不把效应大小的差异单独归因于分辨率。

**表四 · 三代模型的关键结果**

| 模型 | 比较 | Δd′ |
| --- | --- | ---: |
| 第一代 | 完整模型减纯几何（带噪转动） | <!-- metric: project/artifacts/s4_supplementary.json#historical.vis04.noisy.comparisons.geometric.delta_dprime -->+2.15<!-- /metric --> |
| 第一代 | 完整模型减纯几何（转动加平移） | <!-- metric: project/artifacts/s4_supplementary.json#historical.vis04.parallax.comparisons.geometric.delta_dprime -->+2.25<!-- /metric --> |
| 第一代 | 完整模型减指令置零（带噪转动） | <!-- metric: project/artifacts/s4_supplementary.json#historical.vis04.noisy.comparisons.zero.delta_dprime -->+0.27<!-- /metric --> |
| 第一代 | 完整模型减指令置零（转动加平移） | <!-- metric: project/artifacts/s4_supplementary.json#historical.vis04.parallax.comparisons.zero.delta_dprime -->-0.14<!-- /metric --> |
| 第二代 | 确认性主检验 | <!-- metric: project/artifacts/s4_supplementary.json#historical.vis05.primary.value -->+1.2021<!-- /metric -->，<!-- metric: project/artifacts/s4_supplementary.json#method.metric_ci_level -->95%<!-- /metric --> 区间 [<!-- metric: project/artifacts/s4_supplementary.json#historical.vis05.primary.ci.0 -->0.9619<!-- /metric -->, <!-- metric: project/artifacts/s4_supplementary.json#historical.vis05.primary.ci.1 -->1.4353<!-- /metric -->] |
| 本代 | 确认性主检验 | <!-- metric: project/artifacts/main_test.json#confirmatory.metric_dprime_interaction.metric_value -->+2.0608<!-- /metric --> |

## 附录：前代模型归因补充

以下数值均来自第二代低分辨率模型，属探索性结果。

**设置**

| 设置 | 取值 |
| --- | --- |
| 图像分辨率 | <!-- metric: project/artifacts/prior_gen_attribution.json#setup.width -->64<!-- /metric --> × <!-- metric: project/artifacts/prior_gen_attribution.json#setup.height -->48<!-- /metric --> |
| 评测 | <!-- metric: project/artifacts/prior_gen_attribution.json#setup.eval_rooms -->32<!-- /metric --> 个新房间 / <!-- metric: project/artifacts/prior_gen_attribution.json#setup.eval_trials -->768<!-- /metric --> 条试次（动静各 <!-- metric: project/artifacts/prior_gen_attribution.json#setup.trials_per_class -->384<!-- /metric --> 条） |
| 开发 | <!-- metric: project/artifacts/prior_gen_attribution.json#setup.dev_rooms -->12<!-- /metric --> 个房间 |
| 读出 | 落稳后第 <!-- metric: project/artifacts/prior_gen_attribution.json#setup.early_frame -->3<!-- /metric --> 帧，眼位反馈缺失 |
| 混合方案搜索半径 | 指令附近 ±<!-- metric: project/artifacts/prior_gen_attribution.json#hybrid.local_radius_deg -->5<!-- /metric -->° |

**对比区间与误报**

| 对比或指标 | 数值 |
| --- | --- |
| 网络减带噪指令几何（AUC） | <!-- metric: project/artifacts/prior_gen_attribution.json#contrasts.network_minus_command_geometry.auc -->0.1627<!-- /metric -->，<!-- metric: project/artifacts/s4_supplementary.json#method.metric_ci_level -->95%<!-- /metric --> 区间 [<!-- metric: project/artifacts/prior_gen_attribution.json#contrasts.network_minus_command_geometry.lo -->0.1466<!-- /metric -->, <!-- metric: project/artifacts/prior_gen_attribution.json#contrasts.network_minus_command_geometry.hi -->0.1790<!-- /metric -->] |
| 画面估计几何减网络（AUC） | <!-- metric: project/artifacts/prior_gen_attribution.json#contrasts.visual_geometry_minus_network.auc -->0.0366<!-- /metric -->，区间 [<!-- metric: project/artifacts/prior_gen_attribution.json#contrasts.visual_geometry_minus_network.lo -->0.0266<!-- /metric -->, <!-- metric: project/artifacts/prior_gen_attribution.json#contrasts.visual_geometry_minus_network.hi -->0.0475<!-- /metric -->] |
| 画面估计转角误差 | 中位 <!-- metric: project/artifacts/prior_gen_attribution.json#visual_angle_error.median_deg -->0.232<!-- /metric -->°，P95 <!-- metric: project/artifacts/prior_gen_attribution.json#visual_angle_error.p95_deg -->0.409<!-- /metric -->° |
| 静止误报：网络（带噪指令），三个种子 | <!-- metric: project/artifacts/prior_gen_attribution.json#false_alarms.network_command_seed0 -->52<!-- /metric --> / <!-- metric: project/artifacts/prior_gen_attribution.json#false_alarms.network_command_seed1 -->84<!-- /metric --> / <!-- metric: project/artifacts/prior_gen_attribution.json#false_alarms.network_command_seed2 -->44<!-- /metric --> |
| 静止误报：画面估计几何 | <!-- metric: project/artifacts/prior_gen_attribution.json#false_alarms.visual_geometry -->4<!-- /metric --> |
| 静止误报：网络（画面估计转角），最多 | <!-- metric: project/artifacts/prior_gen_attribution.json#false_alarms.network_visual_max -->1<!-- /metric --> |

**按指令噪声分档（AUC）**

| 指令噪声 | 带噪指令几何 | 冻结网络（带噪指令） | 画面估计几何 |
| --- | ---: | ---: | ---: |
| <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s0.sigma -->0<!-- /metric -->° | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s0.command_geometry -->0.9942<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s0.network_command -->1.0000<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s0.visual_geometry -->0.9946<!-- /metric --> |
| <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s05.sigma -->0.5<!-- /metric -->° | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s05.command_geometry -->0.9525<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s05.network_command -->0.9986<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s05.visual_geometry -->0.9977<!-- /metric --> |
| <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s1.sigma -->1<!-- /metric -->° | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s1.command_geometry -->0.8112<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s1.network_command -->0.9792<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s1.visual_geometry -->0.9964<!-- /metric --> |
| <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s2.sigma -->2<!-- /metric -->° | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s2.command_geometry -->0.6105<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s2.network_command -->0.8309<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#by_sigma.s2.visual_geometry -->0.9991<!-- /metric --> |

**压力测试（AUC）**

| 场景 | 冻结网络（带噪指令） | 画面估计几何 | 冻结网络（画面估计转角） | 混合方案 |
| --- | ---: | ---: | ---: | ---: |
| 无扰动 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.control.network_command -->0.972<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.control.visual_geometry -->0.997<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.control.network_visual -->1.000<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.control.hybrid_v2 -->1.0000<!-- /metric --> |
| 大转角，超出画面搜索范围 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.large_turn.network_command -->0.962<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.large_turn.visual_geometry -->0.552<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.large_turn.network_visual -->0.659<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.large_turn.hybrid_v2 -->0.9996<!-- /metric --> |
| 无纹理纯平墙 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.lowtex_00.network_command -->0.972<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.lowtex_00.visual_geometry -->0.916<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.lowtex_00.network_visual -->0.945<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.lowtex_00.hybrid_v2 -->0.9831<!-- /metric --> |
| 背景带里有独立运动物体（只测转角被带偏） | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.strip_masked.network_command -->0.9721<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.strip_masked.visual_geometry -->0.5178<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.strip_masked.network_visual -->0.5451<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.strip_masked.hybrid_v2 -->0.9721<!-- /metric --> |
| 相机小平移 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.trans_small.network_command -->0.787<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.trans_small.visual_geometry -->0.914<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.trans_small.network_visual -->0.963<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.trans_small.hybrid_v2 -->0.8908<!-- /metric --> |
| 相机大平移 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.trans_large.network_command -->0.550<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.trans_large.visual_geometry -->0.664<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.trans_large.network_visual -->0.758<!-- /metric --> | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.trans_large.hybrid_v2 -->0.5691<!-- /metric --> |

**混合方案的静止误报**

| 混合方案在各场景的静止误报（三种子平均，每场景静止试次 <!-- metric: project/artifacts/prior_gen_attribution.json#setup.trials_per_class -->384<!-- /metric --> 条） | 条数 |
| --- | ---: |
| 无扰动 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.control.hybrid_v2_fa -->0<!-- /metric --> |
| 大转角 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.large_turn.hybrid_v2_fa -->1.7<!-- /metric --> |
| 低纹理（保留部分纹理） | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.lowtex_25.hybrid_v2_fa -->26.0<!-- /metric --> |
| 无纹理纯平墙 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.lowtex_00.hybrid_v2_fa -->52.7<!-- /metric --> |
| 背景带运动 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.strip_masked.hybrid_v2_fa -->82.0<!-- /metric --> |
| 相机小平移 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.trans_small.hybrid_v2_fa -->197.3<!-- /metric --> |
| 相机大平移 | <!-- metric: project/artifacts/prior_gen_attribution.json#stress.trans_large.hybrid_v2_fa -->378.7<!-- /metric --> |
