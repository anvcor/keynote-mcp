# 3b1b 流派：用 manim 做原理讲解动画

做视频的另一条路。Keynote / PowerPoint 那条路做的是“一页一页的幻灯片”（产品页、结构图、MTF 页、章节卡），样式是 #2C2C2C 深灰模板；这条路做的是“一段连续的讲解动画”，样式单独算一派，学 3Blue1Brown：黑底、3b1b 的调色板、英文短标签、Computer Modern 字体、镜头推近再拉远。两派的样式互不套用。

什么时候用这一派：要讲一个**原理**，而且讲清楚它需要东西动起来——光线一个面一个面折过去、评价函数地形上一步一步往下走、参数一变图形跟着变。只是摆数据、摆图、摆结论的页面，仍然走 Keynote。

作者和 agent 怎么分工、在哪几处停下来看、分镜和配音怎么对上：见 [工作流.md](工作流.md)。

## 样式规则

| 项 | 规则 |
|---|---|
| 底色 | 纯黑 `#000000` |
| 颜色 | 只用 manim 自带的 3b1b 调色板，分工写在 `style3b1b.py`：镜片 `BLUE_D` 填充 35% + `BLUE_B` 细边；光线和“好的那条路” `YELLOW`；成对的两个量 `BLUE` / `GREEN`；变坏、失败 `RED`；次要标签 `GREY_B`；出处小字 `GREY` |
| 真实镜头的剖面 | **例外，不用上面的蓝镜片黄光线**（作者 12-07 审 P0：“绘图的 style 没对齐 keynote-mcp 里面原来的方法”）。照 `..\结构图规范.md` §3：镜片 #6C6C6C 实心无描边、光线和光轴 #E6E6E6 85%、胶合面白 45%、光阑两条白短线、非球面镜片盖白 28%、**每张剖面都画像面竖线**（12-07 第 2 轮：“丢失像面竖线”）。视场照 lens-bench：最大视场角的 0 / 0.5 / 1，每个视场 3 条光线（他嫌每视场十几条“太密集”）。用 `lensdraw.Layout`，数据是 lens-bench 内核导出的几何（P0 的 `export_p0.js` 里 `geom()`） |
| 点列图 | 照 `E:\Download\Bokeh_Simulation` 光斑图「对焦」那一行：每个波长独立取瞳面点、画成自己的颜色、各通道取最大叠起来，+y 朝视场往外；单格按光斑大小定比例并写直径，要比大小的一排用同一比例。用 `lensdraw.spot_image` / `spot_tile` |
| 文字 | 画面上不出现中文。只放短的英文标签（by hand, with log tables / undamped / damped / ray fails），不写整句说明，讲解交给旁白和字幕 |
| 公式 | 符号和图上对应的东西同色（θ₁ 蓝、图上的入射角也蓝）。先出一般式，再在下面出代了数的那一行 |
| 字体 | Computer Modern（3b1b 用的 LaTeX 默认字体），正文和公式都是。2026-12-08 起数字、公式、单位用 LaTeX（`MathTex` / `Tex` / `DecimalNumber`，见“环境”）；短的英文标签仍可用 `cmtext.Tx` |
| 构图 | 一个画面只讲一件事。先全景交代对象，再推近到要讲的地方，镜头跟着对象走，最后拉远收尾。文字放在对象旁边的空处，左对齐成一列，不加标题栏、不加边框 |
| 数字 | 画面上的每个数都是实际算出来的或有出处的。**角落不放说明小字**（`f/1.4 · 5 wavelengths · simulated · patent example` 这类条件说明，作者 12-07：“右下角说明不需要”）；条件、出处写进分镜的数表。借来的图仍要标出处 |
| 构图 / 字幕 | 字幕另做 SRT，不烧进画面（作者 12-07：“底部就不用留空白给字幕了，整个画面都可以参与构图”）。整幅都用来构图，四边只留 0.2 单位的边距（底边 `SAFE_BOTTOM`）；一组内容在画面里上下、左右居中，框里的字四边留白相等 |
| 光轴、镜片边缘、光阑 | （作者 12-08 审第一章）光轴从镜片出现的第一帧起就画，用点划线（“系统一般是旋转共轴对称”）。前后两面口径不同时，边缘画成台阶（先一段垂直光轴的平环，再一段平行光轴的边），不画斜边（“透镜边缘还是台阶好，不要这种倾斜”）。光阑不能碰到镜片、更不能嵌进镜片：凹面在通光口径外倒一个平角，紧挨光阑的那片只画到通光口径，每个有光阑的画面都断言一次间隙（《光学设计方法史》`ch1_common.py` 的 `element_points_bevel`、`assert_stop_clear`；还没搬进 `lensdraw.py`）。单独一张剖面放在画面正中，不要停在左半边 |
| 优化示意的镜片 | 讲优化原理时自设的单片、双胶合、平板（不是真实镜头）画成 P8 那种半透明青色玻璃：冕牌 #58C4DD 约 0.45，火石 #1C758A 约 0.6，胶合面白细线（作者 12-08：“纯灰色也比较寡淡”）。真实镜头的剖面仍按上面一行的 #6C6C6C |
| 评价函数地形 | 蓝青色分带，越亮越低：`#C7E9F1 → #58C4DD → #29ABCA → #1C758A → #0F4552 → #07222A`，每 0.5 个数量级一带（范例 `damped_least_squares.py`）。格点地形用 `raster.banded_image` 按显示像素放大后再分带：直接最近邻放大，4K 下色带边界是台阶（作者 12-09：“景观图分辨率不够。有锯齿”）。不要灰阶（作者 12-08：“黑白灰太寡淡了”）。路径：不加阻尼红，加阻尼不透明亮黄 #FFE066（半透明黄压在青底上会发绿），约束线、测量圆白。地形上的线宽和剖面光线相近，约 2–3（“景观图的线好粗啊”），亮带上加 #07222A 细描边保对比 |
| MTF 随视场图 | 视场轴明显比 MTF 轴长，约 1.6–2 : 1（作者 12-08：“一般 fld 要比 otf 长”），不要画成又高又窄的一条 |
| 史料镜头 | （作者 12-08）旁白点到的镜头、人、专利、机器、论文，画面上就放它的图：照片、专利首页、档案页、文献页，不用一张抽象图表代替（“本地不是有很多资料吗？这些图片都可以放”）。照片页、素材页也全部做成 manim 场景，不交给 Keynote，后期统一由 agent 剪辑。扫描的文字页和线图反相成黑底亮字，照片和肖像不反相；引到的那一行推近后加框或下划线。屏上图注只写名字和年份，出处和 CC 署名统一挪到片尾署名。机型、年份对不上的照片不用 |
| 规格对比 | F 值对视场、速度、价格这类对比画成散点，在点旁标名字、需要时画圈，不用柱状图（作者 12-08：“不要柱状，可以只有坐标焦点然后花圈”） |
| 设计演变 | 要讲“一只镜头怎样一步步设计出来”，用作者自己存下的设计版本（如 35AIR_II 的 E1–E11），不要拿一只做好的专利镜头再跑优化（作者 12-07：“看起来就像拿已经做好的专利成品镜头继续跑了，没能说明什么”）。这些版本之间会改结构和规格，不是一条单调下降的评价函数，不要画成下降曲线；是否公开由作者定 |
| 首尾 | 每段首尾各留约 0.8 秒黑场，留给剪辑做过渡 |
| 出片 | **全部 manim 动画的正式片一律 3840×2160、60 帧**（`-qk`，作者 12-09：“全部mainm动画都需要4k60fps”），用 `fastrender.py` 出（见下面“渲染”和“4K60 出片”）。`-ql` 只用于预览和检查图，不交付；1080p60（`-qh`）不再作为成片 |

