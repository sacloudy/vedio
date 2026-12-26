# Vedio v2 Architecture & Interface Contract (Frozen)

> 本文档是 Vedio v2 仓库的**唯一真相来源（Single Source of Truth）**。前端、后端、Tauri 桌面壳、CLI 与用户文档均严格遵守本契约。

---

## 1. 设计目标与核心不变量

1. **两层数据模型（取代旧版四层重叠架构）**：
   - **Layer 1（可移植磁盘事实源）**：`metadata/<id>.json`（单片完整事实源）+ `metadata/topics.json`（主题级导学）+ `guides/<id>/guide.md`（Markdown 讲义）+ `source-maps/<id>/snapshot/`（自包含源码快照）。
   - **Layer 2（SQLite 个人态与统一全文索引）**：`database/library.sqlite3` 仅保存观看进度、收藏、个人笔记、版本链、归档索引与统一 FTS5 检索表。
   - **明确移除**：彻底取消 `reading-guides.json`、`introductions.json`、`study_edits`（30 字段覆盖层）、`study_topics`、`study_intro_names` 以及 `chapters`/`segments` 双写。
2. **双态视频模型**：
   - `kind: "raw"`（原始视频）：拖拽或导入即可收录，支持随时在线添加时间锚点（`anchors`）与简短 Markdown 讲解（`guide.md`），无需制作工程。
   - `kind: "course"`（源码课程）：由标准课程目录包经 `vedio publish` / `vedio update` 交付，携带完整字幕、源码时间轴与**库内自包含源码快照**，不依赖外部工程路径永久存在。
3. **内容寻址与零转码**：
   - 视频 ID 固定为**全文件 SHA-256 前 16 位小写十六进制**（`^[a-f0-9]{16}$`）。
   - 视频直出原片流（支持 HTTP Range），不做转码；macOS 复制优先 APFS CoW 克隆（`cp -c -p`）。
4. **严格本地安全边界**：
   - 仅监听 `127.0.0.1`；所有写操作要求本机同源 + `application/json`；HTTP 不暴露删除、命令执行、任意文件读写或外部编辑器启动接口；特权操作仅经 Tauri 私有 stdin/stdout JSONL 管道执行。
5. **时间与编码约定**：
   - 所有时间点均为非负有限浮点秒（`float >= 0`，禁止 `NaN`/`Infinity`）；日期为含时区的 ISO 8601 字符串；所有磁盘 JSON/Markdown 均使用 UTF-8 原子写入（写临时文件 + `fsync` + `os.replace`）。

---

## 2. 片库磁盘目录规范

默认根目录为 `~/Movies/视频库`，可通过环境变量 `VEDIO_HOME` 或 CLI `--root` 指定。库根目录及其子目录均禁止为符号链接（`0o700` 权限）。

```text
<VEDIO_HOME>/
├── videos/                     # 第一层真实成片（支持 .mp4 .m4v .mov .mkv .webm .avi .mpg .mpeg .ogv）
├── metadata/
│   ├── <16-hex-id>.json        # 单片完整事实源（Layer 1）
│   └── topics.json             # 主题级导学与分组元信息（Layer 1）
├── guides/<id>/
│   └── guide.md                # 统一 Markdown 讲解/讲义（原始视频可在线从零创建）
├── subtitles/                  # 字幕文件（<id>.srt/.vtt 或 <id>/<lang>.srt）
├── screenshots/<id>/           # 讲义插图（.jpg .jpeg .png .webp .avif .gif）
├── source-maps/<id>/
│   ├── source-map.json         # 源码时间轴归档
│   ├── snapshot/<repo-rel>     # 自包含源码只读快照（与 sources[].sha256 强校验）
│   └── experiments/<rel>       # 脱敏实验代码/结果文件
├── covers/<id>.jpg             # 封面抽帧
├── courses/<courseId>/
│   ├── current.json            # 受管课程当前发布指针
│   └── history/v<N>/           # 受管历史成片、metadata.json、publication.json、state.json
├── database/
│   ├── library.sqlite3         # Layer 2 SQLite（WAL 模式，0o600）
│   └── .publish.lock           # 跨进程 fcntl 读写锁
├── inbox/                      # vedio open 投递的 0 字节导航请求文件（120s TTL）
└── records/trash/<id>/         # 废纸篓删除恢复回执 JSON
```

---

## 3. Layer 1：磁盘源数据 Schema

### 3.1 `metadata/<id>.json`（单片完整事实源）

单一文件承载该视频的全部事实元数据。所有字段严格校验（`extra="forbid"`, `allow_inf_nan=False`）。

