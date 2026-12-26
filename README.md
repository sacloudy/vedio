<img src="assets/icon.svg" width="64" height="64" alt="Vedio">

# Vedio

> 面向开源项目设计与源码学习的本地视频知识库（macOS Desktop + CLI）  
> *A local-first video library & source-code study workspace built with Tauri 2, React, FastAPI, and SQLite FTS5.*

用一个干净、自包含的本地目录管理两类视频：**原始 / 私人视频**（`raw`）与**加工后的开源源码学习视频**（`course`）。支持毫秒级全文检索引擎（视频 / 锚点 / 讲解 / 笔记 / 字幕 / 源码六类合一）、播放页实时添加时间锚点与内联 Markdown 讲解、库内自包含源码快照的 SHA-256 核验与 Cursor 跳转、以及原位版本更新与笔记安全迁移。全部数据留在本机，零云端依赖、零视频转码。

---

## 核心亮点

- **双态视频模型（`raw` + `course`）**：
  - **原始与私人视频（`raw`）**：拖拽或 `vedio import` 秒级入库，播放页右侧可随时「在当前时间添加锚点」，下方可直接从零撰写带 `[MM:SS]` 跳转的简短 Markdown 讲解。
  - **开源源码学习视频（`course`）**：通过标准课程目录包经 `vedio publish` 一键交付，附带多语言字幕、时间轴同步源码、脱敏实验文件与交互式主题架构图。
- **自包含源码快照 + SHA-256 强核验**：
  - 发布课程时自动将 `source-map.json` 引用的源码文件复制至库内 `source-maps/<id>/snapshot/` 并校验 SHA-256。即使原制作工程移动或清理，源码高亮、核验徽章与 Cursor 跳转依然有效。
- **两层极简架构，零冗余同步**：
  - **Layer 1（可移植磁盘事实源）**：`metadata/<id>.json`（单片完整事实源）+ `metadata/topics.json`（主题导学与交互架构图）+ `guides/<id>/guide.md` + `source-maps/<id>/snapshot/`。
  - **Layer 2（SQLite 个人态与统一索引）**：`database/library.sqlite3`（WAL 模式）仅存观看进度、收藏、个人笔记、版本链、历史归档与统一 6 类 FTS5 `trigram` 索引（`>=3` 字符走 FTS5 `MATCH`，1–2 字符降级 `instr`，中英文短词零漏检）。
- **原位版本更新与学习记录安全迁移**：
  - 无论是桌面端点击「更新视频版本」还是执行 `vedio update`，系统自动归档旧片、导入新版，并按唯一同名锚点保守迁移观看进度、收藏、讲解与 `[MM:SS]` 笔记时间戳；无法可靠映射的标记保留旧版前缀，永不静默丢数据。
- **严格本地安全边界（Tauri 2 最小权限）**：
  - 后端仅绑定 `127.0.0.1` 并强制同源校验；HTTP 层零删除/零命令执行接口，受控资源强制 `CSP: sandbox; default-src 'none'`；废纸篓删除、访达定位、原位更新与打开编辑器全部经 Tauri 动态 ACL 与私有 stdin/stdout JSONL 管道执行。

---

## 架构概览

```text
Vedio.app (Tauri 2 · Rust + WKWebView)
  ├── 动态最小权限 ACL (仅授权 127.0.0.1:<port>)
  ├── 私有 JSONL 管道 (import / update / reveal / trash / source / resource)
  └── 内嵌 PyInstaller Sidecar (vedio-service + ffmpeg/ffprobe)
        ├── FastAPI HTTP 服务 (20 个同源 REST 端点 + Range 零转码原片流)
        ├── Layer 1 磁盘事实源 (videos / metadata / guides / source-maps / covers)
        └── Layer 2 SQLite WAL (videos / state / versions / archives / FTS5 lookup)
```

详细数据模型、REST API、IPC 与 CLI 契约请参阅 [架构与接口契约](docs/CONTRACT.md)。

---

## 3 步极速体验（含开箱示例课）

仓库内置了完整的开源示例课 [`examples/sample-course/`](examples/sample-course/)（**Mini WAL Storage Engine 核心设计**，含约 100 行纯 Python 预写日志源码、字幕、源码时间轴、图文讲义与交互架构图配置）。

### 第 1 步：检查依赖并初始化环境