## 环境

- Windows：manim 在 `E:\Download\manim\.venv`（Manim Community 0.21，Python 3.11，里面有 matplotlib、PyAV、numpy）。
- **2026-12-08 起本机有 LaTeX**（TinyTeX，`E:\TinyTeX`，已加进用户 PATH；`style3b1b.py` 导入时也会把 `E:\TinyTeX\bin\windows` 补进 PATH，装之前开着的会话也能用）。作者的话：“还是帮我装一个latex”，因为没有 LaTeX 时动画里的数字观感不好。所以：
  - **数字、公式优先用 manim 自带的 `MathTex` / `Tex` / `DecimalNumber` / `Integer`**。会变的读数用 `DecimalNumber` + `add_updater` 或 `ValueTracker`，不要每帧 `become` 一个新排的 MTex。分式、根号、`aligned`、矩阵都能排。
  - 字体同是 Computer Modern，数字字形两边一样；差别在 `=` 两边的间距、分式（mathtext 只会排成小号的行内分式）、撇号和根号的位置，以及活读数的对齐。对照图：`examples\tex_vs_mathtext.png`。
  - `cmtext.py`（matplotlib mathtext 排 Computer Modern）保留，旧场景不用改；新场景不要再用它排数字和公式。
  - 中文不进画面的规则不变；`Tex` 里也不要写中文。
- 别的机器（Mac）上还没试过。按理 `pip install manim matplotlib av pillow` 装进一个 venv 就够，装好先渲染一遍范例核对。

## 渲染

**默认一律用 `fastrender.py` 出片**（2026-12-08 起），不直接敲 `manim`：参数和 manim 命令行完全一样，画面和原版逐像素相同，只是快，并且拿全机渲染名额（几个会话同时出片不会挤爆机器）。下面的 `fr` 代表 `E:\Download\manim\.venv\Scripts\python.exe E:\Download\keynote-mcp\manim_3b1bastrender.py`，在 PowerShell 里、本目录下：

