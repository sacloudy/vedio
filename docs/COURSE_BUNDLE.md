# 标准课程目录包规范与发布指南

Vedio 通过**标准课程目录包（Course Bundle）**实现「内容生产」与「本地学习库」的彻底解耦：任何视频制作工具、脚本或 Agent 工作流只需输出一个自包含目录，再调用 `vedio publish`、`vedio update` 与 `vedio topic` 即可完成受管入库、源码快照固化与版本演进。

仓库内置了完整参考样例 [`examples/sample-course/`](../examples/sample-course/)。

---

## 1. 目录结构

```text
<course-bundle>/
├── course.json          # 必填：课程声明清单（schemaVersion: 1）
├── video.mp4            # 必填：主成片（文件名由 course.json 的 video 字段指定）
├── guide.md             # 可选：Markdown 讲义（支持 [00:05] 与 video.mp4#t=5 相对跳播）
├── subtitles.zh.srt     # 可选：主/次语言字幕（.srt 或 .vtt）
├── source-map.json      # 可选：源码时间轴 JSON
├── source/              # 可选：源码快照根目录（publish 自动将引用文件复制到库内 snapshot/）
├── screenshots/         # 可选：讲义插图目录（限 1000 文件 / 200 MiB / 单文件 16 MiB）
├── experiments/         # 可选：脱敏可复跑实验目录（限 1000 文件 / 200 MiB / 单文件 16 MiB）
└── topic.json           # 可选：主题级导学配置（供 vedio topic set --from-json 使用）
```

> 安全限制：所有相对路径禁止包含 `..` 或指向符号链接；`experiments/` 与 `screenshots/` 入库时自动跳过 `.git`、`node_modules`、`target`、`dist`、`build`、`__pycache__`、`venv` 与隐藏目录。

---

## 2. `course.json` 清单格式

```json
{
  "schemaVersion": 1,
  "courseId": "mini-wal-storage-zh",
  "version": 1,
  "title": "Mini WAL Storage Engine 核心设计",
  "video": "video.mp4",
  "sha256": "<可选：64位小写hex；省略时由 publish 自动计算，提供时强制比对>",
  "category": "编程与源码学习",
  "topic": "存储引擎与持久化",
  "tags": ["WAL", "Storage", "Crash Recovery"],
  "role": "core",
  "order": 1,
  "projects": ["Mini WAL Engine"],
  "summary": "拆解预写日志的先写盘不变量、原子检查点与崩溃恢复。",
  "anchors": [
    {
      "time": 0.0,
      "endTime": 5.0,
      "title": "WAL 先写盘不变量",
      "note": "flush + os.fsync 后再更新 MemTable",
      "concepts": ["预写日志"]
    },
    {
      "time": 5.0,
      "endTime": 10.0,
      "title": "原子 Checkpoint 与截断",
      "note": "os.replace 切换快照后再清空 WAL",
      "concepts": ["原子检查点"]
    }
  ],
  "concepts": [
    { "name": "预写日志", "time": 1.0 },
    { "name": "原子检查点", "time": 6.0 }
  ],
  "guide": "guide.md",
  "subtitles": {
    "zh": "subtitles.zh.srt"
  },
  "sourceMap": "source-map.json",
  "sourceRoot": "source",
  "repository": {
    "path": "/optional/local/repo/root",
    "commit": "a1b2c3d4"
  },
  "screenshots": "screenshots",
  "experiments": "experiments",
  "qa": { "passed": true }
}
```

### 关键字段校验规则
- `courseId`：`^[a-z0-9][a-z0-9_-]{0,79}$`，同一门课重制升级时保持不变，按 `version`（正整数）严格递增。
- `role`：取 `"core"`（主课）、`"elective"`（选修）或 `"archive"`（历史）。
- `anchors`：唯一时间轴分段源（不再存在 `chapters`/`segments` 双写），`time` 必须严格递增且 `0 <= time < duration`；若提供 `endTime`，须满足 `time < endTime <= duration`。
- `qa.passed`：必须显式为 `true`，表示制作方已完成验收。

