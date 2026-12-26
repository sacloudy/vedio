# 外部技术视频分析与重制工作流

当输入是一个**全新的技术视频**（如开源项目分享、会议演讲、论文串讲、录屏讲解或片库中已有的 `raw` 视频）而非纯源码仓库时，按以下四阶段将其加工为固定风格、可检索、可对照代码的 Vedio 学习课程。

---

## 阶段 1：运行本地提取脚本（零云端泄露）

```bash
uv run --no-project --with pillow --with edge-tts \
  python skills/vedio-course-maker/scripts/cli.py extract-video \
  /path/to/input-video.mp4 \
  --out /tmp/course-work/analysis \
  --interval 25 \
  --max-frames 36
```

`extract-video` 自动执行并输出 `analysis/analysis-manifest.json`：
1. **媒体探测**：提取时长、分辨率、编码、内嵌章节。
2. **字幕与语音分层降级**（跨机友好、隐私安全）：
   - **优先级 1**：若传入 `--subtitle` 或原视频同目录存在同名字幕（`.zh.srt` / `.srt` / `.vtt`），直接解析为 `transcript.json`。
   - **优先级 2**：若视频内嵌字幕轨（`0:s:0`），用 `ffmpeg` 自动提取。
   - **优先级 3**：无字幕时用 `ffmpeg` 导出 16 kHz 单声道 `audio.wav`；`--asr auto` 下仅尝试本机离线工具（已配置 `VEDIO_WHISPER_MODEL` 的 `whisper-cli` 或本机 `mlx_whisper`），**绝不静默上传音频到云端**。若本机无离线 ASR，可由宿主多模态模型直接听读 `audio.wav`/原视频，或由用户自行转写后通过 `--subtitle` 传入。
3. **关键帧去重抽样**：按固定间隔抽帧并用纯 Pillow 帧差去重，保存至 `analysis/frames/` 并拼成带时间戳标签的 `analysis/contact-sheet.jpg`。

---

## 阶段 2：模型分析与证据分层

大模型结合 `analysis-manifest.json`、`transcript.json` 与 `contact-sheet.jpg`（对包含代码、表格或架构图的时刻直接查看 `frames/frame_XXXXXs.jpg` 原图）完成深度提炼：

1. **去水提纯**：把口述视频中的闲聊、重复、停顿提炼为「核心问题 → 关键数据结构/状态 → 机制演进 → 设计取舍与边界」。
2. **选择代码模式（严守证据边界）**：
   - **有对应开源仓库**：克隆/定位目标仓库并核实视频中的关键论断，将核心实现绑定为 `code.mode = "real"`（真实路径 + 行号 + SHA-256）；若视频讲法与最新源码存在差异，在讲义中明确标注版本差异。
   - **无对应开源仓库（概念/架构/论文/闭源演讲）**：把演讲中的核心算法、协议帧、状态机或伪码整理为 6–12 行清晰可懂的 `code.mode = "illustrative"`（设置 `"badge": "示意代码"` 或 `"伪码"`），配合 `flow`/`compare`/`loop` 图示镜头展示。
3. **明确标注来源**：在 `guide.md` 与 `lesson.json.summary` 中区分「来自原视频陈述」「已对照源码核实」与「教学示意伪码」，绝不把演讲幻灯片或伪码写成已核验源码。

---

## 阶段 3：生成固定风格成片与课程包

编写 `/tmp/course-work/lesson.json`（及可选 `topic.json`）后，走与源码仓库完全一致的制片与质检链路：

```bash
RUN="uv run --no-project --with pillow --with edge-tts python skills/vedio-course-maker/scripts/cli.py"
$RUN preflight /tmp/course-work/lesson.json
$RUN render /tmp/course-work/lesson.json --jobs 4
$RUN qa /tmp/course-work/lesson.json
$RUN bundle /tmp/course-work/lesson.json --out /tmp/course-work/bundle
```

---

## 阶段 4：入库策略（新课并存 vs 原位升级 `raw` 视频）

- **作为新课程独立入库**（保留原视频独立存在，或原视频尚未入库）：
  ```bash
  vedio publish /tmp/course-work/bundle
  ```
- **原位升级片库中已有的 `raw` 视频**（把原视频归档到历史版本，同时迁移你先前在原视频上写过的笔记、收藏与进度）：
  ```bash
  # 先通过 vedio list 找到原 raw 视频的 16 位 ID
  vedio update <raw-video-id> /tmp/course-work/bundle --change "提炼原演讲核心机制，按固定风格重制为精简学习版"
  ```
- 若生成了主题架构图与术语表，补充执行：
  ```bash
  vedio topic set --category "<分类>" --name "<主题>" --from-json /tmp/course-work/bundle/topic.json
  ```