```
fr render -ql --media_dir media examples/trace_one_ray.py TraceOneRay                   预览 480p15，几秒到十几秒
fr render -ql -s --media_dir media examples/trace_one_ray.py TraceOneRay                只出最后一帧
fr parallel -qk --disable_caching --media_dir media examples/trace_one_ray.py TraceOneRay   正式 4K60（H.265），拆给 8 个进程
fr render -qk --disable_caching --media_dir media examples/trace_one_ray.py TraceOneRay   正式 4K60，单进程（照片页这种单个动画特别重的，常常比并行快）
python grab.py media/videos/trace_one_ray/480p15/TraceOneRay.mp4 check.jpg 5 12 19      抽几帧拼成一张检查图
fr render -ql --save_sections --media_dir media examples/shots_demo.py ShotsDemo        按镜号分段渲染（场景里用 shots.py）
python shots.py sheet media/videos/shots_demo/480p15/sections check.jpg                每个镜头首、中、末三帧，标镜号
```

`media/` 不进仓库。每改一次都先 `-ql` 渲染、用 `grab.py` 抽帧看过，再出正式片。只有对照原版、怀疑加速层有问题时才直接用 `E:\Download\manim\.venv\Scripts\manim.exe`（或 `$env:FAST_CODEC="off"`）；直接用 manim 的进程不拿渲染名额。完整的出片流程见 [工作流.md](工作流.md)「出片命令」。

### 4K60 出片：fastrender + prender（2026-12-08）

```
python fastrender.py render  -qk scenes.py MyScene               单进程加速，参数和 manim 完全一样
python fastrender.py parallel -qk scenes.py MyScene              拆给几个进程同时画，再无损拼接（默认 = 物理核数 8；--timeline 打印各进程时间构成）
python fastrender.py parallel -j 4 --check -qk ... MyScene       另外整段渲染一遍，成片和每个分段视频逐字节比对（验证用）
python fastrender.py slots                                       看全机渲染名额被谁占着
```

**SVG 缓存上限**（12-09）：`manim_svgcache` 超过 `FAST_SVG_CACHE_MB`（默认 1024 MB）时，按最近一次用到的时间从旧往新删到上限的 80%（命中时刷新文件时间，常用公式留得住；10 分钟内只扫一次）。12-09 实测一天就长到 3498 个文件、124 MB。

**中途停下**（12-09）：并行出片的分进程放在一个 Windows 作业对象里，父进程不管怎么退出（Ctrl+C、关窗口、被强制结束）都会一起结束，名额立刻放回；任何一个分进程失败，其余的也马上结束，不再等它们画完。实测：4 个分进程正在画时强制结束父进程，3 秒内全部退出，8 个名额全空。

**几个会话同时出片**：每个 fastrender 渲染进程（单进程 render、并行的探测和每个分进程）开工前要拿一个全机名额（`slots.py`，默认 = 物理核数 8，`E:\claude_cache\manim_slots` 里的文件锁，进程结束或崩溃自动释放），拿不到就排队，所以几个会话同时 `parallel -j 8` 也只会有 8 个进程在画，其余等着，不会把 CPU、内存挤爆。并行的临时目录带进程号、LaTeX 缓存每次运行私有一份，同一个场景两个会话同时并行也互不干扰（已实测）。直接用 `manim` 命令渲染的进程不拿名额，也不受这套保护；场景 cfg 里写死的 Tex 目录被两个直接用 manim 的会话同时写，仍会互删临时文件。

用 manim 的 venv 里的 python，在 PowerShell 里跑（Git Bash 下 PyAV 会崩）。`--save_sections`、`-c xx.cfg` 照常加；并行时切点可以落在镜头中间，同一镜头的几截会拼回一个分段视频并重算时长帧数，`<Scene>.json` 合并好，`shots.py sheet/voice` 照用。

默认编码 **H.265**（作者 12-08 定）：hevc_nvenc，preset p1，cq 18，BT.709 / limited 标记，mp4 标 hvc1（QuickTime / Keynote 只认 hvc1，manim 原版拼接会变回 hev1，这里保持）。没有 NVIDIA 显卡退回 CPU 的 libx265（4K 下慢）。环境变量：`FAST_CODEC`=hevc（默认）/ nvenc（H.264）/ x265 / x264 / off，`FAST_NV_PRESET`（默认 p1），`FAST_CQ`，`FAST_CRF`，`FAST_PRESET`，`FAST_INFLIGHT`，`FAST_IMAGES`=0（图片退回 Pillow），`FAST_RESET`=numba（旧的复位做法，对比用）。4K 出片加 `--disable_caching`：开着缓存时 manim 每次 play 都要对图片全部像素算 SHA-256（调研：缓存在 0.21 上约多 8%）。**manim 0.21 不要升级到 Pillow 13**（ImageMobject 会报错，0.22.1 才修）。

