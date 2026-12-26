# 从旧版 v0.4 片库无损迁移至 v2 指南

Vedio v2 将旧版四层重叠数据模型（`metadata/<id>.json` + `metadata/introductions.json` + `metadata/reading-guides.json` + SQLite `study_edits` / `study_topics` / `study_intro_names`）收敛为清晰的**两层自包含架构**：

- **Layer 1（磁盘事实源）**：`metadata/<id>.json`（`schemaVersion: 2`）+ `metadata/topics.json` + `guides/<id>/guide.md` + `source-maps/<id>/snapshot/`
- **Layer 2（SQLite 个人态与统一索引）**：`videos`、`state`、`versions`、`archives` 与统一 6 类 FTS5 `lookup`

`vedio migrate` 支持两种无损迁移模式：

- **双参数只读镜像模式（推荐）**：`vedio migrate <legacy-root> <target-root>` —— 对旧片库**严格只读**，绝不修改旧目录中的任何文件，将全部内容迁移至全新的 `<target-root>`（macOS APFS 上优先使用 CoW 克隆，几乎不占双倍空间）。
- **单参数自动备份原地升级模式**：`vedio migrate <legacy-root> [--backup-dir <dir>]` —— 先将旧片库完整备份（默认至 `~/Movies/Vedio 迁移备份-<timestamp>/`，亦可用 `--backup-dir` 指定），确认备份完成后再原地升级为 v2 结构（测试场景可附 `--no-backup` 跳过备份）。

---

## 1. 迁移前准备

1. **退出正在运行的旧版桌面应用与本地服务**：
   确保没有任何进程正在写入旧版 `database/library.sqlite3`（WAL 文件应已正常关闭）。
2. **建议先做一次只读预检（`--dry-run`）**：
   先查看将要迁移的视频数、主题数、个人笔记数、版本链数与可内化的源码快照数量，确认无异常后再写入目标目录。

---

## 2. 执行迁移

### 第 1 步：预演迁移（不写入任何文件）

```bash
vedio migrate ~/Movies/视频库 ~/Movies/视频库-v2 --dry-run
```

### 第 2 步：正式迁移（二选一）

**方式 A：双参数只读镜像模式（推荐，原目录完全不动）**

```bash
vedio migrate ~/Movies/视频库 ~/Movies/视频库-v2
```

**方式 B：单参数自动备份原地升级模式**

```bash
# 先自动完整备份至 ~/Movies/Vedio 迁移备份-<timestamp>/，再原地升级为 v2
vedio migrate ~/Movies/视频库
# 如需指定备份目录：
vedio migrate ~/Movies/视频库 --backup-dir ~/Movies/Vedio-backup-v04
```

> 说明：
> - 双参数模式下，源目录（`~/Movies/视频库`）在整个迁移过程中**保持只读**，目标目录必须为空目录或尚未创建；
> - 在 macOS APFS 卷上，视频文件优先通过 CoW 克隆（`cp -c -p`）复制，几乎不额外占用双倍磁盘空间；
> - 若使用方式 B 原地升级，可跳过下方的「第 4 步：切换默认片库目录」，直接校验 `~/Movies/视频库` 即可。

### 第 3 步：完整性核验

```bash
# 快速校验元数据、资源、源码快照与索引一致性
vedio check --quick --root ~/Movies/视频库-v2

# 如需逐片复核视频全量 SHA-256（耗时取决于总片库体积）
vedio check --root ~/Movies/视频库-v2

# 试跑一次搜索确认统一 FTS5 索引就绪
vedio list --root ~/Movies/视频库-v2 | head -n 40
vedio search --root ~/Movies/视频库-v2 "核心概念"
```

### 第 4 步：切换默认片库目录（保留旧库作备份）

确认新片库在桌面端试运行正常（可通过 `VEDIO_HOME=~/Movies/视频库-v2 ./scripts/dev` 先行检验）后，再通过原子改名切换默认目录：

```bash
# 请先退出 Vedio.app
mv ~/Movies/视频库 ~/Movies/视频库-v0.4-backup
mv ~/Movies/视频库-v2 ~/Movies/视频库
```

若迁移后需要回滚，退出应用并将两个目录改回原名即可，所有原始视频、旧数据库与个人记录均完整保留在 `~/Movies/视频库-v0.4-backup` 中。

---

## 3. 数据映射与合并规则

| 旧版 v0.4 来源 | 新版 v2 目标位置 | 合并与优先级规则 |
| --- | --- | --- |
| `metadata/<id>.json` + `study_edits` + `reading-guides.json` + `introductions.json`（单片部分） | `metadata/<id>.json` (`schemaVersion: 2`) | 按「`study_edits` 个人编辑 > `reading-guides.json` > `introductions.json` > 原 `metadata/<id>.json`」合并为单一真相源，消除归属漂移。 |
| `metadata/<id>.json -> chapters` + `reading-guides.json -> segments` | `metadata/<id>.json -> anchors` | 合并为唯一时间轴 `anchors` 数组（保留有效 `time`/`title`/`note`/`concepts`），彻底取消双写。 |
| `introductions.json`（主题级字段）+ `study_topics` + `study_intro_names` | `metadata/topics.json` | 合并主题名称改名映射，生成稳定 `slug`，保留 `stages`、`bridges`、`architecture`、`glossary`、`capstone` 与 `references`。 |
| `guides/<id>/*.md` | `guides/<id>/guide.md` | 统一路径并保留相对插图与时间戳链接，纳入统一 FTS5 `guide` 索引。 |
| `sources[].path`（指向外部本机仓库/制作工程） | `source-maps/<id>/snapshot/...` | 凡迁移时在磁盘上存在且 SHA-256 匹配的外部源码文件，自动复制进库内只读快照并重写相对路径，同时在 `externalPath` 保留原路径；已失效或缺失的文件保留 `snippet` 并标记为未核验，不中断迁移。 |
| SQLite `state`（`progress` / `favorite` / `notes` / `last_played`） | SQLite `state` + FTS5 `lookup(kind='note')` | 原样无损保留，同时自动为所有非空笔记建立全文检索索引。 |
| SQLite `study_versions` + `study_archives` + `courses/*/history/` | SQLite `versions` + `archives` + `courses/*/history/` | 完整保留受管历史成片、版本说明与手动关联撤销快照。 |

---

## 4. 常见问题排查

- **迁移报告部分源码未内化为快照**：说明旧库 `metadata/<id>.json` 中记录的外部源码绝对路径在当前磁盘已移动、删除或内容已变更。迁移器仍会保留原有 `snippet` 与课程视频本身，只是这些条目在新版中标记 `verified: false`（禁用编辑器跳转），不会导致迁移失败。
- **存在已移入废纸篓的历史墓碑记录**：`trashRecord` 字段会被完整保留，不会把已删除影片重新恢复为可用状态。
- **不想立即切换默认目录**：在任何 CLI 命令末尾加 `--root ~/Movies/视频库-v2`，或启动服务时设置 `VEDIO_HOME=~/Movies/视频库-v2` 即可长期隔离验证。