| 字段 | 类型 | 必填 / 默认值 | 约束与语义 |
| --- | --- | --- | --- |
| `schemaVersion` | `int` | 默认 `2` | 固定为 `2` |
| `id` | `string` | 必填 | `^[a-f0-9]{16}$`，必须等于 `sha256[:16]` |
| `sha256` | `string` | 必填 | `^[a-f0-9]{64}$`，成片完整 SHA-256 |
| `file` | `string` | 必填 | 相对库根路径，当前片为 `videos/<filename>` |
| `title` | `string` | 必填 | 1–500 字符，单行（无 `\x00`/`\r`/`\n`） |
| `kind` | `"raw" \| "course"` | 默认 `"raw"` | 双态视频类型：原始视频或完整源码课程 |
| `category` | `string` | 默认 `"其它视频"` | 1–200 字符，单行；源码课默认 `"编程与源码学习"` |
| `topic` | `string` | 默认 `"待分类"` | 1–200 字符，单行；与 `topics.json` 的 `(category, name)` 对应 |
| `tags` | `string[]` | 默认 `[]` | 最多 40 项，每项 1–60 字符单行，按首次出现顺序去重 |
| `role` | `"core" \| "elective" \| "archive"` | 默认 `"core"` | 学习角色：主课 / 选修 / 归档历史 |
| `order` | `int` | 默认 `999` | 主题内排序权重，`1..999` |
| `projects` | `string[]` | 默认 `[]` | 关联开源项目名，最多 20 项，每项 1–60 字符去重 |
| `summary` | `string` | 默认 `""` | 单片核心简介/学习目标，最多 8000 字符（统一取代旧 `background`/`content`/`goal`） |
| `duration` | `float` | 必填 | `>= 0`，单位秒 |
| `size` | `int` | 必填 | `>= 0`，字节数 |
| `width` | `int` | 必填 | `>= 0` |
| `height` | `int` | 必填 | `>= 0` |
| `codec` | `string` | 默认 `""` | 视频编码名（如 `h264`/`vp9`） |
| `audio` | `bool` | 默认 `true` | 是否含音轨 |
| `created` | `string` | 必填 | ISO 8601 时间戳 |
| `original` | `string` | 默认 `""` | 原始来源路径（仅记录，不作为播放路径） |
| `cover` | `string` | 默认 `""` | 相对库根封面路径 `covers/<id>.jpg` 或 `""` |
| `anchors` | `Anchor[]` | 默认 `[]` | **唯一时间轴分段结构**（彻底取代 `chapters`/`segments` 双写），最多 1000 项，`time` 严格递增且 `0 <= time < duration` |
| `concepts` | `Concept[]` | 默认 `[]` | 跨项目知识点时间戳，最多 1000 项，`(name, time)` 唯一 |
| `cues` | `Cue[]` | 默认 `[]` | 主字幕轨（时间升序，`0 <= start < end <= duration`） |
| `extraCues` | `Cue[]` | 默认 `[]` | 其他语言字幕，写入磁盘并进入 FTS5 索引，不混入主字幕轨 |
| `sources` | `Source[]` | 默认 `[]` | 源码时间轴条目，按 `start` 升序 |
| `guide` | `string` | 默认 `""` | 指向 `guides/<id>/guide.md`（或库内 `.md`）的相对路径 |
| `resources` | `Resource[]` | 默认 `[]` | 配套资料列表，仅限 `guides` / `subtitles` / `screenshots` / `source-maps` |
| `courseId` | `string` | 默认 `""` | `""` 或 `^[a-z0-9][a-z0-9_-]{0,79}$` |
| `version` | `int` | 默认 `0` | 非负整数；受管课程从 `1` 递增 |
| `managedByVedio` | `bool` | 默认 `false` | 是否由 `vedio publish` 受管交付 |
| `repository` | `Repository \| null` | 默认 `null` | `{ "path": string, "commit": string }`（可选） |
| `autoCaption` | `string` | 默认 `""` | 内部字段：同名字幕自动导入的 stat 指纹 |
| `trashRecord` | `string` | 默认 `""` | 废纸篓删除墓碑，指向 `records/trash/<id>/...json` |
| `archivedTrash` | `bool` | 默认 `false` | 标记被移入废纸篓的是否为历史归档版 |

#### 子对象结构

```json
// Anchor（统一分段/章节/时间锚点）
{
  "time": 67.125,          // float, 0 <= time < duration, 严格递增
  "endTime": 142.5,        // float | null, 可选, 若提供须 time < endTime <= duration
  "title": "检查重放条件",   // string, 1..500, 单行
  "note": "比对检查点与工具策略", // string, 默认 "", <= 4000
  "concepts": ["故障恢复", "安全重放"] // string[], 默认 [], <= 20, 每项 1..60
}

// Concept
{ "name": "故障恢复", "time": 67.125 }

// Cue
{ "start": 0.0, "end": 4.1, "text": "字幕内容" }

// Source（自包含快照优先）
{
  "start": 456.533,
  "end": 470.2,
  "path": "source-maps/<id>/snapshot/packages/durable/src/harness/tool.ts",
  "externalPath": "/Users/.../packages/durable/src/harness/tool.ts", // 可选：原仓库绝对路径
  "line": 207,
  "endLine": 210,
  "symbol": "ToolTask.execute",
  "sha256": "<64-hex>",
  "snippet": "带换行的原文片段",
  "firstLine": 201,
  "verificationBasis": "snapshot" // "snapshot" | "manifest" | "import"
}

// Resource
{ "name": "学习讲义", "file": "guides/<id>/guide.md" }
```

#### 源码 `verified` 与 `cursorTarget` 核验规则（服务端实时计算）
1. **优先核验库内自包含快照**：若 `path` 是 `source-maps/<id>/snapshot/...` 下的合法普通文件（无软链、体积 `< 20 MiB`）且其 SHA-256 等于 `source.sha256`：
   - `verified = true`；
   - 若同时提供了 `externalPath`，且该绝对路径存在、无软链、位于允许目录内（默认 `~/code`、`~/llm-code`、`~/code-videos`、`~/.t3/projects`、或环境变量 `VEDIO_SOURCE_ROOTS` 冒号分隔目录列表）且 SHA-256 亦完全匹配，则 `cursorTarget = externalPath`（在原项目打开）；否则 `cursorTarget = str(root / path)`（在库内只读快照打开）。