为什么原版慢（31 秒范例 TraceOneRay，4K60 剖析）：Cairo 真正画图只占约 11%；38% 在等编码（每帧 RGBA 交给 swscale 单线程转 YUV 要 36 ms，再给 x264 medium 编 45 ms），12% 是每帧整帧拷贝，11% 是每帧把背景整幅拷回画布，其余是 Python 插值、组装路径。GPU 渲染器（OpenGL）在本机实测反而更慢。

`fastrender.py` 改了什么（只在渲染进程里替换方法，不改 manim 安装目录；只认 manim 0.21.0，别的版本不启用）：

| 项 | 原版 | 改后 | 画面 |
|---|---|---|---|
| 颜色转换 | 整帧拷贝 + swscale 单线程，BT.601，不写色彩标记 | numba 多线程直接从画布转 BT.709 YUV420，写 709 / limited 标记；静止帧只转一次 | Cairo 画面不变；编码后色差 ≤ 2/255。原版不带标记，剪辑软件按 709 读时红、青、绿偏到 13/255 |
| 编码 | libx264 medium crf 23，画完一个动画等它编完 | H.265 NVENC p1 cq 18，4 个动画同时编 | 中段复杂画面 Y-PSNR 59.8 dB（p3 59.9、p5 60.0，原版 53.6 dB），码率约 5 Mbit/s |
| 画布复位 | 单线程整幅拷贝 | 纯色背景直接按颜色填（4K 1.4 ms）；从静态底图复位用 memcpy（单线程 np.copyto 2.5 ms，比多线程 numba 拷贝的 5 ms 快） | 逐像素相同 |
| 全透明填充 / 描边 | 照样交给 Cairo | 不画（线型状态照设） | 逐像素相同 |
| 图片（ImageMobject） | 每张图每帧：整张原图转 PIL、预乘 alpha、单线程透视变换（4K 大图每次 200–600 ms）、新建整幅透明图再整幅 alpha 合成 | 双三次 / 双线性：numba 照 Pillow 源码重写预乘、透视变换、去预乘、alpha 合成，按行多线程，只算画面里看得见的那块，直接合成进画布（3600×2000 一张 600 → 82 ms）；最近邻仍用 Pillow，只在图片矩形里合成 | 逐像素相同：公式穷举 / 400 组变换 / 350 个随机 ImageMobject 对照原版函数 |
| 照片插值（ImageMobject 做 Transform：缩放、移动、淡入淡出） | 每帧对整张照片算 `((1-α)·a + α·b).astype(uint8)`，起止相同也照算（3000×2000 每帧 199 ms，临时分配几个 190 MB 浮点数组） | numba 同样的浮点运算和截断，按块并行（7.5 ms） | 逐位相同：65536 种数值组合 × 203 个 α 穷举 + 随机数组；α 不在 [0, 1] 用原版 |
| 复制对象（变换动画开始时复制起止对象） | 公式 / 文字的每一笔都挂着解析 SVG 留下的 svgelements Path，每次 copy() 逐个深拷贝（一个小公式 4.6 ms、一行文字 17.6 ms） | 复制时共用这个只在创建时用过的 Path；ManimColor 直接拷数组（0.6 / 1.2 ms） | 复制出的点、颜色相同且各自独立；逐像素验证 |
| 公式 / 文字的 SVG 解析 | manim 的 SVG 缓存只在一个进程里有效（键是 Python hash()），每个进程、每个分进程都重新解析 | 解析结果按 SVG 路径 + 修改时间 + 大小 + 配置算 SHA-1 存盘（`E:\claude_cache\manim_svgcache`，`FAST_SVG_CACHE=0` 关闭），命中时走 manim 原有的缓存命中分支 | 冷 / 热缓存各一遍，三个场景逐像素相同 |
| 曲线长度 | `point_from_proportion` 每调用一次重算整条曲线所有段的长度 | 点没变时复用原函数上次的结果 | 数值相同。第三章 EquationsToMin 的 `ch1_common.check_curves` 取 7522 个点，construct 从 108 s 降到 7 s |
| 跳过的动画 | `-n`、`SHOTS`、`-s` 时仍把终帧画一遍再丢掉 | 不画 | 不进视频 |
| 跳过时的场景时钟 | 渲染时 `renderer.time` 每帧加 1/fps（凑成整帧），跳过时加精确时长；按它算时长的 shots.py 补齐、`at_cue`、`drift` 在跳过之后就和整段渲染不同（`SHOTS=` 局部重渲也受影响） | 跳过的 play 按渲染时同样的浮点运算推进时钟（`FAST_SKIP_TIME=exact` 恢复原版） | 第四章 Fig77Feder 并行版原先 741 帧对不上 |
| 分段视频 / 拼接 | 空段合并报错；concat demuxer 推算时间戳，H.265 衔接处差几个刻度（平均帧率 60.0004） | 跳过空段；按帧数精确排时间戳（各段解码参数不同时退回原版拼法） | 压缩数据逐字节不变 |