需要 macOS（Apple Silicon / Intel）、`uv`、Node.js 22+、Rust（打包桌面端时）以及 `ffmpeg` / `ffprobe`。

```bash
./scripts/setup
```

### 第 2 步：生成示例演示视频并发布到隔离试玩片库

为保持 Git 仓库轻量，示例视频不在仓库中提交，可通过 `ffmpeg` 在 1 秒内本地生成：

```bash
# 1. 生成 15 秒 720p H.264 示例视频
python3 examples/sample-course/generate-demo.py

# 2. 发布课程包并写入主题架构图到隔离目录 /tmp/vedio-demo
.venv/bin/python -m backend.cli publish examples/sample-course --root /tmp/vedio-demo
.venv/bin/python -m backend.cli topic set \
  --category "编程与源码学习" \
  --name "存储引擎与持久化" \
  --from-json examples/sample-course/topic.json \
  --root /tmp/vedio-demo

# 3. 校验入库完整性与全文检索
.venv/bin/python -m backend.cli check --root /tmp/vedio-demo
.venv/bin/python -m backend.cli search "fsync" --root /tmp/vedio-demo
```

### 第 3 步：启动本地开发服务体验界面

```bash
VEDIO_HOME=/tmp/vedio-demo ./scripts/dev
```

打开浏览器访问 `http://127.0.0.1:4319/`，即可体验统一搜索、主题交互架构图、源码同步核验、播放页实时添加锚点与在线编辑讲解。如需前端热重载开发，可运行 `VEDIO_HOME=/tmp/vedio-demo ./scripts/dev --hot`。

> 体验完成后，可删除本地生成的演示视频 `rm -f examples/sample-course/video.mp4` 保持工作区干净。

---

## 用内置 Skill 制作固定风格技术视频（跨 Mac 开箱即用）

仓库内置了完全自包含的 Agent Skill [`skills/vedio-course-maker/`](skills/vedio-course-maker/)，**零外部渲染引擎依赖**（仅需 `uv` + `ffmpeg`，运行自动拉取 `pillow` 与 `edge-tts`），任何 Mac 克隆本仓库后即可让大模型按统一暗色编辑风格制作技术讲解视频并直接入库到 Vedio：

- **双输入工作流**：
  1. **开源项目源码仓库**：深度分析真实源码与调用链，使用 `code.mode = "real"` 绑定行号与 SHA-256，导出时自动打包自包含源码快照。
  2. **全新技术视频（会议演讲 / 录屏 / 论文串讲）**：先用 `extract-video` 提取字幕（或 16 kHz 音频）与去重关键帧联系表，由大模型提炼架构与核心逻辑，按需结合真实源码或使用 `code.mode = "illustrative"`（显式带 `[示意代码]`/`[伪码]` 徽章，绝不污染真实源码校验）重制为高密度学习视频。
- **固定视觉规范**：1080p@30fps 深色编辑风格（`#0c0c0f` 底、`#15191f` 代码面板、焦金色 `#e6c978` 单点高亮）、5 种镜头模板（`flow` / `loop` / `compare` / `code` / `quiz`）、底部接力式章节进度条、整数帧对齐时间轴与自动 QA。

```bash
# 1. 一键安装 Skill 到本机 Agent（自动检测 ~/.codex/skills、~/.agents/skills、~/.claude/skills）
./scripts/install-skill

# 2. 若输入是外部技术视频，先提取字幕/音频与关键帧联系表供模型分析
RUN="uv run --no-project --with pillow --with edge-tts python skills/vedio-course-maker/scripts/cli.py"
$RUN extract-video /path/to/tech-talk.mp4 --out /tmp/work/analysis

# 3. 模型编写 lesson.json 后，一键完成预检、渲染、质检与 Vedio v2 课程包导出
$RUN preflight /tmp/work/lesson.json
$RUN render /tmp/work/lesson.json --jobs 4
$RUN qa /tmp/work/lesson.json
$RUN bundle /tmp/work/lesson.json --out /tmp/work/bundle

# 4. 直接发布为新课，或原位升级片库中的已有 raw 视频
vedio publish /tmp/work/bundle
```

详见 [Skill 说明 (`skills/vedio-course-maker/SKILL.md`)](skills/vedio-course-maker/SKILL.md)、[固定视觉规范](skills/vedio-course-maker/references/visual-style.md) 与 [外部视频分析规程](skills/vedio-course-maker/references/video-analysis.md)。

---

## macOS 桌面应用一键构建与安装