2. **兼容外部绝对路径**：若 `path` 本身是绝对路径（如旧库迁移未落盘快照），仅当其位于允许目录内、无隐藏段与软链、体积 `< 20 MiB` 且 SHA-256 匹配时 `verified = true` 且 `cursorTarget = path`。
3. 其他任何情况 `verified = false`、`cursorTarget = ""`，前端禁用 Cursor 跳转，Sidecar `open_source` 拒绝执行。

---

### 3.2 `metadata/topics.json`（主题级导学，取代 `introductions.json`）

单片简介已下沉至各 `metadata/<id>.json` 的 `summary` 字段，`topics.json` 仅保存主题级导学结构。文件大小上限 8 MiB。

```json
{
  "schemaVersion": 1,
  "topics": [
    {
      "slug": "pi-runtime",
      "category": "编程与源码学习",
      "name": "Pi 与运行时",
      "summary": "梳理智能体执行循环、检查点与工具重放边界。",
      "order": 1,
      "stages": [
        { "title": "基础主线", "summary": "先看执行模型", "videos": ["a1b2c3d4e5f60708"] }
      ],
      "bridges": {
        "a1b2c3d4e5f60708": {
          "label": "第 1 站",
          "takeaway": "理解 safe replay 双重判断",
          "nextPrompt": "接着看持久化提交边界"
        }
      },
      "architecture": {
        "caption": "核心模块拓扑",
        "width": 760,
        "height": 240,
        "nodes": [
          { "id": "harness", "label": "Tool Harness", "role": "调度与重放", "x": 40, "y": 40, "w": 160, "h": 54, "videos": ["a1b2c3d4e5f60708"] }
        ],
        "edges": [
          { "source": "harness", "target": "store", "label": "checkpoint" }
        ]
      },
      "glossary": [
        { "term": "Safe Replay", "meaning": "重启后可安全重跑的只读工具标记" }
      ],
      "capstone": {
        "checklist": ["能指出工具重放判定的两个必要条件"],
        "scenario": "进程在工具执行返回前崩溃，重启后应如何恢复？",
        "hint": "检查 intent 持久化与工具声明的 replay 标记"
      },
      "references": [
        { "title": "官方文档", "text": "核心架构说明", "url": "https://example.org/docs" }
      ]
    }
  ]
}
```

校验约束：
- `slug`：`^[a-z0-9][a-z0-9_-]{0,79}$`，全局唯一，改名时 `slug` 不变。
- `(category, name)` 全局唯一；`category` / `name` 1–200 字符单行；`summary` `<= 4000`；`order` `1..999`（默认 `999`）。
- `stages` 最多 12 项；`glossary` 最多 30 项；`references` 最多 20 项（`url` 可选，仅允许不含凭据的 `https://` 链接）；`architecture.nodes` 最多 16 项、`edges` 最多 28 项（读取时自动过滤不存在于本库或自环的边/视频 ID）。

---

## 4. Layer 2：SQLite Schema（`database/library.sqlite3`）

数据库启用 `PRAGMA journal_mode=WAL` 与 `0o600` 权限。**严禁创建 `study_edits`、`study_topics`、`study_intro_names` 表。**

```sql
CREATE TABLE IF NOT EXISTS videos (
  id TEXT PRIMARY KEY,
  summary TEXT NOT NULL,       -- 序列化 VideoSummary 基础字段（不含 cues/sources/anchors/resources）
  details TEXT NOT NULL,       -- 序列化 {anchors, concepts, cues, sources, resources}
  meta_stamp TEXT NOT NULL,    -- metadata/<id>.json stat 指纹
  media_stamp TEXT NOT NULL,   -- videos/<file> stat 指纹
  guide_stamp TEXT NOT NULL DEFAULT '', -- guides/<id>/guide.md stat 指纹
  available INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS state (
  id TEXT PRIMARY KEY,
  progress REAL NOT NULL DEFAULT 0,
  favorite INTEGER NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '',
  last_played TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS versions (
  previous TEXT PRIMARY KEY,
  following TEXT NOT NULL UNIQUE,
  entry_id TEXT NOT NULL,      -- course:<courseId> 或 video:<rootId>
  description TEXT NOT NULL DEFAULT '',
  undo TEXT,                   -- NULL 表示受管发布（不可手工撤销）；非空为手动关联回滚快照 JSON
  CHECK (previous <> following)
);

CREATE TABLE IF NOT EXISTS archives (
  id TEXT PRIMARY KEY,
  summary TEXT NOT NULL,
  details TEXT NOT NULL,
  media_stamp TEXT NOT NULL
);

CREATE VIEW IF NOT EXISTS study_media AS
  SELECT id, summary, details, media_stamp, available, 0 AS archived FROM videos
  UNION ALL
  SELECT id, summary, details, media_stamp, 1 AS available, 1 AS archived FROM archives a
  WHERE NOT EXISTS (SELECT 1 FROM videos v WHERE v.id = a.id);

CREATE VIRTUAL TABLE IF NOT EXISTS lookup USING fts5(
  id UNINDEXED,
  kind UNINDEXED,              -- 统一 6 类枚举：video | anchor | guide | note | subtitle | source
  start UNINDEXED,             -- 跳转秒数（float）
  label UNINDEXED,             -- 展示文本/片段摘要
  body,                        -- NFKC + casefold 规范化检索正文
  tokenize='trigram'
);
```