验证：TraceOneRay、DampedLeastSquares、第四章 Fig77Feder（照片页）、P0 Opening 前 15 个动画、第三章 EquationsToMin，1080p 逐帧 PNG 和原版逐像素相同；4K60 成片帧数和原版相同、帧率正好 60。

试过但不用的（2026-12-08，数字都是本机实测）：
- OpenGL 渲染器（显卡画）：比 Cairo 慢（111 s 对 90 s），时间在 Python 逐对象准备顶点、每帧从显卡读回（8 ms）、反复读着色器文件；moderngl 默认还落在 Intel 核显上（`SHIM_MCCOMPAT=0x800000001` 才用 RTX）。
- 显卡做颜色转换（RGBA 直接喂 NVENC）：同步编码主线程每帧 9 ms，比现在“numba 转换 4.5 ms + 后台线程编码”更占主线程；而且 NVENC 对 RGB 输入按 BT.601 转、流里也标 601。
- CUDA 工具包：本机没装（驱动支持 CUDA 13.4，numba.cuda 不可用）。按剖析，能交给 CUDA 的只有颜色转换、画布复位、图片合成，合起来约两成；其余是 manim 的 Python 对象运算和 Cairo，要改就得重写光栅器，画面不再和原版一致。
- Pillow 透视变换切成横条多线程：Pillow 按条的起点重算坐标，整倍缩放时 0.5–1.2% 的像素差 1（最近邻会整格错位），所以改成上面 numba 逐式重写的版本。
- numba 多线程拷贝画布：5 ms，比单线程 memcpy 的 2.5 ms 慢。同时编码的动画数 4 → 8：不变快。

`prender.py` 的做法：先 `-s` 探测每个动画的时长、编好 LaTeX（从项目原来的 Tex 目录复制起步）；按帧数切成 `-j` 份，让最大的一份尽量小（单个 play 不拆）；每份一个进程（manim 自带的 `-n 起,止`），每个进程用自己的 LaTeX 缓存副本（共用一个会互删临时 svg）；最后流复制拼接。**限制**：跳过的动画只算终态，靠 `dt` 积分的 updater 在切点后的状态可能和整段渲染不同（`--check` 能查出来）；按 ValueTracker / 绝对时间写的没问题。

实测（i7-11800H 8 核 16 线程 + RTX 3060 Laptop，4K60，H.265 NVENC p1）：

| 片段 | 原版 manim | fastrender 单进程 | prender -j 4 | -j 8 |
|---|---|---|---|---|
| TraceOneRay（31 s，矢量） | 142 s | 59–73 s（12-08 早些的版本） | 44 s | — |
| 第三章 EquationsToMin（60 s，公式、地形图、4 个镜头） | 255 s | 77.9 s | 54.5 s（早些的版本） | 44.2–44.4 s |
| 第四章 Fig77Feder（36 s，照片页，大图推镜） | 332 s | 70 s | 64.3 s | 66.4 s |

并行版和单进程整段渲染逐字节相同（成片和每个分段视频，`--check` 验证）。切段：探测时每个动画量画一帧、走一步插值、跳过它、以及它前面 construct 建对象各要多久；每个分进程的成本 = 启动 + 重走前面所有动画（打七折，并行时重走被拖慢得比渲染少）+ 渲染自己那段，二分让最慢的那个尽量快；越靠后的进程分到的画面越少，再多进程不划算时会少开几个。单个 play 不拆，一个动画特别重时（照片页的大图推镜）并行快不了多少，prender 会提示。分进程里 OpenMP 空闲不忙等、OpenBLAS 单线程。

**12 进程（12-08 晚专门测过）**：这台 8 核 16 线程的笔记本上 12 进程不比 8 进程快（EquationsToMin：8 进程 44–46 s，12 进程 47–49 s，16 进程 57 s）。不是代码的问题：同一帧单进程只要约 22 ms CPU，8 进程并行时要约 54 ms——全核满载睿频下降、两个进程挤一个物理核的超线程、8 份 4K 帧挤三级缓存和内存带宽；8 个进程的 CPU 已经用满，再多只是加上重走前面动画的重复劳动（12 进程重走合计约 60 s）。所以默认进程数 = 物理核数，全机名额默认也是 8，`-j 12` 会自动按 8 份切；核更多的机器设 `FAST_SLOTS` 和 `-j` 即可。线程池（numba workqueue / OpenMP 不忙等）只差约 2 s，CUDA 帮不上（见“试过但不用的”）。显卡编码单元只有一个：4K H.265 几路加起来 p1 约 190 帧/秒、p3 120、p5 68。