---

## 3. `source-map.json` 与自包含源码快照

`source-map.json` 可为 JSON 数组或 `{"sources": [...]}` 对象，每条记录描述成片某时间段对应的源码范围：

```json
[
  {
    "start": 0.5,
    "end": 4.8,
    "file": "engine.py",
    "line": 40,
    "endLine": 53,
    "symbol": "MiniWALEngine._append",
    "sha256": "23d21d37df46793dbd917a72294cc8d81d77bf479de50472bf7a6340d265700e"
  }
]
```

`vedio publish` 处理源码时的核心机制：
1. 在 `sourceRoot`（默认 `source/`）内解析 `file`，拒绝越界或软链接；
2. 校验文件实际 SHA-256 与 `sha256` 完全一致，且 `1 <= line <= endLine <= 文件总行数`、`start < end <= duration`；
3. 将所有被引用的源码文件按相对路径复制到 `<VEDIO_HOME>/source-maps/<id>/snapshot/<file>`；
4. 在 `metadata/<id>.json` 中记录自包含相对路径 `source-maps/<id>/snapshot/<file>`（`verificationBasis: "snapshot"`）及上下文字段 `snippet`。

因此，**发布完成后删除或移动原课程制作目录不会影响片库内的源码校验与 Cursor 跳转**。若同时填写了 `repository.path` 且该本地仓库中同路径文件 SHA-256 仍匹配，点击跳转时会自动优先定位到原仓库文件，否则安全回退到库内只读快照。

---

## 4. 常用发布、更新与主题命令

### 4.1 首次发布课程包

```bash
vedio publish examples/sample-course
```

成功时在 `stdout` 返回 JSON 回执（示例）：

```json
{
  "status": "published",
  "id": "a1b2c3d4e5f60708",
  "courseId": "mini-wal-storage-zh",
  "version": 1,
  "file": "videos/Mini WAL Storage Engine 核心设计.mp4",
  "anchorCount": 3,
  "cueCount": 6,
  "sourceCount": 3,
  "snapshotCount": 1
}
```

### 4.2 发布新版本并安全迁移学习记录

将 `course.json` 中的 `version` 递增（例如改为 `2`）并替换新成片后，执行：

```bash
vedio update mini-wal-storage-zh ./sample-course-v2 --change "补充并发写入与组提交实验"
```

行为保证：
- 上一版成片与元数据完整归档至 `courses/<courseId>/history/v1/` 并写入 `archives` 表，仍可在片库历史视图中回看与检索；
- 收藏自动合并；播放进度与个人笔记中的 `[MM:SS]` 时间戳仅在两版存在唯一同名锚点且偏移有效时自动迁移，无法安全定位的保留 `[v1 MM:SS]` 标记；
- 若新版课程包未附带 `guide.md` 而旧版有讲义，自动继承旧版讲义并重写内部视频链接。

### 4.3 配置主题级导学与交互架构图

通过 `vedio topic set --from-json` 正式写入 `metadata/topics.json`（无需手工编辑片库 JSON 或绕过 CLI）：

```bash
vedio topic set \
  --category "编程与源码学习" \
  --name "存储引擎与持久化" \
  --from-json examples/sample-course/topic.json
```

> 说明：`topic.json` 中的 `stages[].videos` 会在读取主题视图时自动过滤掉尚未存在于当前片库的视频 ID。因此示例包 `examples/sample-course/topic.json` 初始保留空的 `videos: []` 占位（磁盘完整保存）；待课程发布并获得实际 16 位视频 ID 后，可将对应 ID 填入 `stages[].videos`（与 `bridges` / `architecture.nodes[].videos`）以在学习路径视图中展开阶段卡片。

后续如需重命名主题并同步更新该主题下所有视频的 `metadata/<id>.json` 与 FTS5 索引：

```bash
vedio topic rename storage-engine-wal --name "存储引擎与 WAL"
```

### 4.4 发布后核验

```bash
vedio check --quick
vedio search "os.fsync"
vedio search --file engine.py --line 47
```