### 统一 FTS5 索引与检索规则
- **`lookup.kind` 统一枚举（SQLite 与 API 完全一致，共 6 类）**：
  1. `video`（`start = 0.0`）：标题、分类、主题、标签、关联项目、`summary`；若文件名与标题不同，原始文件名不再额外混入干扰。
  2. `anchor`（`start = anchor.time`）：锚点 `title`、`note` 及 `concepts`（外加独立 `concepts` 条目）。
  3. `guide`（`start = 0.0` 或 Markdown 段落中的视频时间锚点 `#t=<sec>` / `[mm:ss]`）：`guides/<id>/guide.md` 按标题/段落切块索引，每块保留首个可解析时间戳，找不到则为 `0.0`。
  4. `note`（`start = 0.0` 或该行首个 `[mm:ss]`/`[h:mm:ss]` 对应秒数）：个人 `state.notes` 按非空行切分索引；`PATCH /api/videos/{vid}` 更新笔记时在**同一 SQLite 事务内**实时重建该视频的 `kind='note'` 索引行。
  5. `subtitle`（`start = cue.start`）：主字幕 `cues` 与次字幕 `extraCues`。
  6. `source`（`start = source.start`）：`symbol`、`path`、`line` 与源码 `snippet`。
- **双模多词 AND 匹配**：查询词 `q` 经 `unicodedata.normalize("NFKC", q.strip()).casefold()` 规范化后按空白拆分为多个词元（`tokens = term.split()`）：
  - `len(tok) >= 3` 的词元组合为单条 FTS5 trigram `l.body MATCH '"t1" AND "t2"'`。
  - `1 <= len(tok) <= 2` 的词元分别叠加 `instr(l.body, ?) > 0`（精确覆盖短中英文词及中英混合多词检索）。
- **排序优先级**：`video (0) < anchor (1) < source (2) < guide (3) < note (4) < subtitle (5)`，同类型内按 `id, start` 排序。

---

## 5. REST API 契约（`127.0.0.1` 同源独占）

### 5.1 安全中间件约定
- 仅接受 `Host` 为 `127.0.0.1[:port]` 或 `localhost[:port]`。
- 除顶层浏览器 document 导航（`GET/HEAD /` 或 `/index.html`，`Sec-Fetch-Mode: navigate`）外，拒绝 `Sec-Fetch-Site` 为 `cross-site` 或 `same-site` 的请求。
- 非 `GET`/`HEAD` 请求必须满足：`Origin` 与 `Referer` 同源（若存在），且 `Content-Type` 为 `application/json`。
- 全局响应头：`X-Content-Type-Options: nosniff`、`Cross-Origin-Resource-Policy: same-origin`、`Referrer-Policy: no-referrer`、严格 CSP（`frame-ancestors 'none'`）；`/api/*` 默认 `Cache-Control: private, no-store`；禁用 FastAPI `/docs` `/redoc` `/openapi.json`。
- 错误统一返回 `{"detail": "中文错误说明"}`，使用标准 HTTP 状态码（`400`/`403`/`404`/`409`/`422`）。

### 5.2 路由明细与精确字段名

#### 系统与管理
| 方法与路径 | 请求体 | 响应体 |
| --- | --- | --- |
| `GET /api/health` | — | `{"app": "Vedio", "version": "2.0.0"}` |
| `GET /api/management` | — | `{"root": string, "total": int, "size": int, "missing": int, "free": int, "duplicates": string[][], "archivedCount": int}` |
| `POST /api/rescan` | `{}` | `{"added": int, "updated": int, "total": int}` |

#### 视频列表、详情与观看状态
- **`VideoSummary` 对象结构**（`GET /api/videos` 数组项及各更新接口返回值）：
  ```json
  {
    "id": "a1b2c3d4e5f60708",
    "title": "Pi Durable 源码讲解",
    "kind": "course",
    "category": "编程与源码学习",
    "topic": "Pi 与运行时",
    "tags": ["Pi", "Durable"],
    "role": "core",
    "order": 1,
    "projects": ["Pi Durable"],
    "summary": "说明重启后安全重放的判定边界。",
    "courseId": "pi-durable-restart-zh",
    "version": 1,
    "duration": 612.5,
    "size": 125000000,
    "width": 1920,
    "height": 1080,
    "codec": "h264",
    "audio": true,
    "created": "2026-12-12T10:00:00+08:00",
    "file": "videos/Pi-Durable.mp4",
    "original": "",
    "cover": "/api/videos/a1b2c3d4e5f60708/cover",
    "guide": "guides/a1b2c3d4e5f60708/guide.md",
    "available": true,
    "archived": false,
    "progress": 120.5,
    "favorite": true,
    "lastPlayed": "2026-12-26T10:00:00.000+08:00",
    "anchorCount": 8,
    "cueCount": 140,
    "sourceCount": 24,
    "hasGuide": true,
    "hasNote": true,
    "entryId": "course:pi-durable-restart-zh",
    "previousId": "",
    "nextId": "",
    "versionChange": "",
    "versionManaged": false
  }
  ```