几个会话同时出片（已实测）：两个 `parallel -j 4` 同时渲染同一个场景、同一个媒体目录，名额设 3：同一时刻最多 3 个进程在画，4 个进程排队 9–13 s，两份成片逐字节相同，临时目录各自清理干净。改过 fastrender.py 后第一次运行要多花约 20 s 编译 numba 内核（之后读磁盘缓存）。

## 文件

```
manim_3b1b/
  style3b1b.py     底色、颜色分工、画面边距、World（推近 / 跟随 / 拉远的记账）、镜片画法、文字区遮片
  cmtext.py        不用 LaTeX 的 Computer Modern 排字：MTex（公式，可分段上色）、Tx（纯文字）
  lensdraw.py      真实镜头的剖面（结构图规范的样式 + lens-bench 的视场和光线）和点列图（Bokeh_Simulation 对焦行的画法）
  optics.py        子午面球面光线追迹（纯 numpy）+ Cooke 三片式样例数据
  grab.py          从 mp4 抽帧拼检查图
  raster.py        低分辨率标量场（地形、热图）按渲染分辨率平滑放大再分带，4K 下不出锯齿（带缓存）
  crop_guard.py    扫描页 / 线图的裁切框检查和修正：按墨迹分行，刀口不切字、不留别行的字头（不依赖 manim）
  shots.py         镜号：一个镜头一个 section；按配音时长补足；按镜号出检查图；拼对好时间的配音轨
  fastrender.py    出片加速层（4K60）：多线程颜色转换、NVENC / H.265、去掉多余拷贝；画面和原版逐像素相同
  prender.py       一个场景拆给几个进程同时画再无损拼接（fastrender.py parallel 调它）
  工作流.md        作者和 agent 的分工、三处关口、分镜表、审片单、配音对时
  templates/
    分镜表.md      分镜表和审片单的模板
  examples/
    shots_demo.py              镜号写法的最小范例：三个镜头的折射定律（约 9 秒）
    trace_one_ray.py           范例 1：一条光线逐面穿过三片式，累计手算和 FUJIC 的耗时（约 31 秒）
    damped_least_squares.py    范例 2：双胶合两变量地形上，不加阻尼与加阻尼两条路（约 37 秒）
    doublet.py                 范例 2 用的算例：两变量双胶合、差分求导、最小二乘与阻尼最小二乘
```

## 写一个新场景

场景文件可以放在课题自己的文件夹里，开头把本目录加进搜索路径：

```python
import os, sys
from manim import *
sys.path.insert(0, r"E:\Download\keynote-mcp\manim_3b1b")
from style3b1b import *
from cmtext import MTex, Tx

class MyScene(Scene):
    def construct(self):
        eq = MTex(r"n_1", r"\,\sin\theta_1", "=", r"n_2", r"\,\sin\theta_2",
                  font_size=52, colors=[None, ANGLE_IN, None, None, ANGLE_OUT])
        note = Tx("by hand, with log tables", 26, LABEL)
        ...
```

- 每个镜头开头写 `S.start("S01")`（`S = Shots(self)`，`from shots import Shots`），名字和分镜表的镜号一致，最后 `S.finish()`。写法见 `examples/shots_demo.py`，为什么这样分见 [工作流.md](工作流.md)。
- `MTex(*parts, font_size, color, colors)`：各段连起来整体排版，返回的 VGroup 里每段是一个子组，可以单独上色、单独做动画。每一段都必须是能单独排版的数学式。`font_size=100` 时 1 em = 1 个画面单位。
- `Tx(text, font_size, color)`：纯文字（Computer Modern Roman）。不要用连字符和撇号，数学模式下会变成减号和撇。
- 能排：上下标、希腊字母、分式、根号、求和号、`\times`、`\mathrm{}`。不能排：`\begin{...}` 环境、矩阵、多行对齐——这些要真的 LaTeX。
- 推近和拉远：把“世界里的东西”放进一个 `VGroup`，整体 `scale(k, about_point=p).shift(d)`，同时让 `World` 记同一笔账（`W.zoom(k, p); W.shift(d)`），之后 `W.P(z, y)` 仍指向正确位置。新画的东西记得 `world.add(...)`。范例 1 是完整的写法。
- 推近以后光轴、镜片会伸进文字区，放文字之前先垫 `text_mask(x_left)`。

## 数字和光学计算的规矩

