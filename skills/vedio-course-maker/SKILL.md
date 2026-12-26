---
name: vedio-course-maker
description: >-
  使用 Vedio 内置的自包含制片引擎，按固定暗色编辑风格制作技术讲解视频（支持真实源码快照与示意代码/伪码双模式），
  覆盖「分析开源项目源码仓库」与「分析全新技术视频并重制加工」两条工作流，并直接导出标准 Vedio v2 课程包入库。
  Use when asked to create or remake a fixed-style Chinese-narrated technical explainer video from an open-source repo or an existing technical video and publish it into Vedio.
---

# Vedio Course Maker · 固定风格技术视频制作技能

本技能随 Vedio 仓库一起分发，**100% 自包含、跨 macOS 开箱即用**，不依赖任何仓库外渲染引擎或科学计算包。只需本机具备 `uv` 与 `ffmpeg`（`ffprobe`），即可通过以下命令直接驱动全流程：

```bash
CLI="skills/vedio-course-maker/scripts/cli.py"
RUN="uv run --no-project --with pillow --with edge-tts python $CLI"
```

---

## 一、两条输入工作流（统一收敛到同一套固定风格成片）

### 输入 A：分析开源项目源码仓库
1. 亲自阅读目标仓库入口、核心数据结构、关键调用链、测试与示例，形成事实依据与贯穿案例（禁止只读 README 或目录树编造机制）。
2. 如需锁定版本，使用 `git archive` 提取核心目录到工作目录的 `source/`（不修改被讲解仓库，不复制依赖或密钥，建议控制体积 `< 100 MB`）。
3. 编写声明式 `lesson.json`：
   - 核心实现场景使用 `code.mode = "real"`，绑定真实相对路径与行号区间（渲染时读取原文并校验 SHA-256，入库时自动打包为 Vedio 自包含快照）；
   - 抽象概念或跨组件契约可用 `code.mode = "illustrative"` 写极简示意代码/伪码，或用 `flow` / `loop` / `compare` / `state` 图示镜头呈现。

### 输入 B：分析一个全新技术视频并重制/加工
详见 [外部技术视频分析规程](references/video-analysis.md)。核心步骤：
1. 先用内置前处理脚本提取字幕/音频与关键帧联系表：
   ```bash
   $RUN extract-video /path/to/raw-talk.mp4 --out /tmp/work/analysis
   ```
2. 阅读 `analysis/analysis-manifest.json`、`analysis/transcript.json` 与 `analysis/contact-sheet.jpg`（必要时放大查看 `analysis/frames/*.jpg` 中的架构图、代码页或终端输出）。
3. 提炼核心问题、机制与贯穿样例：
   - 若用户同时提供了对应开源仓库 → 对照真实代码核验视频论断，使用 `code.mode = "real"`；
   - 若无源码仓库（如大会演讲、论文解读、概念或架构分享）→ 提炼简明可懂的示意代码/伪码，使用 `code.mode = "illustrative"`（画面显式带 `[示意代码]` / `[伪码]` 徽章），并在讲义中标明证据边界（原视频陈述 vs 教学示意伪码）。

---

## 二、固定视觉风格与代码双模式规则

详细坐标、色板与 `lesson.json` 完整 Schema 见 [固定视觉规范与 Schema](references/visual-style.md)。

1. **固定暗色编辑风格（1920×1080 · 30 fps · H.264 + AAC）**：
   - 背景 `#0c0c0f`、代码面板 `#15191f`、正文 `#ece9e3`、**焦金色 `#e6c978` 专用于当前讲解焦点**（焦点切换即撤销，严禁历史累积）。
   - 四区固定版式：顶部系列/版本/章标题 + 主舞台（图示或代码）+ 底部一句结论（`takeaway` ≤32 字）+ 字幕与**底部接力式章节进度条**。
2. **五种固定镜头模板**：
   - `flow`（3 步顺序流 + 箭头与金点流动）、`loop`（带回环箭头）、`compare` / `state`（无箭头 3 行对照）、`code`（左步骤条 + 右代码面板）、`quiz`（每章配置 `question` + `answer` 时自动生成章末自测与揭晓）。
3. **双模式代码面板严格隔离（核心红线）**：
   - **`mode: "real"`（真实源码）**：读取 `repo` 内真实文件与行号，面板顶部显示蓝色文件路径与行号范围；导出课程包时写入 `source-map.json` 并复制快照至 `source/`，在 Vedio 中支持 SHA-256 核验与 Cursor 跳转。
   - **`mode: "illustrative"`（示意代码 / 伪码）**：读取内联 `lines`，面板顶部显式显示淡紫色 `[示意代码]` 或 `[伪码]` 徽章；**绝不写入 `source-map.json`**，不触发虚假源码校验，同时自动嵌入 `guide.md` 供 Vedio FTS5 全文检索。
4. **旁白与发音规范**：
   - 默认中文配音 `zh-CN-YunxiNeural`、`rate="+6%"`；英文标识符保留原文。
   - 中文多音字（如“回调 → 回掉”、“一行代码 → 一航代码”）仅写在 `pron.json` 或 `lesson.json.pron`，**绝不写入字幕与画面**。

---

## 三、标准制片与验收流水线

在独立工作目录（例如 `/tmp/course-work/`）放好 `lesson.json`（及可选 `source/`、`pron.json`、`topic.json`）后依次执行：

```bash
# 1. 预检：校验 Schema、源码行号、文字重叠与句边界，生成分镜联系表 build/board-*.jpg
$RUN preflight /tmp/course-work/lesson.json

# 2. 样片试看（可选）：只渲染前 2 个场景核对节奏、配音与高亮
$RUN pilot /tmp/course-work/lesson.json --start 0 --count 2

# 3. 完整渲染（支持 --no-voice 做无网快速预览，--jobs 控制并发）
$RUN render /tmp/course-work/lesson.json --jobs 4

# 4. 编码后硬验收：ffprobe 音视频/章节校验 + 静音检测 + 纯 Pillow 抽帧 MAE 比对
$RUN qa /tmp/course-work/lesson.json

# 5. 导出标准 Vedio v2 课程目录包（video.mp4 + course.json + guide.md + srt + screenshots + 仅 real 源码的 source-map.json）
$RUN bundle /tmp/course-work/lesson.json --out /tmp/course-work/bundle
```

---

## 四、直接入库到 Vedio（v2 协议闭环）

验收通过后，直接使用 `vedio` CLI（或在仓库根用 `.venv/bin/python -m backend.cli`）发布到本机片库：

```bash
# 新课首次入库
vedio publish /tmp/course-work/bundle

# 若有主题架构图与术语表（topic.json）
vedio topic set \
  --category "编程与源码学习" \
  --name "<主题名>" \
  --from-json /tmp/course-work/bundle/topic.json

# 若是重制升级已有课程，或用加工版替代片库中的原始 raw 视频（旧片自动归档、笔记/收藏安全迁移）
vedio update <旧视频ID或courseId> /tmp/course-work/bundle --change "按固定风格重制并补充源码/示意代码讲解"

# 核验入库结果与全文检索
vedio check --quick
vedio search "<核心关键词>"
```

### 不做事项
- 不修改被讲解项目的源码或提交代码（源码只读）。
- 不把未通过 `preflight` / `qa` 的半成品或样片发布到片库。
- 不把示意代码/伪码伪装为真实源码写入 `source-map.json`。