- `GET /api/videos?includeArchived=false`：返回 `VideoSummary[]`（默认仅当前片；传 `includeArchived=true` 一并返回 `archives` 中的历史版本，按 `created` 倒序）。
- `GET /api/videos/{vid}`：返回 `VideoDetail`（支持查询归档片；不存在返回 `404`）：
  - 在 `VideoSummary` 基础上增加：
    - `anchors: Anchor[]`
    - `concepts: Concept[]`
    - `cues: Cue[]`
    - `sources: (Source & { verified: boolean, cursorTarget: string })[]`
    - `resources: (Resource & { url: string })[]`
    - `notes: string`
    - `versions: { id: string, title: string, version: number, change: string, archived: boolean, managed: boolean, current: boolean }[]`（当前视频所属版本链按旧→新排序，若无版本链则返回仅含自身的 1 项数组）。
- `PATCH /api/videos/{vid}`（观看状态更新，支持当前片与归档片）：
  - 请求体：`{"progress"?: number (>=0), "favorite"?: boolean, "notes"?: string (<=100000)}`（至少提供 1 个非 `null` 字段，否则 `422`）。
  - 行为：仅当提交 `progress` 时更新 `last_played`（截断到 `[0, duration]`）；当提交 `notes` 时在同一事务同步重建 `lookup` 中 `kind='note'` 索引。
  - 响应：更新后的 `VideoSummary`。

#### 轻量元数据、时间锚点与在线 Markdown 讲解（直写 Layer 1）
- `PATCH /api/videos/{vid}/meta`（仅允许当前非归档片，归档片返回 `409`）：
  - 请求体（局部更新，至少 1 个非 `null` 字段）：
    ```json
    {
      "title": "...",
      "kind": "raw",
      "category": "编程与源码学习",
      "topic": "Pi 与运行时",
      "tags": ["Pi"],
      "role": "core",
      "order": 1,
      "projects": ["Pi Durable"],
      "summary": "..."
    }
    ```
  - 行为：校验后在排他媒体锁内原子写回 `metadata/<vid>.json`，同步更新 `videos` 表和 `lookup` 中 `kind='video'` 索引（若设置 `role` 非 `"archive"` 但该片已有 `nextId`，返回 `409`）。
  - 响应：更新后的 `VideoSummary`。
- `PUT /api/videos/{vid}/anchors`（全量替换当前视频锚点，归档片返回 `409`）：
  - 请求体：`{"anchors": Anchor[]}`（允许空数组清空；`time` 严格递增且 `0 <= time < duration`；`endTime` 若提供须 `time < endTime <= duration`）。
  - 行为：在排他媒体锁内原子写回 `metadata/<vid>.json` 的 `anchors`，同步更新 `videos` 与 `lookup` 中 `kind='anchor'` 索引。
  - 响应：`{"ok": true, "anchors": Anchor[]}`。
- `GET /api/videos/{vid}/guide`（支持当前片与归档片）：
  - 响应：`{"exists": boolean, "path": string, "content": string, "updatedAt": string}`（无讲义时 `exists: false, path: "", content: "", updatedAt: ""`）。
- `PUT /api/videos/{vid}/guide`（在线创建或编辑简短文本讲解，归档片返回 `409`）：
  - 请求体：`{"content": string}`（最大 `500_000` 字符）。
  - 行为：在排他媒体锁内原子写入 `guides/<vid>/guide.md`（若原 `metadata/<vid>.json` 已指向其他库内 `.md` 则写入该文件，否则创建 `guides/<vid>/guide.md` 并同步更新 `metadata/<vid>.json` 的 `guide` 与 `resources`）；同步更新 `videos.guide_stamp` 及 `lookup` 中 `kind='guide'` 索引。
  - 响应：`{"ok": true, "path": "guides/<vid>/guide.md", "updatedAt": string}`。

#### 媒体流与受控静态资源（均支持 `GET` / `HEAD`）
- `GET/HEAD /api/videos/{vid}/stream`：校验 `media_stamp` 与路径安全后直出原片（`FileResponse` 原生支持 HTTP Range）。
- `GET/HEAD /api/videos/{vid}/cover`：返回封面 JPEG，`Cache-Control: private, max-age=300`。
- `GET/HEAD /api/videos/{vid}/resources/{index}`：仅允许 `guides` / `subtitles` / `screenshots` / `source-maps` 下的非软链文件；**强制响应头 `Content-Security-Policy: sandbox; default-src 'none'; frame-ancestors 'none'`**；文本类返回 `text/plain; charset=utf-8`，图片直出，其余 `application/octet-stream` 下载。
- `GET/HEAD /api/videos/{vid}/resources/{index}/images/{filename}`：仅当第 `index` 个资源为 Markdown 讲义时，返回 `screenshots/<vid>/<filename>`。

#### 主题导学管理（直写 `metadata/topics.json`）
- `GET /api/topics`：返回 `TopicView[]`（融合 `metadata/topics.json` 与库内实际存在的 `(category, topic)`；若某分组仅存在于视频中尚未写入 `topics.json`，自动补齐只读视图项含 `videoCount`、`ephemeral: true`）。每项包含 `Topic` 全部字段 + `videoCount: int`、`ephemeral: boolean`。
- `POST /api/topics`：
  - 请求体：`{"slug"?: string, "category": string, "name": string, "summary"?: string, "order"?: int, "stages"?, "bridges"?, "architecture"?, "glossary"?, "capstone"?, "references"?}`。
  - 校验：同 `category` 下 `name` 重复或 `slug` 重复返回 `409`；空名返回 `422`。未传 `slug` 时后端生成唯一 slug。
  - 响应：新建的 `TopicView`。