- 画面上的数不许编。要么实际算（范例里的角度、评价函数值都是算的），要么来自文献并标出处；自己乘出来的（6 面 × 每面 4 分 = 24 分）在课题说明里写明是推算。
- 新写的光学计算先对照一只已知镜头再拿去做动画。`optics.py` 已对照 Cooke 三片式样例核过：近轴焦距 50.02 mm，14° 视场像高 12.43 mm（f·tan14° = 12.47）。它的第一版把折射方向的符号弄反了，画出来的地形完全不对，是对照样例才发现的。
- 为讲原理自己设的算例要说明是算例，不要说成某个历史程序的复现。

## 踩过的坑

- 右侧放文字要算宽度，超出 x = 7.1 就被裁掉。30 号字的一行 “1.000 × sin 16.82° = 1.620 × sin 10.29°” 宽约 5 个单位。
- 角很小（几度）时，θ 标注夹在法线和光线之间放不下，要放到光线外侧（范例 1 的 `lab_at`）。
- 推近状态下，光轴线会穿过右侧文字，见上面的 `text_mask`。
- 用 Bash 的 heredoc 给 Python 传带反斜杠的字符串会被吃掉一层（`\theta` 变成制表符加 heta）。改带反斜杠的代码用编辑工具。
- 地形图：`ImageMobject` 的默认双线性会把色带边缘糊掉；但在低分辨率格点（240×260）上先分带再用最近邻（`RESAMPLING_ALGORITHMS["nearest"]`）拉到画面，4K 下每格 4–6 个像素，边缘成了锯齿（《光学设计方法史》12-09）。用 `raster.banded_image(F, rect, colorize, tag)`：按当前渲染分辨率的像素数做三次样条插值、4×4 超采样，放大之后再分带、平均抗锯齿，图和显示尺寸 1:1；颜色函数原样传进去，色带内部颜色不变。和 4 倍加密重算比，带号一致 99.998 %。每帧按显示像素现算的场用 `raster.aa_bands` 只修色带边界。
- 扫描文献页、引文条的裁切框不要按 PDF 文字层 / OCR 的行框定：扫描页的文字层和墨迹差小半行，刀口会切到半行字、留下别的行的字头（作者 12-09：“截图没截全”）。裁切前过一遍 `crop_guard.Guard`：按图本身的墨迹分行，刀口挪到行间空隙，被引的行整行保留；线图按连通域扩到整张图完整。
- mathtext 里冒号是关系符，两边各加空：`hand:` 会排成 `hand :`。写 `\colon`。负号跟在空格命令后面会当二元减号留空（`\ \ -0.26` 排成 `− 0.26`），写成 `{-0.26}`。
- `Create` 按贝塞尔段数推进，不按长度：一条折线里短段和长段各占一样的时间，光线在镜片里慢、出了镜片突然快。先把折线按长度加密再 `Create`（P4 的 `dense()`）。
- `.animate.scale(k)` 是在起止两态之间线性插值，放大 100 多倍时开头一下就冲过去了。推近、拉远用指数缩放：`UpdateFromAlphaFunc` 里每帧按 `k ** alpha` 缩放（P4 的 `push()`）。
- 推近途中光线的末端不能露在画面里：末端要画到全景画面之外，并且在推近的每个中间倍数下都还在画外（P4 画到焦点后 9 mm，光轴延到 70 mm）。
- 角落的放大倍数用活读数（光轴现在的长度 ÷ 全景时的长度，每帧 `become` 一个缓存的 MTex），不要两块固定标签交叉淡入，会叠字。
- 已经在 `world` 里的东西，不要临时拼一个 `VGroup(...)` 去 `.animate`：场景会把这个临时组加进来，把 `world` 拆散。逐个 `.animate`。`Create` 进场的东西交给 `world` 之前先 `self.remove`，免得画两遍（P4 的 `adopt()`）。
- 垫到底层用 `self.bring_to_back(m)`（没有 `add_to_back`）。再对它 `FadeIn` 会把它提到最上层；要淡入就先把透明度设 0 再 `.animate.set_stroke(opacity=…)`。
- 屏上的数在场景文件开头现算，再 `assert` 和分镜数表对一遍：算例一变，渲染直接报错，不会悄悄出一个和数表不一样的画面。
- 点列图这类几千个点的东西栅格化成 `ImageMobject`，比几千个 `Dot` 快得多；但图的像素数要跟渲染分辨率一致（`height / config.frame_height * config.pixel_height`），否则最近邻缩小采样会把只占一两个像素的小光斑整个跳过（`lensdraw.spot_image`）。
- `Axes` 不认降序区间（`x_range=[90, 15, -15]` 照样从小到大画，纵轴还跑到右边）。玻璃图这种 Vd 从左往右减小的，自己画两条边和刻度（P0 S13 的 `gp()`）。
- `FadeOut(L.stop())` 这种当场新建一个同形对象再淡出，删不掉画面上原来那个：要淡出的东西先存成变量。
- 交叉淡化两块文字标签（`FadeTransform(旧, 新)`）中间会叠成一团；换标签用 `LaggedStart(FadeOut(旧), FadeIn(新), lag_ratio=1)`。
- 同一 `self.play` 里新旧两块文字一个 `FadeOut` 一个 `FadeIn` 也会叠出 “E90” 这样的帧；要和别的动画同步时用 `Succession(FadeOut(旧), FadeIn(新))`（P0 S02）。
- 一只镜头逐版换形（片数会变）：镜片、光线、光轴、像面、光阑各自一层分别 `Transform`，片数不同也能变形（多出来的镜片从相邻的分出来）；胶合面、非球面提亮这种个数会变成 0 的层，个数一样才 `Transform`，不一样就淡出旧的淡入新的（P0 S02 的 `air_layers`）。
- 标注压镜片（P0 v1 的 S12）：排版时按镜片外框算标注的位置，排完逐对 `assert boxes_clear(a, b)`（外框不相交）再出片，比看检查图可靠。
- 对焦、变焦这种镜组移动，不能把两个状态的剖面整组 `Transform`：两套多边形点数不同，中间帧镜片会变形（作者 12-07：“好像是神奇移动那种……镜片被啃食了一样”）。每片镜片、胶合线、光阑按两状态间“顶点到像面的距离”之差整体 `shift`，形状用一个状态的；差小于 0.1 mm 的当不动，免得固定组抖（P0 `scenes_p0.py` 的 `focus_shift`）。同一个位置换文字（`∞` → `close`）也别 `Transform`，用 `Succession(FadeOut, FadeIn)`。
- 靠一个空 Mobject 上的 updater 去改别的对象（比如逐格填表）时，要把这个空 Mobject `bring_to_back`；否则 manim 把被改的对象当静态背景，只在下一次 `play` 才刷新，中间帧看起来没动（《光学设计方法史》第二章 K-S02 第一版中间帧只填了 5 格）。
- 带 updater、位数会变的 `DecimalNumber` 不要放进 `Succession` 里淡入淡出，会报错；先 `FadeIn` 再挂 updater，或单独一个 `play` 淡出。
- 几个读数同时从一处飞到表格各行时，路径会交叉，途中有几帧叠字；用 `LaggedStart` 错开出发（第二章 K-S05）。
- 子对象单独 `FadeOut` 以后，再对父组 `.animate`，会把它带回画面。要么先把它从父组里 `remove`，要么之后逐个动画。
- PyAV 在 Git Bash 下会段错误：`shots.py estimate`、`sheet`、出检查图都在 PowerShell 里跑。
- `cmtext`（mathtext）里写 `%`、`\cdot` 会报错；新场景用 `MathTex` 就没有这个问题（写成 `\%`）。
- 用 Bash 的 heredoc 写含反斜杠的 Python 会被吃掉一层，`\t`、`\b` 变成控制字符：带反斜杠的代码用编辑工具写成文件；新文件检查一下有没有 ord < 32 的字符。
- 并行渲染（几个会话或 subagent 同时出片）时，共用 `media\Tex` 会互删对方正在用的 .dvi，报 PermissionError：每路用自己的 cfg（两行 `[CLI]`、`tex_dir = {media_dir}/Tex_<名字>`），渲染加 `-c <cfg>`。

