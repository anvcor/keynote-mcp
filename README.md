# 镜头评测视频工具链

> 作者为自己的镜头评测视频做的整套工具，从写稿一路到 B 站投稿：写稿技能、Keynote MCP、配音流程、达芬奇剪辑技能、投稿流程。文档里的路径都按作者的 Mac 写，自己用时换成你的路径。许可证：GPL-3.0。
>
> 2026-11-06 起，原来单独的 [lens-video-script](https://github.com/anvcor/lens-video-script) 仓库并进了这里的 `skills/`，它的提交历史一起保留（`git log 4f56148` 能看到原来的记录）。

## 一期视频的流程

| 步骤 | 谁来做 | 用到的 |
|---|---|---|
| 0. 开题备料：结构图、各对焦距离 MTF、专利页、每支镜头的数据卡和出页命令 | Claude 跑 `tools/prep_assets.py`（Windows + CODE V） | 「开题备料」一节 |
| 1. 开题、逐帧陪写 `文稿.md`；每帧前 `feishu_pull` 收回作者在飞书里的改动 | Claude 陪作者写 | [skills/lens-video-script](skills/lens-video-script/SKILL.md)、「飞书同步」一节 |
| 2. 按 `[图N]` 做 Keynote 页和动画，段落写进演讲者备注 | Claude 调用本仓库的 Keynote MCP | `add_slide` `add_image` `add_text` `magic_move_step` `chapter_card` `set_notes`；[结构图规范.md](结构图规范.md)、[MTF页规范.md](MTF页规范.md) |
| 　在 Windows 上时：先做 PowerPoint 草稿，再到 Mac 上 `import_pptx` 重做 | 同上 | 「Windows」一节、[经验/35之月.md](经验/35之月.md)、[经验/星曜35APO.md](经验/星曜35APO.md)、[经验/思锐AF24.md](经验/思锐AF24.md)、[经验/美科MIX三剑客.md](经验/美科MIX三剑客.md) |
| 　要讲原理、需要东西动起来的片段：另一条路，用 manim 做讲解动画（3b1b 流派，样式和 Keynote 模板分开） | 作者定讲解稿、审分镜和检查图；Claude 拆分镜、算数、写场景、渲染自查、按配音对时 | [manim_3b1b/](manim_3b1b/README.md)、[manim_3b1b/工作流.md](manim_3b1b/工作流.md)、[经验/光学设计方法史_manim.md](经验/光学设计方法史_manim.md)、[经验/光学设计方法史.md](经验/光学设计方法史.md)（整期全流程） |
| 3. 检查效果 | Claude 先自查，再由作者审核 | `view_slide`（把页面渲染成图片给 Claude 看） |
| 4. 导出动画视频 | **作者在 Keynote 里手动导出** | 「视频导出」一节 |
| 5. 配音 | Claude 在作者的 Chrome 里操作火山引擎 TTS，按段落小块合成、测速、拼接；改稿后只重配改过的块（`tools/tts_remap.py`） | [配音.md](配音.md)、`tools/tts_*.py`、`tools/tts_batch.js` |
| 6. 剪辑：按配音铺幻灯片视频 | Claude 调用 DaVinci Resolve 脚本 API | [skills/davinci-slide-edit](skills/davinci-slide-edit/SKILL.md) |
| 　manim 长片：4K60 分段按配音对时，收成 clips.csv + FCPXML 进达芬奇；预告片配乐挑段、卡点 | Claude 出片、收片、生成并核对时间线；作者在达芬奇里配乐、精剪 | 「长片后期」一节、`tools/video/`、[经验/光学设计方法史.md](经验/光学设计方法史.md) |
| 7. 配乐 | 同上 | `skills/davinci-slide-edit/scripts/add_bgm.py` |
| 8. 音量和声道、审片、导出成片 | Claude 在达芬奇界面里设音量和声道，作者审片、导出 | — |
| 9. 字幕 | Claude 按配音原文生成和成片同名的 SRT（不用语音识别） | `skills/davinci-slide-edit/scripts/tts_srt.py` |
| 10. B 站投稿 | Claude 在作者的 Chrome 里填投稿页（视频由作者拖进去），作者确认后投稿 | [投稿.md](投稿.md)、`skills/davinci-slide-edit/scripts/chapters.py`（章节） |
| 11. 图文 | 同一篇文稿压成整篇 docx，小红书用官方长文导入（3:5 卡片、深蓝配色，一篇发完）、知乎导入成文章，Claude 在作者的 Chrome 里填好，作者确认后发布 | [图文发布.md](图文发布.md)、`tools/xhs_longform.py`、`tools/zhihu_docx.py` |

每期做完把经验记进 [经验/](经验/)，下一期开工前先读。

### 两种做画面的方法

| | Keynote / PowerPoint 页 | manim 讲解动画（3b1b 流派） |
|---|---|---|
| 适合 | 产品页、结构图、MTF 页、数据、章节卡 | 讲原理：光线逐面折射、优化一步步下降、参数一变图形跟着变 |
| 样式 | #2C2C2C 深灰模板，中文，Helvetica Neue / PingFang SC，强调红 #FC4B3E | 纯黑底，3b1b 调色板，画面只用英文短标签，Computer Modern 字体 |
| 产物 | .key / .pptx，作者在 Keynote 里导出视频 | 直接渲染出 4K60 的 mp4（按镜号分段，12-09 起正式片一律 4K60） |
| 说明 | 本文件下面的「Keynote MCP」 | [manim_3b1b/README.md](manim_3b1b/README.md) |

两派的样式互不套用。

### 两个 skill 怎么装

- **Claude 网页版 / 桌面版**：设置 > Skills > Upload skill，上传 `skills/` 里打包好的 `.skill`。
- **Claude Code**：技能文件夹要放在 `~/.claude/skills/` 下。可以直接复制过去；也可以先把原来的文件夹移走，再建软链接，这样改仓库就是改技能：

  ```bash
  ln -s /Users/anvcor/Downloads/keynote-mcp/skills/davinci-slide-edit ~/.claude/skills/davinci-slide-edit
  ```

- 改了技能要重新打包 `.skill`，命令见 [skills/README.md](skills/README.md)。

---

# Keynote MCP

让 Claude（或其它支持 MCP 的 LLM）直接在这台 Mac 上的 Keynote 里新建、编辑文稿：加页、写字、放图、做神奇移动动画、做章节卡、写演讲者备注、导出 PDF / 逐页图片 / PPTX。

- macOS + Keynote（App Store 版，已在 macOS 26.3.1 / Keynote 14.4 上实测）。
- **Windows 上改为控制 PowerPoint**：同一个 `server.py`，工具名和参数基本一样，做出 .pptx，再到 Mac 上用 `import_pptx` 转成 .key（见「Windows」一节）。
- 基本功能零依赖：只用系统自带的 `/usr/bin/python3`（3.9 即可）。加构件动画另外需要 keynote-parser，装在本文件夹的 `.venv` 里（见安装第 3 步）。
- **视频不由工具导出**：做完后由你在 Keynote 里审核效果，再手动导出（见「视频导出」一节）。
- 文稿配图也用它导出：`export format=png`。在整条流程里的位置见上面「一期视频的流程」。

## 安装

1. 文件夹放在一个固定位置，当前就在 `/Users/anvcor/Downloads/keynote-mcp`。挪了位置的话，把下面配置里的路径一起改掉。
2. 自检：

   ```bash
   /usr/bin/python3 /Users/anvcor/Downloads/keynote-mcp/server.py --version
   ```

   输出 `0.1.0` 就说明能跑。

3. （加构件动画用，已经装好）在本文件夹建 `.venv` 并装 keynote-parser，约 32 MB：

   ```bash
   /usr/bin/python3 -m venv /Users/anvcor/Downloads/keynote-mcp/.venv && /Users/anvcor/Downloads/keynote-mcp/.venv/bin/pip install keynote-parser
   ```

   服务器会自动用到它，Claude 的配置不用改。没装时其它工具照常可用，只有 `add_builds` / `list_builds` 会提示安装。
4. 第一次真正调用 Keynote 时，macOS 会弹窗问「是否允许 Claude（或终端）控制 Keynote」，点「允许」。点错了的话，到 系统设置 > 隐私与安全性 > 自动化 里把开关打开。不需要辅助功能权限。

### 接到 Claude Code

在终端运行（`--scope user` 表示所有项目都能用）：

```bash
claude mcp add keynote --scope user -- /usr/bin/python3 /Users/anvcor/Downloads/keynote-mcp/server.py
```

想改工作目录或允许修改的目录，加 `-e`：

```bash
claude mcp add keynote --scope user -e KEYNOTE_MCP_ROOTS=/Users/anvcor/KeynoteMCP -- /usr/bin/python3 /Users/anvcor/Downloads/keynote-mcp/server.py
```

装好后在 Claude Code 里输入 `/mcp`，能看到 `keynote` 且状态为 connected 即可。

### 接到 Claude Desktop

编辑 `~/Library/Application Support/Claude/claude_desktop_config.json`。这个文件里已经有 `preferences` 等内容，**不要整份替换**，只在最外层加一个 `mcpServers` 键：

```json
{
  "mcpServers": {
    "keynote": {
      "command": "/usr/bin/python3",
      "args": ["/Users/anvcor/Downloads/keynote-mcp/server.py"],
      "env": { "KEYNOTE_MCP_ROOTS": "/Users/anvcor/KeynoteMCP" }
    }
  },
  "preferences": { "…原来的内容保持不动…": true }
}
```

保存后完全退出并重开 Claude Desktop。

## 按你的习惯做了哪些默认设置

2026-11-03 只读统计了移动硬盘上的 78 份 Keynote 文稿（6535 页）和 47 个导出视频，工具的默认值按统计结果设置：

| 你的习惯（统计结果） | 工具里的对应 |
|---|---|
| 65 份用 Basic Black，背景单独改成深灰 #2C2C2C | 默认从你每期的初始文件 `KEYNOTE动画模板` 新建（见下一节）。脚本不能设背景色，新页靠「复制前一页再清空」继承深灰背景 |
| 全部 1920×1080，字体 Helvetica Neue；常用字号：标题 50，正文 24 / 32 / 34 | 说明里要求标题、正文用文本框加在空白页上 |
| 95% 的转场是神奇移动，时长以 0.5 秒为主（其次 0.8 秒），全部点按换页 | `add_slide`、`chapter_card` 默认 0.5 秒神奇移动；`magic_move_step` 默认 0.5 秒 |
| 两页内容之间通常夹一张空白页 | `add_slide` 默认就是加这种空白页 |
| 章节卡：编号「一」76 号、标题 71 号，两个白色居中文本框，前后夹空白页 | `chapter_card` 按这个样式做 |
| 4767 个对象构件动画，主要是线条描绘（2803 个）和文字逐字淡入移动（1827 个）；通常每页第一个点按、其余与上一个同时 | `add_builds` 直接把这两种动画写进文件，出场方式默认按你的习惯 |
| 演讲者备注：6535 页里一条都没有 | 备注只在需要记录 `[图N]`、`[动画]` 时用，可以在交付前清掉 |
| 导出视频：3840×2160、60fps、HEVC 或 H.264，文件名「<课题>动画1-<页数>.mov」，平均每页约 3.8 秒 | 由你手动导出 |
| 课题文件夹里放：.key、导出视频、`配音音频/`（或 `音频/`，1.mp3、2.mp3…）、`Cover/`、`产品样图/`、`白底图/`、`实拍样图/`、`zmx/`、专利 PDF；耳机评测另有 `LoopBack/` | 新课题建议在 `~/KeynoteMCP/<课题>/` 里按同样结构放 |

## 初始模板（KEYNOTE动画模板）

新文稿默认是你每期的初始文件的副本。项目里放的是 `templates/KEYNOTE动画模板.key`，从 `~/Documents/项目素材/KEYNOTE动画模板.key` 复制而来（2025-07-27 版），原文件没有改动。

| 页 | 内容 | Claude 怎么用 |
|---|---|---|
| 1–11 | 深灰空白页 | 直接当内容页或页间空白页用，不够就 `add_slide` |
| 12 | 纵向像差图（5 条波长曲线，线条描绘） | 复制这页，改 F 值、品牌、型号等文字 |
| 13 | 同一张图加色焦移宽度标注（如 67μm），和 12 之间神奇移动 | 同上 |
| 14 | FFT MTF vs Field（10/20/40/80lp/mm、子午/弧矢、MTF 50% 线；曲线线条描绘、图例逐字淡入移动） | 同上 |
| 15 | 开场封面：品牌标志 +「Or」+ 大字型号 + 镜头大图 | 改型号，F 值数字用 `highlight` 标红 |
| 16 | 光学结构图：镜片形状 + 光线（线条描绘） | 改标题 |
| 17 | 镜片形状素材 | 拼结构图或做神奇移动过渡 |
| 18 | 产品介绍页（来自松若85 第 4 页） | 用 `product_card` 生成，不要手改 |

- `create_presentation` 会把 `templates/KEYNOTE动画模板.json` 里的这份说明（每页是什么、哪些文字对象可以改）一起返回给 Claude。
- 改文字时，F 值数字可以用 `highlight` 标成你的红色 #FC4B3E。
- 复制样例页时，页上的构件动画会一起保留。
- **曲线**：MTF 图（第 14 页）的曲线可以用 `trace_mtf` 按 Zemax 导出图自动描（见下一节）；纵向像差图和光路图的曲线脚本还改不了形状，仍由你描。标题里的「β=…」是公式图片，改不了数值。
- 做完后，Claude 会删掉没用到的样例页和多余的空白页。
- 你更新了初始文件以后，把新版复制到 `templates/KEYNOTE动画模板.key` 覆盖旧的；页的顺序有变化的话，同时改一下旁边的 `.json` 说明。也可以用环境变量 `KEYNOTE_MCP_TEMPLATE` 指向别的模板。

## 参考素材：近期成品文稿

`references/` 里放着你近期的 8 份成品（2026-04 到 2026-09：仿真网站、老蛙 AF35MC、AFUL P8s、公差杂谈、松若85、水月雨流星、美科85MIX2、徕卡 AA 镜头设计），从移动硬盘复制而来，原稿没动。

- `list_references` 列出每份的页数、各类页面在第几页（章节卡、FFT MTF 图、纵向像差图、频响图、产品介绍页、曲线/结构图……）、每页的主要文字，还能把缩略图目录（`目录图.jpg`，用 .key 里自带的缩略图拼成）作为图片给 Claude 看。
- 要细看某页，就用 `open_presentation` 打开那份文稿。它不在允许修改的目录里，会自动复制一份再打开。
- 加了新成品后，用 `list_references rebuild=true` 重新生成目录。
- 仓库里只放目录（`references/catalog.json`、各课题的 `目录图.jpg`）和压缩包，原画质的 .key 只留在本机 `references/`。
- `materials/key/` 和 `materials/pptx/` 里是每份成品的 .key，以及用 Keynote 导出的 .pptx（给 Windows 上的 PowerPoint 用）。
  - **图片压缩过**：这些文稿 80% 以上是 JPG 照片，无损压缩只能小 1%，所以打包前把文稿里的大图长边限制在 2560 像素、JPG 质量 80，PNG 保留透明通道。P8S 从 75 MB 降到 14 MB，画质对照检查过，Keynote 正常打开。
  - 8 份 .key 合计 1.1 GB、8 份 .pptx 合计 1.1 GB，压完一共 284 MB，每个压缩包都不到 30 MB，Windows 自带解压就能打开（清单见 `materials/说明.md`）。以后超过 95 MB 的会切成 `.zip.001`、`.zip.002`……（GitHub 单个文件上限 100 MB），用 7-Zip 打开 `.001`。
  - 重新打包：`.venv/bin/python -m keynote_mcp.pack_materials`。

## 产品介绍页和字幕区

**字幕区**：你的文稿里有一条横向参考线在 y=1000，下面是字幕位置。工具的版式都在这条线以上。加对象、改对象时，只要有东西的底边低于 y=1000，结果里会给出警告；`get_slide` 也会列出越线的对象。

**产品介绍页**（视频前段那种）用 `product_card`：

- 版式照搬「松若85动画」第 4 页，已作为第 18 页复制进项目模板。复制时用的是本机副本，原稿没动。左侧标签原来是一个组合，脚本改不了里面的文字，所以在模板里取消了编组。
- 每款产品给：产品图、产品名、标签文字（`Since 2026.07.08` 或价格）。
- **产品图用你在 Photoshop 抠好的透明 PNG**。它们就在项目文件夹的「白底图」「白底产品样图」等文件夹里，工具直接读取，不做自动去背景（Keynote 和系统的自动去背景会留白边）。如果给的是不透明的白底图，图照样放上去，但结果里会提示先去 Photoshop 抠图；找不到抠好的图时，Claude 应该先问你。
- 排版：
  - 1 款居中；2 款左右并排（中心 x=537 / 1321），中间一条箭头。
  - 产品图等比缩放、底边对齐；产品名 38 号；灰色圆角标签（#5E5E5E，圆角 15，文字 26 号）按文字长短自动加宽。
- 产品名里可以用 `highlight` 把 F 值标红。

## 按 Zemax 图自动描 MTF 曲线

你平时的做法：把 Zemax 导出的「FFT MTF vs. Field」图当底图放在图表页最底层，对齐坐标轴、透明度设为 0，再用钢笔沿着曲线描。`trace_mtf` 把这一步自动化了：

1. 用这一页最底层的旧底图，加上它的位置和识别出的坐标轴，算出图表在页面上的「数据框」。
2. 识别新的 Zemax 图：
   - 按 Zemax 的默认颜色区分 6 个频率；
   - 连成长线段的是子午实线，零散小点是弧矢点线；
   - 视场 0 附近被实线盖住的点线，用实线的数值补上。
3. 把数据换算进数据框，拟合成平滑的贝塞尔曲线，每条约 7 到 18 个节点，和数据的最大偏差约 1 到 3 点。
4. 按颜色（10/20/40/80/160/320 线对）和虚实，写进这一页现成的曲线。颜色、粗细、虚实和线条描绘动画都不变。
5. 底图换成这张新图，按坐标轴对齐，透明度保持不变，方便你对照检查。

**核对过**：用 85MIX2 第 43 页的同一张 Zemax 图自动描，和你手描的曲线相比，子午实线平均差 0.7 到 1.8 点（整页宽 1920 点）。

**用法**：复制模板第 14 页（或任何一张已有的 MTF vs Field 图表页），对 Claude 说「用这张 Zemax 图描第 N 页」。

- 模板这页只有 10/20/40/80 四组曲线，160、320 会列在 `not_on_slide` 里跳过。
- 镜头的最大视场不是 21.6 mm 时，传 `x_max`，并把横轴刻度文字改掉。
- `read_zemax_mtf` 只读出数值（中心、0.5、0.7 视场和边缘，也可以存整条曲线的 CSV），写稿引用数据时用。
- 改之前自动备份到 `.cache/描曲线前备份/`。
- 目前只支持 Zemax 的 FFT MTF vs Field 图；纵向像差、光路图等还是手描。

### .key 文件里一条曲线是怎么存的

你用钢笔画的每条曲线，在 .key 里是一个「形状」对象，由四部分组成。以 85MIX2 第 43 页 80 线对子午黄线为例：

| 部分 | 内容 | 例子 |
|---|---|---|
| 外框 | 左上角位置、宽高、旋转角度。曲线先按未旋转的外框存，再绕外框中心转过去 | (293.7, 377.8)，1384.2 × 212.9，351.67° |
| 路径（可编辑贝塞尔） | 一串节点，每个节点 = 节点位置 + 进入控制柄 + 离开控制柄 + 类型（尖角或平滑）。坐标相对外框 | 13 个节点；第 2 个在 (159.8, 3.2)，控制柄 (106.6, −0.9) / (203.9, 6.6)，平滑 |
| 样式 | 线条颜色、粗细、虚实，存在可共用的样式对象里 | #fff056，2 点，实线 = 子午 |
| 构件动画 | 独立的动画对象，按编号指向这条曲线 | 线条描绘 |

`trace_mtf` 只改路径和外框（旋转归零），另外三部分原样保留。

## 文件放在哪、怎样保护原稿

- **工作目录**默认是 `~/KeynoteMCP`（`KEYNOTE_MCP_ROOTS` 里的第一个目录）。新建的文稿、没指定位置的导出都放在这里。
- **只能在允许的目录里保存和导出**。允许的目录由 `KEYNOTE_MCP_ROOTS` 设置，多个目录用冒号 `:` 分隔，默认只有 `~/KeynoteMCP`。
- **移动硬盘上的原稿不会被改**：
  - `open_presentation` 打开允许目录之外的 `.key`（比如 `/Volumes/移动硬盘/…`）时，会先复制到 `~/KeynoteMCP/副本/`，再打开副本。
  - 你自己在 Keynote 里开着的原稿，工具只能读、不能改。
  - 审核满意后，用不用副本替换原稿由你决定。
- 副本放在本机磁盘上，也就避开了 exFAT 盘上自动保存副本越堆越多的问题。复制前会检查剩余空间。
- 新建文稿时会立刻保存到指定路径。否则 Keynote 会自动把它存成 iCloud 云盘里的「Untitled.key」。

## 工具一览

| 工具 | 作用 |
|---|---|
| `keynote_status` | Keynote 是否在运行、开着哪些文稿、哪些受保护、允许写入的目录 |
| `list_themes` | 可用主题 |
| `create_presentation` | 新建并保存文稿：默认从你的初始模板 KEYNOTE动画模板 新建，也可以用 `theme` 指定 Keynote 主题 |
| `open_presentation` / `save_presentation` / `close_presentation` | 打开（必要时先复制）、保存或另存、关闭 |
| `import_pptx` | 把 .pptx 转成 .key（原文件不动）：平滑转成神奇移动，逐页列出 `[图N]`、`[动画]` 说明、PPT 转场和动画，以及 Mac 上缺的字体 |
| `get_deck` | 整份文稿：每页版式、标题、对象数、备注（含 `[图N]`）、转场 |
| `get_slide` | 某页所有对象：编号、类型、位置、尺寸、文字、字体字号颜色、图片文件、透明度 |
| `view_slide` | 把某页渲染成图片返回给 Claude，附对象列表 |
| `add_slide` / `duplicate_slide` / `delete_slides` / `move_slide` / `set_slide` | 页面操作。`add_slide` 默认复制前一页再清空，保留深灰背景 |
| `add_text` / `add_image` / `add_shape` / `add_line` / `add_table` | 加对象（不给位置就居中） |
| `update_item` / `delete_items` | 改对象（移动、缩放、旋转、透明度、改字、换图、锁定；`highlight` 把一段文字标红）、删对象 |
| `set_notes` | 写演讲者备注 |
| `sync_notes_from_script` | 读 `文稿.md`，把每个 `[图N：…]` 后的段落写进对应页的备注 |
| `feishu_pull` | 把作者在飞书里改过的现稿同步回来（飞书为准）：按图N 对帧，重写 `文稿.md` 和备注，报告他改了哪几帧、怎么改的。见下文「飞书同步」 |
| `frame_status` | 对账：每个图N 的页号，以及 `文稿.md`、备注、飞书三处是否一致（只读，不用浏览器） |
| `set_transition` | 转场：神奇移动、溶解等 40 多种，时长、延迟、自动或点按 |
| `add_builds` | 加构件动画：线条描绘、逐字淡入移动、擦除（从左往右，给曲线层）；出场方式可选点按、与上一个同时、在上一个之后 |
| `list_builds` | 列出每页已有的构件动画 |
| `trace_mtf` | 按 Zemax FFT MTF vs Field 导出图自动描曲线，写进图表页现成的曲线并换好底图 |
| `product_card` | 产品介绍页：Photoshop 抠好的产品图 + 产品名 + 灰色标签（日期或价格），1–2 款 |
| `list_references` | 近期成品文稿的目录：每页类型、文字、缩略图目录 |
| `read_zemax_mtf` | 只读出 Zemax MTF 图里的数值，可存 CSV |
| `magic_move_step` | 一步神奇移动：复制当前页 → 改新页上的对象 → 原页转场设为神奇移动 |
| `chapter_card` | 章节卡：空白 → 编号 + 标题（76 / 71 号，白色居中）→ 空白，0.5 秒神奇移动 |
| `image_slides` | 一批图片直接生成一组页 |
| `export` | PDF（可带备注）、逐页 PNG/JPEG/TIFF、PPTX；可以只导出指定页 |

坐标单位是点，原点在左上角；页号和对象编号都从 1 开始。删除对象后，后面对象的编号会前移。

## 用法示例（对 Claude 说）

- 「在 ~/KeynoteMCP 新建一份黑底的《美科50F1.4动画》，第一页写标题。」
- 「第 5 页放这张结构图 `/Users/anvcor/…/layout.png`，宽 1200，下面加一行白色说明。」
- 「把第 5 页做成神奇移动：结构图缩到左边，说明淡出，右边写『4 组 7 片，尾部一片非球面』。」
- 「在第 8 页后面插一个章节卡『二 性能仿真与测量』。」
- 「按 `美科50F1.4/文稿.md` 把每段写进对应页的备注，先预览对应关系。」
- 「导出第 5 到第 9 页的 PNG，给图文版当配图。」

lens-video-script 里每段前的 `[图N：…]`，可以直接作为页的备注开头。`sync_notes_from_script` 默认就是按备注里的 `[图N]` 标签去对应页。

## 开题备料：`tools/prep_assets.py`

协作的节奏是「制图然后写文段」：每一帧要一张图，段落里要几处数字。以前图是写到哪一帧才临时出，数字临时去 CODE V 里查。现在课题卡一定，先把能算的素材一次做齐（Windows + CODE V，专利页要 PyMuPDF）：

```
python tools/prep_assets.py init  <课题文件夹>   # 扫 .len、专利 PDF → assets.json 草稿（跳过 _TR / _tol 公差版）
python tools/prep_assets.py build <课题文件夹>   # 每支镜头一个 CODE V 会话；--only 只重做某几支，--no-mtf 只要数据卡和结构图
```

`assets.json` 里每支镜头一行：`id`（短名，如 `meike58f12`）、名字、`.len`、`role`（`main` 主角 / `compare` 对比，只出结构图和数据卡）、专利 PDF，可选 `rim`（结构图轮廓，见下文「镜头结构图」：不写 = `both`，两版都出 + 对比图；作者选定后写 `codev_et` 或 `codev`）。`build` 的产物：

| 文件 | 内容 |
|---|---|
| `assets/layout/<id>_layout*.svg/png/dxf`、`<id>_cv_layout*`、`<id>_layout_compare.png` | `export_lens_layout` 的结构图，所有镜头同一 px/mm、像面对齐，直接能并排比；CODE V 原样 + 边厚 ≥ 1 mm 版、CODE V 原样版（`_cv`）和两版上下对比图 |
| `assets/mtf/<id>_MTF_vs_Field_<位置>.png` + `_data.txt` | 主角镜头每个对焦位置（`.len` 的 ZOOM 位置和标题）的 MTF vs Field，作者的 VOD 光谱 |
| `assets/patent/<专利号>_p<k>.png` | 专利首页和附图页（图片占比大、文字少的页） |
| `assets/facts.json` | 一次 `LIS` 解析出的数据卡：片组、胶合、保护玻璃、每片玻璃的 nd / νd（由 LIS 的折射率表算）、ED（νd≥75）、高折射率（nd≥1.9）、非球面面号、压铸料猜测；对焦组（按 ZOOM 里变化的间隔切分）和每个位置的移动量；每个位置的物距（物→S1、物→像面）、倍率、焦距、工作 F 数、半视角、入瞳；MTF 在 0 / 0.5 / 0.7 / 1.0 视场的 S / T |
| `素材清单.md` | 上面的数据卡排成表；每支镜头有哪些图；能直接跑的出页命令（`layout_pages.py` 的 `--groups` / `--focus` 已算好，`datasheet_page.py`，每个位置的 `mtf_vs_field_page.py`）；「待补」：作者的抠图、发布日期 / 价格、官方 MTF、样张、实测 |

写稿时数字先查 `素材清单.md`，图先找 `assets/`。这些数字都来自还原模型，正文里写「还原推定」。厂商规格、价格、发布日期不在这里，要问作者。

**产品抠图**（`tools/cutout.py`，用开源的 [PhotoCraft](https://github.com/storytold/photocraft)，路径用环境变量 `KMCP_PHOTOCRAFT` 指定，默认 `E:\PhotoCraft\0.20.1\photocraft-cli.exe`）。镜头没有现成抠图时，`build` 会把 `白底图/src*/` 里按镜头名匹配到的原图抠成 `白底图/<镜头名>_<k>_photocraft.png`，旁边出一张贴在 #2C2C2C 上的 `_preview.jpg` 用来检查边缘：

| 模式 | 什么时候用 | 做法 |
|---|---|---|
| `white` | 四角是白色的影棚白底图（自动识别） | 从四角用魔棒选背景，扩 2 px，只在选区里把白色转成透明（镜头上的白字和高光保留），去 1 px 色边 |
| `ai` | 其它背景，先试这个 | `layer.removeBackground`（选择主体），先在四周加画布余量，避免主体碰边时边缘被切平 |
| `object` | 背景杂乱（店里、展会的手机照），`ai` 把海报、盒子也留下了 | `product_photos` 里给这张图写 `rect`，或单跑时加 `--rect x,y,w,h`：在框内用对象选择；被主体包住的小洞（相机上的白字）用原图补回 |

每种模式最后都会去掉孤立的淡噪点，再裁掉透明边。作者自己的抠图排在 PhotoCraft 抠图前面，下载的官网图排最后、只当占位。

## 飞书同步：`feishu_pull` / `frame_status`

协作的节奏是「agent 做页、写一段 → 作者在飞书里改」。同一段文字因此有三份：飞书、`文稿.md`、演讲者备注。以前靠 agent 记得手动同步，常常跟不上。2026-12-05 在《美科MIX三剑客》里核对：26 段里有 10 段 `文稿.md` 还是旧稿，备注只有 3 段和飞书一致（图13 备注 506 字，飞书里作者压到了 88 字）。现在规定**飞书是正文的唯一定稿**，另外两份都从它同步。

**读飞书不滚动、不导出**：飞书新版文档（docx）的编辑器在内存里有整篇文档的块模型（`window.PageMain.blockManager.rootBlockModel`）。一段 js 一次读完：每段文字、每张图的文件名、标题。

**流程**（任何 agent、任何浏览器工具都一样）：

1. 调 `feishu_pull(script_path=文稿.md, document=文稿)`。服务在 `127.0.0.1` 的随机端口起一个接收端，返回一段带端口和随机 token 的 js。
2. agent 用自己的浏览器工具，在作者的飞书标签页里执行这段 js：Claude 用 Claude in Chrome 的 `javascript_tool`，其它 agent 用 chrome-mcp-agent 一类。js 把文档 POST 回接收端（带 CORS 和 `Access-Control-Allow-Private-Network`），正文不经过 agent 的上下文，返回「OK：已收到…」。
3. 再调一次 `feishu_pull`。它把飞书的块切成帧（一张或连续几张图 + 后面的段落，一级标题是章节），和 PPT 备注里的 `[图N]`、`文稿.md` 的图号做全局对齐：
   - 按顺序对，用字符二元组的包含率纠正插入和删除的帧；
   - 作者把段落删短，仍然认得出是同一段。
4. 结果：
   - 重写 `文稿.md`，旧版备份到 `feishu/history/`，原始 JSON 存为 `feishu/doc_latest.json`；
   - 改写对应页的备注，写在原来放段落的那一页。第一行 `[图N…]` 和 `[动画]` 行保留，内容没变的页不动；
   - 报告 `author_edits`（作者改了哪几帧，删「…」/ 增「…」/ 改「…」→「…」）、`new_in_feishu`（作者自己加的帧，`文稿.md` 里先记成 `[图?：…]`，定了图号后用 `assign` 指定）、`not_in_feishu`（不会从 `文稿.md` 里删掉）。

`frame_status` 不用浏览器：对比 PPT、`文稿.md`、备注和上次拉取的飞书，只列有问题的帧，再给一行「图号:页号」对照，用来代替交接文档里手写的页码表。

飞书里的图片名不当图号用。作者自己导出的图片名可能和图号对不上，比如《美科MIX三剑客》里 `fig06.png` 是图7。只有 keynote-mcp 上传时起的 `kmcp-fig-N.png` 会直接当图号。测试：`python test/test_feishu.py`。

**写进飞书**（作者 2026-12-05 起的要求：每一帧做完、自检没问题就自动贴进去，有问题先改再贴）：

- **格式**：图和段落交替，不写 `[图N]` 行；图是这一帧第一页的 1920×1080 PNG，文件名 `kmcp-fig-N.png`。
- **章节标题**：一级标题 + 居中对齐，不加背景色（作者截图核对过，《美科MIX三剑客》的「一 / 二 / 三 MEIKE AF … MIX」都是这样）。标题文字和 `文稿.md` 的 `##` 节标题、PPT 的 `chapter_card` 一字不差。做法：文末段落结尾回车得到空行 → 在 `document.activeElement` 上 dispatch 一个 paste，`clipboardData` 里放 `text/html` 的 `<h1>标题</h1>` 和 `text/plain` → 它变成一级标题 → 光标还在标题里时按 ctrl+shift+e 居中。用块模型核对：`rootBlockModel.children` 最后一块 `type === 'heading1'`、`snapshot.align === 'center'`。`<h1>` 里写的 `style="text-align:center"` 会被飞书丢掉，居中只能靠快捷键或工具栏。
- **贴图 + 段落**：JS Range 把光标放到最后一段最后一个文字节点末尾（先确认光标后面没有字符，`focus({preventScroll: true})`，否则页面会跳到文首）→ paste 图片文件（隐藏 file input + `file_upload` 传进页面）→ 等几秒，光标会落在图后的新空块里 → paste `text/plain` 段落。
- **作者也在改**：他的光标是段落里一个 `contenteditable=false` 的名字标签（`.sync-cursor-name`），读文字前去掉它；他在哪一段就不动那一段，只在文末追加，追加前确认最后一块仍是上一帧的段落。贴完页面显示「已经保存到云端」，再 `feishu_pull` 一次，新帧对上图号才算完。
- **贴之前先 `tools/cpu_yield.ps1 boost`，贴完 `restore`**（Windows）。agent 的飞书标签页在一个不在前台的 Chrome 窗口里，Chrome 会把这种标签页的渲染进程设成 **Idle** 优先级。机器被别的批处理占满时（2026-12-06：ZoomCam 批处理 + 两个 CODE V 引擎 + OpticStudio，16 核 100%），飞书页面主线程一卡就是 1–8 秒，`javascript_tool` 连 `performance.now()` 都 45 秒超时，一帧贴了 21 分钟。实测：把批处理降到 BelowNormal 没用（仍高于 Idle）；把 Chrome 渲染进程提到 Normal，卡顿降到 0.2 秒以内，批处理不用减速。`boost` 把所有 Idle / BelowNormal 的 Chrome 渲染进程提到 Normal（后台空闲标签页几乎不占 CPU，一起提不用找是哪个进程），`restore` 逐个改回原值；忘了 `restore` 的话 15 分钟后自动恢复。`-Batch` 会同时把 zoomcam.js / codevm 降到 BelowNormal，一般用不上。不停、不杀任何进程。
- **页面还是卡死时**：连续两次很小的 js 都超时，就直接刷新标签页（`navigate` 同一地址，内容早已存到云端），不要一直试。超时的调用其实执行了，重试前先用只读的小 js 确认状态，贴图前设一个 `window.__pastedN` 标志防止贴两次。刷新后：① 重新定义页面里的辅助函数；② 把 `.bear-web-x-container` 滚到底，文末的段落才有 DOM（飞书是懒渲染的）；③ 先在最后一行末尾真实点击一次（坐标用 js 取最后一行的 rect），编辑器才接受合成的 paste，不点的话第一次贴图毫无反应。

## 动画：能做什么、不能做什么

- **能做**：所有转场，包括神奇移动和溶解；对象的位置、尺寸、旋转、透明度、文字、换图。你 95% 的转场是神奇移动，这部分都能用脚本完成。
- **构件动画**：Keynote 的脚本接口里没有这一项，而你用得很多（74 份文稿里 4767 个）。`add_builds` 绕开了这个限制，直接把动画写进 .key 文件：
  - 支持你最常用的两种：线条描绘（`line_draw`）和逐字淡入移动（`fade_move`），合计占你全部动画的 97%。图片上的淡入移动会自动用 Keynote 给图片用的那一种（`apple:fade and move`）。
  - 还有擦除（`wipe`，从左往右，默认 3 秒），给 `tools/chart_layers.py` 拆出来的曲线层用：CODE V 的 MTF 图拆成底图 + 曲线原像素，翻页时只有坐标轴，点按后曲线从左往右擦出来。做法见 [MTF页规范.md](MTF页规范.md)「曲线擦除动画」。
  - 写法照搬你自己文稿里的数据结构。实测 Keynote 能打开、重新保存后动画还在；导出的测试视频里，线条确实是一点点画出来的，文字从左侧淡入滑进来。
  - 过程是保存、关闭、写入、重新打开文稿，改之前自动备份到工作目录的 `.cache/加动画前备份/`，保留最近 10 份。
  - 其它效果（飞入、溶解、退出动画等）还没做，需要时在 Keynote 的「动画」面板里手动加。复制带动画的页时动画会保留。
  - 依赖 keynote-parser 对 Keynote 文件格式的解析，目前支持到 Keynote 14.5。Keynote 大版本更新后，要等 keynote-parser 跟进。
- **形状填充色**：脚本接口里是只读的，需要色块时用图片或模板里现成的形状。

## 视频导出

默认由你在 Keynote 里审核后手动导出：文件 > 导出到 > 影片。你过去的设置是 3840×2160、60fps；回放选「自动播放」，每页停留时间按习惯设（例如 3 秒）。

工具里保留了自动导出视频的代码，默认关闭。确实需要时，在配置的 `env` 里加 `KEYNOTE_MCP_ALLOW_MOVIE=1`，`export` 就会多出 `format=movie`。这台机器上实测过的结论：

- 自动转场的页停留时间等于转场延迟；点按换页的页停留时间由 `slide_seconds` 指定（不指定时 Keynote 默认 5 秒）；转场时长另外加上，最后一页的转场也算在内。按这个规则推算的时长和实际视频只差 1–2 帧。
- 自动导出时会在视频旁边写一份 `.slides.json`，记录每页在视频里的起止时间和对应的图号，可以给达芬奇对位用。
- Keynote 只在 `resolution=native`（按文稿原始尺寸导出）时使用指定的编码（HEVC、ProRes）；4K 预设一律是 H.264。

## 长片后期：`tools/video/`

《光学设计方法史》（2026-12）整期画面用 manim 做，配音按章整段配，成片在达芬奇里拼。从那一期项目里收进来的通用脚本，路径和那一期写死的结构都改成了参数，每个都在那一期的数据上跑过、结果和原脚本一致。来龙去脉见 [经验/光学设计方法史.md](经验/光学设计方法史.md)。都用装了 numpy / scipy / PyAV / Pillow 的 Python（manim 的 venv 就行），PyAV 在 Git Bash 下可能崩，放 PowerShell 里跑。

**镜头和成片**

```
python -X utf8 tools/video/hold_scan.py preview_2.mp4 shot_times.csv --seg 2 --out hold_2.csv
python tools/video/grab_still.py 4K分段.mp4 stills/A-S01.png [--before 旧图.png] [--size 1920x1080]
python tools/video/grab_still.py --check stills
python -X utf8 tools/video/collect_sections.py --times shot_times.csv --seg 2 --out E:\proj\final_4k\2_ch1 E:\proj\animation\ch1_method\media
python -X utf8 tools/video/fcpxml.py clips full.fcpxml --seg "final_4k/1_opening_clips.csv;配音/1.mp3;开场" --seg "final_4k/2_ch1_clips.csv;配音/2.mp3;第一章"
python -X utf8 tools/video/fcpxml.py check full.fcpxml --seg ... --probe
<otio venv>\Scripts\python.exe -X utf8 tools/video/verify_fcpxml.py otio full.fcpxml
python -X utf8 tools/video/verify_fcpxml.py filmcraft full.fcpxml --frames 5,600,3000 [--cli filmcraft-cli.exe]
```

- `hold_scan.py`：读一条已经按镜头起点对齐的预览，逐镜量镜尾静止秒数和黑场秒数，列出静止 ≥ 5 s、黑 ≥ 0.8 s 的镜头。用来查“旁白还在念、画面已经停了或黑了”。
- `grab_still.py`：从一段分段视频里挑“停住、信息最全、不是黑场”的一帧存成截图（飞书配图用）。不按固定时刻取，取完自查亮度，黑图不写。
- `collect_sections.py`：把 manim `--save_sections` 出的分段按镜头表（shot, start, dur）硬链接进一个文件夹（`NNN_<镜号>.mp4`），写 clips.csv（起点帧、分段帧数、槽长）。某个类重渲后要重跑；只换不对的链接，被占用的文件列出来。
- `fcpxml.py`：clips.csv + 配音 / 配乐 → FCPXML 1.9。V1 每镜按起点帧放，分段比槽短 1 帧时补一个 `+1f` 末帧延长，不留黑帧；`--seg` 里音频写成 `路径[@源入点秒][#轨]`（配乐 `#-2`）。写完自动用独立解析器逐个片段核对。也能当库用（`Doc` / `Timeline` / `load_placements`）。
- `verify_fcpxml.py`：用 OpenTimelineIO 和 FilmCraft（无界面 `filmcraft-cli`，路径用 `--cli` 或环境变量 `FILMCRAFT_CLI`）再读一遍，FilmCraft 还会抽几个时刻渲成图和源帧比。

**预告片配乐**

```
python -I tools/video/bgm_pick.py features <音乐目录> <缓存目录>
python -I tools/video/bgm_pick.py spec > my_spec.json        改成这一支预告的节拍（冷开头、旁白段、推进、高点、片名落点）
python -I tools/video/bgm_pick.py score <缓存目录> --spec my_spec.json
python -I tools/video/bgm_mix.py --music 曲子.flac --piece 0:end:93.75 --vo 旁白轨.wav --vo-csv edl.csv --land 82.367 --video 粗剪.mp4 --out try05
python -I tools/video/beatmap.py 曲子.flac --start 82 --end 194.4 --out beats.json
```

- `bgm_pick.py`：一批曲子提响度、起音、色度，按想要的响度起伏滑窗打分（也试同一首拼两段），列出入点。只用来把几十首筛到几首，最后靠听。
- `bgm_mix.py`：出一版试配：摆曲子、让最强的起音落在片名切点、淡入淡出、归一到 −14 LUFS、旁白处压低 11 dB（空隙小的两句并成一段）、−1 dBFS 限幅，套回预览视频；报告旁白比音乐高多少。
- `beatmap.py`：拍长、拍点、局部速度、拍子候选、重音、织体变化。拍点做直线拟合当拍网格，剪点卡在网格上。小节线要结合低音换和弦和试听定，脚本给的拍子只作参考。
- `audio_util.py`：上面三个共用的解码、K 计权、积分响度、限幅、压低包络。

另外：`tools/tts_remap.py`（改稿后按文字相同把已合成的块搬到新块号，只重配改过的）；`manim_3b1b/raster.py`（地形 4K 不出锯齿）、`manim_3b1b/crop_guard.py`（扫描页裁切不切字），见 [manim_3b1b/README.md](manim_3b1b/README.md)。

## Windows

**Keynote 没有 Windows 版**，也不能把 Keynote.app 拷到 Windows 上运行：它是 macOS 专用程序，依赖 80 多个 macOS 系统组件。几条替代路线的评估见 [方案.md](方案.md)。有两条可行的路：

**路线一：Windows 上用 PowerPoint 创作，Mac 上重制 .key**（推荐，不需要 SSH，详见 [方案.md 第 4.1 节](方案.md)）

1. 在 Windows 上运行同一个 `server.py`：它检测到 Windows，就改用 PowerPoint 后端（`keynote_mcp/ppt_tools.py`，通过 COM 控制本机的 PowerPoint）。Claude 照常调用 `create_presentation`、`add_slide`、`magic_move_step`、`chapter_card`、`set_notes` 这些工具，做出 .pptx。
2. 交给 Mac 前打包：项目文件夹里写一份交接说明（页面清单、素材、待确认事项，范例见 [经验/35之月.md](经验/35之月.md) 第 6 节），用 `python tools/extract_svgs.py xxx.pptx svg` 把 PPT 里的 SVG 结构图连同位置导出来（Keynote 导入 pptx 不保留 SVG），再用 `python tools/images_manifest.py xxx.pptx . images_manifest.csv "<frame_status 的图号:页号>" --last <最后一页正片>` 列出每张图的原图文件和被 PowerPoint 压缩过的图。把整个项目文件夹放进 Mac 的 `~/KeynoteMCP/`。
3. 对 Claude 说「用 import_pptx 导入 xxx.pptx」。工具会转成 .key，平滑自动变成神奇移动，再按 `[动画]` 说明和 PPT 里记下的进入动画逐页重做、同步备注；SVG 渲染成 PNG 放回原位，压缩过的图片换回原图。
4. 人工精修后手动导出视频。

每一期做下来的协作经验（会话分工、作者的反馈习惯、新页面做法、PowerPoint 的坑）记在 [经验/](经验/) 里，下一期开工前先读。

### Windows 上的 PowerPoint 后端

2026-11-03 在 Windows 11 + Microsoft 365 PowerPoint（16.0）+ Python 3.11 上实测，`test/e2e_test_win.py` 全部通过。

**安装**

1. 装 Microsoft PowerPoint，以及 Python 3.9 以上版本。
2. 安装依赖：`python -m pip install pywin32 pillow`。pywin32 用来调 COM，Pillow 用来缩放页面图片和识别 Zemax 图。
3. 自检：`python E:\Download\keynote-mcp\server.py --version`，输出 `0.1.0` 就说明能跑。
4. 接到 Claude Code，在终端运行（`KEYNOTE_MCP_ROOTS` 用分号分隔，第一个是工作目录）：

   ```bash
   claude mcp add keynote --scope user -e "KEYNOTE_MCP_ROOTS=E:\KeynoteMCP;E:\Download" -- E:\Python\python.exe E:\Download\keynote-mcp\server.py
   ```

   没有 `claude` 命令行（只用桌面版）时，在 `%USERPROFILE%\.claude.json` 的 `mcpServers` 里加同样的内容：

   ```json
   "keynote": {
     "type": "stdio",
     "command": "E:\\Python\\python.exe",
     "args": ["E:\\Download\\keynote-mcp\\server.py"],
     "env": { "KEYNOTE_MCP_ROOTS": "E:\\KeynoteMCP;E:\\Download" }
   }
   ```

   重开会话后，能看到 `keynote_status` 这些工具就说明接上了。允许目录里加上 `E:\Download`，课题文件夹里的 .pptx 就能直接改；其它位置的文稿会先复制一份再打开。

**和 Mac 版一样的地方**

- 页面 1920×1080 点（26.667×15 英寸），坐标数字和 Keynote 文稿一致。导入 Keynote 后就是 1920×1080，不会变成 960×540。
- 默认从 `templates/KEYNOTE动画模板-PPT.pptx` 新建。这份模板由 `python -m keynote_mcp.ppt_template` 从 85MIX2 的导出 pptx 生成：85MIX2 的第 97–103 页就是 Keynote 模板的样例页，第 8 页是两款产品介绍页。页序、样例页内容和对象编号都和 `KEYNOTE动画模板.key` 一致：1–11 页空白，12 纵向像差，13 色焦移标注，14 FFT MTF vs Field，15 封面，16 结构图，17 镜片形状，18 产品介绍页。
- 加页默认深灰 #2C2C2C 空白页，切入 0.5 秒平滑；章节卡、产品介绍页、字幕线警告、`[图N]` 备注同步、参考素材（自动从 `materials/pptx` 解压到 `references/_pptx/`）的做法都相同。

**和 Mac 版不一样的地方**

| 项目 | Windows / PowerPoint |
|---|---|
| 转场记在哪一页 | PowerPoint 记在**切入**的那一页（第 N 页上的平滑 = 第 N-1 页切到第 N 页）。`magic_move_step`、`add_slide`、`chapter_card` 已经按这个处理，`get_deck` 里写作 `transition_in`；`import_pptx` 会自动换算 |
| 神奇移动 | 写成平滑（`p159:morph byObject`）。工具新建的对象名字以 `!!` 开头，复制出来的页上同名，平滑一定能配对 |
| 字体 | 新文字照旧写 Helvetica Neue（中文 PingFang SC）。Windows 没有这两个字体，会显示替代字体，宽度略有出入；回到 Mac 上会还原。不要改成微软雅黑 |
| 构件动画 | PowerPoint 没有线条描绘和逐字淡入移动。`add_builds` 把 line_draw 写成「擦除（自左）」，fade_move 写成「飞入（自左、按字）」，只作预览，到 Mac 上用 `add_builds` 重做。Keynote 导出 pptx 时线条描绘会变成「溶解」、逐字淡入移动变成「飞入」，`list_builds` 两种都按原意显示 |
| 图片透明度 | 脚本接口设不了。要淡出就在下一页删掉图片（平滑会淡出）。`update_item` 换图时会用格式刷把原图的透明度带过去，所以图表页那张看不见的 Zemax 底图换完还是看不见 |
| 自动保存 | 每次修改后自动保存（PowerPoint 本地文件没有自动保存） |
| 没有的工具 | `trace_mtf`（曲线到 Mac 上描）、`import_pptx`、`list_themes`、视频导出、带备注的 PDF |

**顺带修了 Mac 端的一个问题**：PowerPoint 保存的平滑如果是 0.5 秒，文件里不写时长（1 秒只写 `spd="slow"`）。`pptx_info.py` 原来把这种平滑一律当成 2 秒，`import_pptx` 会把 0.5 秒的平滑转成 2 秒的神奇移动。现在按 `spd` 读：不写为 0.5 秒，med 为 0.75 秒，slow 为 1 秒。

### 镜头结构图：CODE V → 矢量图 / DXF（Windows）

`export_lens_layout` 把 CODE V 的 `.len` 直接做成视频里那种结构图（照 85MIX2 第 20–23 页的样式（页面做法、尺寸、颜色等规范见 [结构图规范.md](结构图规范.md)）：深灰底 #2C2C2C、白 30% 半透明镜片、浅灰细光线、胶合面细线、光阑短线、右边盖玻璃 + 像面线）。

- **需要**：Windows、装了 CODE V（COM 对象 `CodeV.Command`）、`pip install pywin32`。SVG 和 DXF 只用标准库；要 PNG / PDF 再装 `pymupdf`，标注文字要变成轮廓还要 `matplotlib`（用 Arial）。装了 `psutil` 时，调用结束会顺手结束这次启动的 CODE V 引擎（`StopCodeV()` 常常关不掉 `codevm.exe`）。
- **画什么**：无穷远位（`zoom=1`），3 个视场各画上 / 主 / 下 3 条真实光线（VIE 的参考光线，含文件里写的渐晕）。默认视场 = 轴上、最接近最大像高 55% 的那个、最大视场，可用 `fields` 指定。`ERI -12` 让入射光线从镜头前面 12 mm 画起。
- **输出**（每只镜头）：`<名>_layout.svg`（每片镜片、每条光线单独 id，Illustrator / Keynote 直接用）、`<名>_layout_labeled.svg`（加玻璃名和折线箭头，文字 -50° 自动错开不重叠）、`<名>_layout_mm.dxf`（1:1 毫米、R12 ASCII，图层 LENS / CEMENT / RAYS_F1_ONAXIS / RAYS_F2_MID / RAYS_F3_FULL / STOP / IMAGE_PLANE / AXIS / GLASS_TEXT，原点在第一面顶点）、`<名>_CODEV_z1.dxf`（CODE V 原始导出，单位是绘图英寸，比例写在 `Scale:` 文字里，每只镜头不一样）。
- **两种镜片轮廓，默认都出，作者对比后再选**（2026-12-05，作者原话「以后镜头Layout两个版本都做吧。得对比看看再选择」）：
  - **A CODE V 原样 + 边厚 ≥ 1 mm**（`rim="codev_et"`，用常规文件名，作者的最终选择：「CODE V 原样最好，但三胶合绘图不好，正镜边缘太薄，ET大于1mm才看起来比较好」）：保留 VIE 的轮廓；只有外缘边厚不到 1 mm（`MIN_EDGE_MM`）的镜片，在边厚正好 1 mm 的高度把两个面一起截平，但不会截进它自己的通光口径（`(MAP Sk)`）。胶合组共用一个外缘高度（取组内各片截平高度里最小的，再不低于组内最大的通光口径），否则中间的负片会伸出来成一个小尖。组里某一片单独降低后，相邻那片露出来的胶合面如果会和外缘交成锐角，就在降低那片的外缘高度垂直光轴截平成台阶（`UNCOVERED_CEMENT = "step"`，结果里的 `cement_step`；35 MIX 的 L11，作者 2026-12-06 指出「三胶合负镜…口径比后面正镜大出现锐角边了」）。结果里的 `et_cut` 列出被降低的镜片（片号、外缘半高 mm、降低后的边厚 mm），美科 35 MIX 是 L4–L5、L10–L11 两组胶合和 L12，25 MIX 是 L8–L10 三胶合。
  - **B CODE V 原样**（`rim="codev"`，文件名加 `_cv`，如 `<名>_cv_layout.svg`）：VIE 的轮廓，一片镜片（胶合组是整组）的各个面沿曲面延伸到同一个放大过的外径。胶合组里的正片会被拉成刀口，美科 35 / 25 MIX 的三胶合最明显。
  - `rim="both"`（默认）两版都出，另出一张 `<名>_layout_compare.png`：上 A、下 B，贴在 #2C2C2C 上，给作者挑。选定后在课题的 `assets.json` 里给这支镜头写 `"rim": "codev_et"` 或 `"codev"`，`tools/layout_pages.py` 用对应的 `--rim`（材料页的箭头、非球面提亮要和插进去的 SVG 是同一套轮廓）。美科三剑客里 58 MIX 和唯卓仕 56 作者要求保持 B。
  - 还有一种 **平切口径**（`rim="flat"`，只在单独指定时出）：每个面只按面型画到通光半口径外 1 mm（`FLAT_MARGIN_MM`），再垂直光轴平切到这片镜片的外径，和 lens-bench 的 Layout 同一种画法。作者试过后没有采用（负片小口径面平切后像台阶，改成沿曲面延伸又成了尖刺），留着备用；它的结果里有 `margin_mm` 和 `overlaps`（空气间隔的相邻两片平切后撞在一起的地方，见 [结构图规范.md](结构图规范.md)「口径与渐晕」）。
  - 保护玻璃 / 滤镜（平板）各版都保持 CODE V 画的高度：它的口径常常是默认值，比像面还小。
  - 结果里多了 `variants`、`compare_png`、`et_cut`、`outer_radius_mm`、`rim_thickness_mm`（每片外径和边厚）。
- **多只镜头一次给**：同一个 CODE V 会话、同一比例（默认 14.3 px/mm）、像面对齐在 x=1832，放在一起能直接比大小。`rim` 可以按镜头给一个列表。
- **速度**：CODE V 启动约 10 秒，每只镜头不到 1 秒，两只镜头合计约 13 秒（含 PNG / PDF）。比起每只镜头单独起一次 CODE V、每个对焦位各导一个 DXF，只用一个会话、`ZOO 1` 只画位置 1。
- **限制**：只支持序列、透射系统（镜片数要和 `LIS` 里的玻璃数对得上）；玻璃名是 CODE V 里的牌号（去掉 `_HOYA` 之类的厂家后缀），不一定是厂家官方写法；非球面标记没画；写出的位置要在允许目录里。
- 也可以不通过 MCP 直接用：`python -c "from keynote_mcp.lens_layout import export_layouts; export_layouts([r'a.len', r'b.len'], r'out', formats=('svg','dxf','png'))"`（加 `rim='codev_et'` / `'codev'` / `'flat'` 只出一版）。

### PowerPoint 复制的内容在飞书里粘贴不上

**现象**：在 Windows 的 PowerPoint 里复制一页或几个对象，到浏览器里的飞书按 Ctrl+V，什么都没有贴上。

**原因**：Microsoft 365 的 PowerPoint 复制时，除了自己的格式和 PNG、EMF 等图片，还会往剪贴板放几种网页格式：`image/svg+xml`、`Chromium Web Custom MIME Data Format`（在 Chrome 里显示成 `ppt/slides`）、`application/x-moz-custom-clipdata`。剪贴板里没有 HTML，也没有纯文字。在测试页里实测，Chrome 交给网页的是 `image/svg+xml`、`ppt/slides` 和一个 PNG 文件。飞书看到前两种就不用那张 PNG 了。

**办法**：`tools/ppt_clip_cleaner.py` 在后台监视剪贴板。一检测到 PowerPoint 的复制内容，就重写剪贴板，只去掉这三种网页格式（以及源程序 OLE 对象的两项内部记录），其它格式原样保留：

- 浏览器只拿到 PNG，和截图粘贴一样，飞书能正常粘贴；
- 粘回 PowerPoint 仍是可编辑的幻灯片或对象，不会变成图片。

2026-11-04 实测：复制整页，Chrome 只收到一个 PNG；粘回 PowerPoint 是完整的 9 个对象，文字可改。复制两个对象，粘回是一个文本框加一张图片。复制后一秒内处理完。

**用法**（需要 pywin32；`pythonw` 要在 PATH 里）：

- 双击 `tools/PPT剪贴板清理-启动.bat`，在后台运行。已经在运行时，再启动会自动退出，不会重复。
- 双击 `tools/PPT剪贴板清理-停止.bat` 停止。
- 只处理 PowerPoint 的复制内容，从 Word、浏览器等复制的不受影响。日志写在 `tools/ppt_clip_cleaner.log`。
- 不会开机自启，重启电脑后要再双击一次。
- `python tools/ppt_clip_cleaner.py --once` 只处理当前剪贴板一次。

以下是之前在 Mac 上用 python-pptx 生成的测试文件验证过的结论（测试文件由 `test/make_test_pptx.py` 生成）：

- **PowerPoint 的平滑导入后直接变成神奇移动**，对象真的会动（从测试视频里截取转场中间一帧确认过）。平滑的对象请在前后两页用同一个名字，名字以 `!!` 开头时强制匹配。
- 淡出变成溶解；进入动画变成 Keynote 的构件动画，导出视频时每个构件大约多 2.5 秒。
- 备注、`[图N]`、`[动画]` 都能保留。
- **python-pptx 写备注会让 Keynote 报「文件格式无效」并拒绝导入**（缺少 `notesMasterIdLst`）。`import_pptx` 会自动在临时副本里修好再导入。用 PowerPoint 另存一遍也能解决。
- PowerPoint 默认 16:9 页面导入后是 960×540，坐标是 Keynote 1920×1080 文稿的一半。想要 1920×1080，就在 PowerPoint 的「设计 > 幻灯片大小 > 自定义」里设成 26.667 × 15 英寸。按 4K 导出时都是矢量重绘，文字不会糊，图片清晰度取决于原图像素。
- 微软雅黑、Calibri 这些 Windows 字体，这台 Mac 上没有，会被替换。建议两边装同一套字体，例如思源黑体。`import_pptx` 会列出缺的字体。
- 如果 Keynote 弹出「无法导入」对话框，要在 Keynote 里点「好」关掉，否则后续所有操作都会卡住。

**路线二：Windows 上的 Claude 通过 SSH 远程调用这台 Mac 上的同一个服务**，功能和在 Mac 上用完全一样，但 Mac 要一直开着。

服务端已经支持路径映射，Windows 那边的 `Z:\导出\a.pdf` 会自动对应到 Mac 上的 `~/KeynoteMCP/导出/a.pdf`，返回结果里的路径也会换回 Windows 写法。在这台 Mac 上用模拟的 Windows 路径测试通过；**真实的 Windows 连接还没有实测**。步骤如下：

1. **Mac 上**（需要你本人操作）：
   - 系统设置 > 通用 > 共享，打开「远程登录」。
   - 再打开「文件共享」，把 `~/KeynoteMCP` 共享出去。
   - Mac 要保持开机、登录桌面、不睡眠。
2. **Windows 上**：
   - 把 Mac 的共享文件夹映射成网络驱动器，比如 `Z:`。
   - 在 PowerShell 里运行 `ssh-keygen`，把生成的 `id_ed25519.pub` 内容追加到 Mac 的 `~/.ssh/authorized_keys`。
   - 运行 `ssh anvcor@<Mac名>.local echo ok`，确认不用输密码就能登录。
3. **第一次授权**：在 Windows 上运行下面这条命令，同时有人在 Mac 前面。Mac 上会弹出允许控制 Keynote 的提示，点「允许」：

   ```bash
   ssh anvcor@<Mac名>.local "osascript -e 'tell application \"Keynote\" to get version'"
   ```

   如果没有弹窗、直接报 -1743，到 Mac 的 系统设置 > 隐私与安全性 > 自动化 里找 sshd 相关条目打开。
4. **Windows 上的 Claude Desktop** 配置（`%APPDATA%\Claude\claude_desktop_config.json`）：

   ```json
   {
     "mcpServers": {
       "keynote": {
         "command": "ssh",
         "args": ["-T", "anvcor@<Mac名>.local",
                  "/usr/bin/python3", "/Users/anvcor/Downloads/keynote-mcp/server.py",
                  "--path-map", "Z:=/Users/anvcor/KeynoteMCP"]
       }
     }
   }
   ```

   Windows 上的 Claude Code：

   ```bash
   claude mcp add keynote -- ssh -T anvcor@<Mac名>.local /usr/bin/python3 /Users/anvcor/Downloads/keynote-mcp/server.py --path-map Z:=/Users/anvcor/KeynoteMCP
   ```

   这里写成 `Z:` 而不是 `Z:\`，是为了避免反斜杠被远程 shell 吃掉。

## 排错

| 现象 | 处理 |
|---|---|
| 报错里有 -1743 / 没有自动化权限 | 系统设置 > 隐私与安全性 > 自动化，允许对应程序控制 Keynote |
| 报错里有 -1712 / 超时 | Keynote 里可能有对话框挡着（字体缺失、版本提示等），先手动关掉 |
| 提示「不在允许修改的目录里」 | 用 `open_presentation` 打开（会自动复制），或把目录加进 `KEYNOTE_MCP_ROOTS` |
| 提示「没有这个版式」 | 不同主题的版式名不同，看 `get_deck` / `create_presentation` 返回的 `layouts` |
| 想看出错时实际执行的 AppleScript | 配置里加 `KEYNOTE_MCP_DEBUG=1`，脚本会打印到 stderr |
| 往飞书贴图时 `javascript_tool` 一再 45 秒超时（Windows） | 机器满负载时 Chrome 后台标签页是 Idle 优先级、被饿死：先 `tools/cpu_yield.ps1 boost`，贴完 `restore`；还卡就刷新标签页，见「飞书同步」 |

## 测试

```bash
python3 /Users/anvcor/Downloads/keynote-mcp/test/e2e_test.py
```

这个测试会通过 MCP 协议驱动真实的 Keynote，一共 40 多个步骤：

- 在 `test/` 里新建 `测试文稿.key`，依次做标题页、章节卡、放图、神奇移动、表格。
- 从 `test/文稿.md` 同步备注，渲染页面图片。
- 检查三项拒绝：往允许目录之外写文件、超出范围的页号、不存在的转场效果。
- 导出 PDF、PNG、PPTX，结果都在 `test/out/`。
- 导入 `test/素材/PPT导入测试.pptx`，检查平滑是否变成了神奇移动。
- 给对象加线条描绘和逐字淡入移动，重新打开、另存、再保存后检查动画还在。
- 用 `test/素材/85MIX inf FFTMTFvsField.jpg`（85MIX2 的 Zemax 导出图）描模板第 14 页的 MTF 曲线。
- 生成一款和两款的产品介绍页，检查没有对象越过字幕线、不透明的产品图会提示先抠图；故意把文字放到线下，检查会给出警告。

加上 `--movie` 参数会额外测试默认关闭的视频导出。

不用 Keynote 的单元测试（两边都能跑）：`python3 test/test_feishu.py`、`python3 test/test_prep_assets.py`、`python3 test/test_chart_layers.py`（拆图在合成图上逐像素还原，`add_builds` 的擦除参数）。

Windows 上：

```bash
python E:\Download\keynote-mcp\test\e2e_test_win.py
```

这个测试通过 MCP 协议驱动真实的 PowerPoint，一共 50 多步：从模板新建 `test/测试文稿.pptx`，做标题页（F 值标红）、放图、神奇移动、章节卡；复制 MTF 样例页、改文字、换 Zemax 底图（检查底图仍然透明、动画还在）；加构件动画、产品介绍页（不透明图会给出提醒）、线条、形状、表格；检查字幕线警告；同步 `文稿.md` 备注（保留 `[动画]` 行）；渲染页面，导出 PNG、PDF、部分页的 PPTX；检查拒绝写到允许目录之外，打开参考成品时会先复制。最后用 `pptx_info`（Mac 上 `import_pptx` 用的解析器）读一遍结果，确认平滑 0.5 秒、`[图N]`、`[动画]` 都能读到。输出在 `test/out_win/`。

## 文件结构

```
keynote-mcp/
  server.py              入口
  keynote_mcp/
    server.py            MCP 协议（stdio、JSON-RPC）
    tools.py             各个工具的实现（Mac / Keynote）
    ppt_tools.py         Windows 上的同名工具（PowerPoint COM，需要 pywin32）
    ppt_template.py      生成 PowerPoint 版初始模板
    osa.py               调用 osascript；用户文字只通过参数传入，不拼进脚本
    config.py            允许目录、Windows 路径映射
    script_md.py         解析 文稿.md 里的 [图N]（[图?：…] 是还没定号的帧）
    feishu.py            feishu_pull / frame_status：页面 js、127.0.0.1 接收端、按图N 对帧（两个后端共用）
    pptx_info.py         读 .pptx（备注、转场、动画、字体），修 python-pptx 的备注问题
    builds.py            把构件动画写进 .key（需要 .venv 里的 keynote-parser）
    zemax_mtf.py         识别 Zemax FFT MTF vs Field 图里的曲线（需要 .venv 里的 Pillow）
    curves.py            把识别出的曲线拟合成贝塞尔，写进图表页的曲线
    references.py        给 references/ 里的成品文稿生成目录和缩略图目录
    pack_materials.py    把成品文稿压缩图片、打包、分卷，放进 materials/
    mp4info.py           读视频时长、帧率（只在开启视频导出时用到）
  .venv/                 keynote-parser 和 Pillow（给 add_builds / list_builds / trace_mtf 用，不进仓库）
  templates/             你的初始模板 KEYNOTE动画模板.key、它的 PowerPoint 版 KEYNOTE动画模板-PPT.pptx，各自的每页说明 .json
  references/            近期成品文稿（.key 只在本机）、catalog.json、各课题 目录图.jpg
  materials/             成品文稿的 .key 和 .pptx 分卷压缩包（给 Windows 用）
  test/                  真机测试脚本、测试素材和输出
  skills/                两个 Claude skill（源文件夹 + 打包好的 .skill），说明见 skills/README.md
    lens-video-script/     陪写文稿（原 lens-video-script 仓库）
    lens-video-script-workspace/  它的 skill-creator 评测记录
    davinci-slide-edit/    达芬奇剪辑、配乐、字幕、投稿章节
  配音.md                 火山引擎 TTS 配音流程
  投稿.md                 B 站投稿流程
  图文发布.md             小红书长文（导入 docx）+ 知乎文章
  tools/                 小工具（tts_* 两边都能用，其余是 Windows 用的）：
                           tts_chunks.py         文稿 docx 切成 TTS 小块（一段一块、≤160 字）
                           tts_batch.js          在火山引擎控制台页面里批量合成小块
                           tts_recv.py           本机接收合成好的小块（127.0.0.1）
                           tts_pace.py           Whisper 测每块吐字速度 / 成品每 30 秒语速
                           tts_join.py           小块拼成每章 mp3 + 段落时间表.csv
                           tts_remap.py          改稿重切块后，已合成的块按文字相同搬到新块号，列出还要合成的
                           tts_check_speed.py    逐句测 TTS 配音的语速（不用 GPU）
                           xhs_longform.py       正文超 10000 字时把文稿 docx 按章节拆成几篇长文（12-10 起图片不算字，一般不用拆）
                           xhs_pages.py          文稿 docx 排成小红书 3:4 长图，按 18 张一篇拆（备用）
                           file_serve.py         本机只读文件服务（CORS），让 B 站 / 小红书页面自己取大文件，不用作者拖
                           zhihu_docx.py         文稿 docx 压成导入用的小 docx（知乎文章和小红书长文共用）
                           ppt_clip_cleaner.py   PowerPoint 复制后飞书能粘贴（启动 / 停止 .bat）
                           cpu_yield.ps1         贴飞书前把 Chrome 后台标签页从 Idle 提到 Normal（boost / restore / status）
                           prep_assets.py        开题备料：结构图、各对焦位置 MTF、专利页、数据卡 facts.json、素材清单.md
                           cutout.py             PhotoCraft 产品抠图（白底魔棒 / AI 去背景 / 框选对象），出 #2C2C2C 预览
                           layout_pages.py       结构图三连页（结构 / 对焦箭头 / 材料），--ppm 改比例，--rim codev_et|codev|flat 选镜片轮廓
                           datasheet_page.py     Surface Datasheet 页（面数据表 + 非球面表 + 小结构图）
                           mtf_vs_field_page.py  CODE V 出 MTF vs Field 图并做成页，--pre 先跑 CODE V 命令（如图题）
                           web_screenshot.py     无头 Chrome 按页面尺寸截网页（可先跑 JS，--scale 2 出 4K）
                           extract_svgs.py       把 pptx 里的 SVG 图片连同位置导出来，交给 Mac 重做
                           images_manifest.py    pptx 里每张图 → 原图文件（KMCP_FILE 标签 / 缩略图相关性）、位置、是否被压缩
                           chart_layers.py       曲线图拆成底图 + 曲线原像素层（给擦除动画；两边都能用，见 MTF页规范.md）
    video/               长片后期（两边都能用，见「长片后期」一节）：
                           hold_scan.py          逐镜量镜尾静止和黑场
                           grab_still.py         从分段视频挑一帧做截图（避开淡出和黑场）
                           collect_sections.py   manim 分段按镜头表硬链接收片 + clips.csv
                           fcpxml.py             clips.csv + 配音 / 配乐 → FCPXML 1.9，独立解析自检（也是库）
                           verify_fcpxml.py      用 OpenTimelineIO、FilmCraft 交叉核对 FCPXML
                           bgm_pick.py           配乐提特征、按预告起伏滑窗打分挑入点
                           bgm_mix.py            一版试配：落点对齐、归一、旁白处压低、限幅
                           beatmap.py            拍点、速度、拍子、重音（卡点用）
                           audio_util.py         上面几个共用的音频函数
  manim_3b1b/            另一种做画面的方法：manim 讲解动画（3b1b 流派），说明见 manim_3b1b/README.md
    工作流.md              人和 agent 一起做：七步、两道关口、分镜表、审片单、配音对时
    style3b1b.py           底色、颜色分工、边距、推近 / 拉远的记账、镜片画法；导入时把 TinyTeX 补进 PATH
    cmtext.py              不用 LaTeX 的 Computer Modern 排字（matplotlib mathtext → manim 矢量；12-08 起数字公式改用 MathTex）
    optics.py              子午面球面光线追迹 + Cooke 三片式样例
    lensdraw.py            真实镜头剖面（结构图规范）和点列图（Bokeh_Simulation 画法），数据来自 lens-bench 内核
    shots.py               镜号工具：一个镜号一段、按配音补时长、每镜检查图、配音轨
    fastrender.py          4K60 出片的加速启动器（H.265 NVENC 默认）；prender.py 把一个场景拆给几个进程并行画
    slots.py               机器级渲染名额，几个会话同时出片时排队
    grab.py                从 mp4 抽帧拼检查图
    raster.py              低分辨率地形 / 热图按渲染分辨率平滑放大再分带（4K 不出锯齿）
    crop_guard.py          扫描页、线图的裁切框按墨迹修正（不切半行字）
    templates/分镜表.md    分镜表模板
    examples/              范例：追一条光线、阻尼最小二乘、双胶合、镜号演示、LaTeX 与 mathtext 对照
  经验/                   每一期的协作经验
  方案.md                 方案和 Windows 评估
```

## 许可证

GPL-3.0，见 [LICENSE](LICENSE)。