- `PATCH /api/topics/{slug}`：
  - 请求体：上述 `Topic` 任意子集（不含 `slug`；`slug` 不可变）。
  - 行为：在排他媒体锁内原子更新 `metadata/topics.json`；**若 `category` 或 `name` 发生变化**，同步原子更新原分组下所有 `metadata/<id>.json`（含墓碑记录）、`videos` 表、`lookup` 中 `kind='video'` 索引与 `versions.undo` 快照，保证改名全链路一致。原 `slug` 不存在返回 `404`，目标 `(category, name)` 冲突返回 `409`。
  - 响应：更新后的 `TopicView`。

#### 版本链管理
- `POST /api/versions/link`：
  - 请求体：`{"previous": MediaId, "next": MediaId, "change"?: string (<=4000)}`。
  - 校验：禁止自环、分叉、连接已有后继的旧片、把已有前驱/后继的链作为新版、把 `role=="archive"` 的独立片直接当新版、或把受管课程当手工旧片（违规返回 `409`，缺失返回 `404`）。
  - 迁移规则：将 `previous` 标记为 `role="archive"`（写回 `metadata/<previous>.json`），按同名唯一锚点保守迁移 `progress` / `notes` 时间戳 / `concepts`，收藏取或合并，若新版无 `guide` 则自动继承旧版 `guide.md`；记录字段级快照至 `versions.undo`。
  - 响应：`{"ok": true, "entryId": string}`。
- `POST /api/versions/undo`：
  - 请求体：`{"previous": MediaId, "next": MediaId}`。
  - 校验：仅允许撤销链尾且 `undo IS NOT NULL`（非受管发布）的一对，按字段快照仅回滚关联后未手动修改的字段。
  - 响应：`{"ok": true}`。

#### 统一全文检索（取代前端本地 `.includes()` 扫描）
- `GET /api/search?q=<string>&kind=<optional>&limit=<1..2000,default=200>&includeHistory=<bool,default=true>`
  - `q` 最大长度 `256`；空白返回 `[]`。
  - `kind` 可选，取 `video | anchor | guide | note | subtitle | source` 或逗号分隔子集。
  - 响应：`SearchHit[]`
    ```json
    [
      {
        "id": "a1b2c3d4e5f60708",
        "kind": "source",
        "start": 456.533,
        "text": "ToolTask.execute  source-maps/a1b2c3d4e5f60708/snapshot/tool.ts:207",
        "snippet": "if (replay === \"safe\" && tool?.replay === \"safe\") {",
        "videoTitle": "Pi Durable 源码讲解",
        "category": "编程与源码学习",
        "topic": "Pi 与运行时",
        "archived": false
      }
    ]
    ```
  - 前端搜索框**仅调用 `GET /api/search`** 并按 `kind` 筛选展示，不再维护独立的本地字符串扫描逻辑。

---

## 6. Tauri Desktop IPC 协议（`desktop.js` ↔ `main.rs` ↔ `desktop.py`）

延续最小权限安全架构：
- `src-tauri/permissions/desktop.toml` 仅声明单一自定义命令 `desktop`。
- 运行时通过 `CapabilityBuilder::new("worker").local(false).window("main").remote(format!("{origin}/*"))` 动态仅对本机 Sidecar 实际监听的 `127.0.0.1:<port>` 授予 `local-actions`、`core:window:allow-start-dragging`、`core:window:allow-internal-toggle-maximize`。
- `on_navigation` 锁定主窗口仅访问 `origin/`；`on_new_window` 仅放行 `http`/`https` 交由系统浏览器打开。
- **`probe` 仅编译期开启**：`smoke.js` 与 `probe` 分支严格包裹在 `#[cfg(feature = "smoke")]` 中，默认 `cargo build --release` 零测试后门代码。

### 6.1 前端注入桥 `window.vedioDesktop`（`desktop.js`，冻结只读）
```ts
interface VedioDesktopBridge {
  readonly titlebar: 'overlay'
  reveal(id: string): Promise<void>          // 在访达显示指定视频，空串打开 videos/
  revealCurrent(): Promise<void>             // 在访达显示当前播放视频
  trash(id: string): Promise<void>           // 请求废纸篓删除（Rust 弹原生确认框）
  choose(): Promise<void>                    // 弹出原生文件/目录选择器导入视频或课程包
  update(id: string): Promise<void>          // 【新增】为指定视频弹出原生选择器更新版本
  search(): void                             // 聚焦搜索框
  receive(event: DesktopEvent): void         // 接收 Rust 推送的事件
}
```
同时 `desktop.js` 捕获点击 `cursor://file/...` 与 `/api/videos/<16-hex>/resources/<index>` 链接，转为 `desktop("source", vid, link)` 与 `desktop("resource", vid, index)`。