打包后的 `Vedio.app` 内嵌独立 Python Sidecar（PyInstaller）与 `ffmpeg`/`ffprobe`，安装后不依赖仓库工作区或外部 Python/Node 环境。

```bash
# 1. 构建发布版 .work/desktop/Vedio.app（默认不含 smoke 测试代码）并做本地 ad-hoc 签名
./scripts/bundle-mac
# 仅修改 Rust 桌面壳时，可增量复用已有前端与 Sidecar：
./scripts/bundle-mac --shell-only

# 2. 校验签名并原子安装至 ~/Applications/Vedio.app 与 ~/.local/bin/vedio
./scripts/install-mac

# 3. 使用 --features smoke 构建临时验证包，在隔离临时库中运行端到端桌面冒烟测试
./scripts/test-desktop
```

安装完成后，可通过 Spotlight / `~/Applications/Vedio.app` 启动应用，或在终端直接使用 `vedio` 命令（默认片库路径为 `~/Movies/视频库`，可用 `VEDIO_HOME` 或 `--root` 覆盖）。

---

## CLI 速查表（10 个正交子命令）

所有子命令成功时在 `stdout` 输出单个 UTF-8 JSON 对象/数组，便于脚本与自动化流程集成：

| 命令 | 作用 | 示例 |
| --- | --- | --- |
| `vedio import` | 快速收录单个原始视频或目录（`kind="raw"`） | `vedio import demo.mp4 --title "源码走读"` |
| `vedio publish` | 发布标准课程目录包并内化源码快照（`kind="course"`） | `vedio publish examples/sample-course` |
| `vedio update` | 原位更新视频版本、归档旧片并安全迁移进度/笔记 | `vedio update <id-or-courseId> new-bundle/` |
| `vedio topic` | 列出、创建、配置架构图或重命名主题 | `vedio topic set --category ... --name ... --from-json topic.json` |
| `vedio list` | 列出片库视频摘要（支持按分类/主题/类型/历史筛选） | `vedio list --kind course` |
| `vedio search` | 后端统一 FTS5 检索（支持 6 类筛选与文件行号定位） | `vedio search --file engine.py --line 47` |
| `vedio check` | 校验成片、元数据、封面、资源与源码快照 SHA-256 | `vedio check --quick` |
| `vedio doctor` | 检查本机 SQLite FTS5 `trigram` 与 `ffmpeg`/`ffprobe` | `vedio doctor` |
| `vedio migrate` | 无损迁移旧版 v0.4 片库（双参数只读镜像 / 单参数自动备份原地升级） | `vedio migrate ~/Movies/旧片库 ~/Movies/新片库 --dry-run` |
| `vedio open` | 打开桌面应用并直接跳转到指定视频或课程 | `vedio open mini-wal-storage-zh` |

---

## 仓库目录结构

```text
vedio/
├── assets/icon.svg            # 应用矢量图标源文件
├── backend/                   # FastAPI 服务端、双层存储、FTS5 检索、CLI、Sidecar 与迁移器
├── frontend/                  # React + TypeScript + Vite 前端（零外部路由/状态/CSS 框架）
├── src-tauri/                 # Tauri v2 Rust 桌面壳、最小权限 ACL 与私有管道
├── examples/sample-course/    # 开箱即用的 Mini WAL Storage Engine 示例课程包
├── skills/vedio-course-maker/ # 随仓分发的跨机固定风格技术视频制作 Skill 与自包含引擎
├── scripts/                   # setup / dev / make-icon / build-sidecar / bundle-mac / install-mac / install-skill / test-desktop / vedio
├── tests/                     # 后端单元测试与端到端迁移测试
└── docs/
    ├── CONTRACT.md            # 冻结的数据模型、REST API、IPC 与 CLI 契约
    ├── COURSE_BUNDLE.md       # 标准课程目录包制作与发布规范
    └── MIGRATION.md           # 旧版 v0.4 片库安全备份与无损迁移指南
```

---

## 进阶文档

- [架构与接口契约 (`docs/CONTRACT.md`)](docs/CONTRACT.md)
- [标准课程目录包制作与发布规范 (`docs/COURSE_BUNDLE.md`)](docs/COURSE_BUNDLE.md)
- [旧版 v0.4 片库无损迁移指南 (`docs/MIGRATION.md`)](docs/MIGRATION.md)

## License

[MIT](LICENSE)