## 还没定的

- 画面是英文、旁白和字幕是中文，术语的中英对应要不要在字幕里统一给出。

## 动画片段怎么进成片（12-09 / 12-10 定下来的）

《光学设计方法史》整期走通了一遍：每个类按镜号分段出 4K60（`--save_sections`）→ `tools/video/collect_sections.py` 把分段按镜头表硬链接进每章一个文件夹，写 clips.csv → `tools/video/fcpxml.py` 生成 FCPXML（V1 画面、A1 配音、A2 配乐、章标记）→ 达芬奇导入，配乐和章间过渡在达芬奇里加。不拼整章（作者 12-09：“不用拼成一个最终的。那个是上达芬奇再把每个拼合。因为Bgm还没加”）。配音是按章整段配的，镜头怎么对到整章配音上见 [../经验/光学设计方法史.md](../经验/光学设计方法史.md) §3。

## 第一个用它的课题

《光学设计方法史》长视频（2026-12）。最早列了 13 个候选题目，做完的两个就是这里的两个范例；后来整期画面（原理动画、照片页、素材页、片尾、封面）都用这一派做了。协作经验：[../经验/光学设计方法史_manim.md](../经验/光学设计方法史_manim.md)（画面、关口、作者的反馈），[../经验/光学设计方法史.md](../经验/光学设计方法史.md)（配音、对时、4K60、时间线、飞书、预告、封面）。