### 6.2 单一 Tauri 命令 `desktop(action, id, detail)` 白名单
| `action` | 参数校验 | Rust 动作 / 写入 Sidecar `stdin` JSONL |
| --- | --- | --- |
| `ready` | 无 | 写入 `{"op":"ready"}` |
| `choose` | 无 | 弹出原生文件选择器（视频文件）后写 `{"op":"import","paths":[...]}` |
| `update` | `id` 为 16 位 hex | **弹出原生选择器（允许选单个新视频文件或课程包目录）**，选中后写 `{"op":"update","id":id,"path":selected}` |
| `reveal` | `id` 为空或 16 位 hex | 写入 `{"op":"reveal","id":id}` |
| `trash` | `id` 为 16 位 hex | 写入 `{"op":"confirm","id":id}`（两段式确认） |
| `source` | `id` 为 16 位 hex，`detail.len() < 8192` | 写入 `{"op":"source","id":id,"link":detail}` |
| `resource` | `id` 为 16 位 hex，`detail` 为 `u32` | 写入 `{"op":"resource","id":id,"index":n}` |
| `probe` | **仅 `#[cfg(feature = "smoke")]` 编译** | 打印 `VEDIO_SMOKE <detail>` 到 stderr |

### 6.3 Sidecar `stdout` JSONL 事件（`desktop.py` → `main.rs` → `desktop.js`）
- **启动握手（首行）**：`{"port": 4319, "pid": 12345}`（Rust 严格校验 `pid == child.id()`）。
- **废纸篓确认**：`{"confirm": "<filename>", "id": "<16-hex>", "stamp": "<stat-stamp>", "title": "<title>", "archived": false}` → Rust 弹原生 `rfd::MessageDialog`，用户点「移到废纸篓」后 Rust 回发 `{"op":"trash","id":...,"stamp":...}`。
- **前端广播事件**：
  - `{"watch": "<16-hex>", "reload": true}`：跳转 `#/watch/<id>` 并刷新数据（用于 `vedio open` 或 `update` 完成后自动切到新版）。
  - `{"reload": true, "total"?: number}`：触发 `window.dispatchEvent(new Event("vedio:reload"))`。
  - `{"removed": "<16-hex>", "reload": true, "message": "..."}`：若当前正在观看该片则退回 `#/`。
  - `{"message": "...", "error"?: boolean, "busy"?: boolean}`：展示底部状态提示条。
  - `{"drag": boolean}` / `{"closed": boolean}`：拖拽遮罩与窗口关闭暂停保活。

### 6.4 桌面与 CLI 统一的 `update` 更新语义
当对目标视频 `old_id` 执行 `update(target, new_source)`（`new_source` 可为单个视频文件或含 `course.json` 的标准课程包目录）：
1. 若目标为受管课程（`managedByVedio=true` 且有 `courseId`）且 `new_source` 为课程包：校验同 `courseId` 且 `version > old.version`（若包内未写 `version` 自动递增 `old.version + 1`），归档旧片到 `courses/<courseId>/history/v<N>/`、写入 `archives` 并提交新版。
2. 若目标为普通视频或单视频文件更新：导入新版成片（生成新 16 位 ID），在排他锁内归档/标记旧片 `role="archive"`，建立版本链 `old_id -> new_id`，执行**安全迁移**：
   - 收藏合并（`favorite = old OR new`）；
   - 播放进度与笔记 `[mm:ss]` 时间戳按同名唯一锚点保守偏移映射（无法映射的保留 `[vN mm:ss]` / `[旧版 <id8> mm:ss]`）；
   - 若新版未自带 `anchors` 且旧版有 `anchors`，按时长边界保留有效锚点或空（不猜测越界时间）；若新版未自带 `guide.md` 且旧版有 `guide.md`，自动复制旧版 `guide.md` 至新版 `guides/<new_id>/guide.md` 并重写视频路径链接；
   - 桌面端完成后推送 `{"watch": new_id, "reload": true, "message": "已更新到新版本，进度与笔记已迁移"}`。

---

## 7. 10 个正交 CLI 子命令协议（`vedio`）

所有命令均支持 `--root <path>`（默认 `VEDIO_HOME` 或 `~/Movies/视频库`）。成功时 `stdout` 输出**单个 UTF-8 JSON 对象或数组**且退出码 `0`；日志写 `stderr`；失败时输出 `vedio: <原因>` 到 `stderr` 并返回非零退出码。

| # | 子命令 | 语法与核心参数 | 职责与输出摘要 |
| --- | --- | --- | --- |
| 1 | `import` | `vedio import <video-or-dir> [--title T] [--category C] [--topic TP] [--tag TAG]... [--root R]` | 一步导入普通视频（及同名字幕）为 `kind="raw"`，不删除原件。返回 `{status, id, title, file, cueCount}`（目录返回列表）。 |
| 2 | `publish` | `vedio publish <course-dir-or-course.json> [--root R]` | 发布标准课程目录包为 `kind="course"`，校验媒体/字幕/源码哈希，将引用的源码复制到 `source-maps/<id>/snapshot/`。返回 `{status, id, courseId, version, file, anchorCount, cueCount, sourceCount, snapshotCount}`。 |
| 3 | `update` | `vedio update <id-or-course-id> <new-video-or-course-dir> [--change MSG] [--root R]` | 统一版本更新（归档旧片 + 导入新版 + 安全迁移进度/锚点/讲解/笔记）。返回 `{status, previousId, id, courseId, version, migrated}`。 |
| 4 | `topic` | `vedio topic list [--root R]`<br>`vedio topic set --category C --name N [--slug S] [--summary S] [--order K] [--from-json FILE] [--root R]`<br>`vedio topic rename <slug> [--category C] [--name N] [--summary S] [--root R]` | 正式的主题管理 CLI（直写 `metadata/topics.json` 并同步重命名受影响视频，彻底取代外部旁路脚本）。 |
| 5 | `list` | `vedio list [--category C] [--topic TP] [--kind raw\|course] [--include-archived] [--root R]` | 列出视频摘要数组（含 `id, courseId, version, kind, title, category, topic, role, order, file, available, archived`）。 |
| 6 | `search` | `vedio search [query] [--file PATH] [--line N] [--kind K] [--limit 30] [--include-history] [--root R]` | 统一后端 FTS5 检索（支持 6 类 `kind` 与 `--file`/`--line` 精确源码定位）。 |
| 7 | `check` | `vedio check [--quick] [--root R]` | 全量校验元数据 Schema、视频文件存在与大小/SHA-256（`--quick` 跳过视频全量哈希）、封面、资源、源码快照与时间轴合法性。返回 `{ok, total, archived, size, sha256, issues}`。 |
| 8 | `doctor` | `vedio doctor [--root R]` | 检查 `ffmpeg`/`ffprobe`、SQLite 版本与 FTS5 `trigram` 支持。返回 `{ok, root, sqlite, fts5, ffmpeg, ffprobe}`。 |
| 9 | `migrate` | `vedio migrate <legacy-root> <target-root> [--dry-run]` | **只读**旧版片库（如旧 `~/Movies/视频库`），合并 4 层元数据（`metadata/<id>.json` + `introductions.json` + `reading-guides.json` + `library.sqlite3` 的 `state`/`study_edits`/`study_versions`/`study_archives`）到新版 2 层格式，将可核验外部源码复制到 `source-maps/<id>/snapshot/`，并迁移观看状态。绝不修改 `legacy-root`。 |
| 10 | `open` | `vedio open [id-or-course-id] [--root R]` | 投递 `inbox/` 导航请求并拉起 `Vedio.app`（或降级打开本机服务 URL）。 |

---

## 8. 标准课程目录包规范（`vedio publish` / `vedio update` 输入）

外部制片工具或 Agent 技能只需交付一个自包含目录（无需在 `vedio` 仓库内维护任何 `remaster/` 脚本）：

```text
<course-bundle>/
├── course.json          # 必填：课程声明清单（schemaVersion: 1）
├── video.mp4            # 必填：主视频（文件名由 course.json.video 指定）
├── guide.md             # 可选：Markdown 讲义（相对链接 video.mp4#t=秒数、screenshots/）
├── zh.srt               # 可选：主/次语言字幕（.srt 或 .vtt）
├── source-map.json      # 可选：源码时间轴 JSON
├── source/              # 可选：源码快照根目录（publish 自动复制引用文件进库内 snapshot/）
├── screenshots/         # 可选：讲义插图目录（限 1000 文件 / 200 MiB / 单文件 16 MiB）
└── experiments/         # 可选：脱敏实验目录（限 1000 文件 / 200 MiB / 单文件 16 MiB）
```

### `course.json` 清单 Schema
```json
{
  "schemaVersion": 1,
  "courseId": "pi-durable-restart-zh",
  "version": 1,
  "title": "Pi Durable 重启恢复与安全重放",
  "video": "video.mp4",
  "sha256": "<可选：64位小写hex，省略时由 publish 自动计算；提供时强制比对>",
  "category": "编程与源码学习",
  "topic": "Pi 与运行时",
  "tags": ["Pi", "Durable"],
  "role": "core",
  "order": 1,
  "projects": ["Pi Durable"],
  "summary": "拆解重启恢复链路中 safe replay 的双重判定与检查点提交边界。",
  "anchors": [
    { "time": 0, "title": "问题场景", "note": "进程在工具执行后崩溃", "concepts": ["故障恢复"] },
    { "time": 67.125, "title": "安全重放判定", "note": "比对 intent 与 tool.replay", "concepts": ["安全重放"] }
  ],
  "concepts": [
    { "name": "安全重放", "time": 73.0 }
  ],
  "guide": "guide.md",
  "subtitles": { "zh": "zh.srt", "en": "en.srt" },
  "sourceMap": "source-map.json",
  "sourceRoot": "source",
  "repository": { "path": "/optional/original/repo", "commit": "a1b2c3d4" },
  "screenshots": "screenshots",
  "experiments": "experiments",
  "qa": { "passed": true }
}
```

- `source-map.json` 可为数组或 `{"sources": [...]}`，每条记录含 `{start, end, file, line, endLine?, symbol?, sha256}`；`file` 为相对 `sourceRoot`（默认 `source/`，省略时为清单目录）的相对路径，禁止 `..` 与软链。
- `vedio publish` 执行时强制校验 `qa.passed === true`、每个源码文件的 SHA-256 与行号区间，并将被引用的每个文件以相对路径结构复制到 `<VEDIO_HOME>/source-maps/<id>/snapshot/<file>`，写入 `metadata/<id>.json` 时令 `sources[].path = "source-maps/<id>/snapshot/<file>"`、`verificationBasis = "snapshot"`；若提供了 `repository.path`，同步记录可选 `externalPath`。
