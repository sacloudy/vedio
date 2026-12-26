# 固定视觉规范与 `lesson.json` Schema

## 1. 固定画布与色彩规范

| 项 | 规范值 | 说明 |
| --- | --- | --- |
| 分辨率 / 帧率 | `1920 × 1080` / `30 fps` | 整数帧对齐（`locked_layout`），消除音画/字幕/锚点漂移 |
| 封装与编码 | H.264 `yuv420p` (`crf=20`) + AAC `160k` `48kHz` stereo | 内嵌 FFMETADATA 章节 + `+faststart` |
| 画布底色 / 面板底色 | `#0c0c0f` / `#15191f` | 固定深色编辑风格，低反差护眼 |
| 正文 / 次文字 / 细线 | `#ece9e3` / `#b4b8c2` / `#41444c` | 高可读暖白与中性灰 |
| **焦金色（唯一当前焦点）** | `#e6c978` | 仅高亮当前 beat 正在讲解的卡片/代码行，切换即取消，禁止历史累积 |
| 语义辅助色 | 青 `#65beb5` / 蓝 `#70c7e2` / 淡紫 `#b39bdc` / 玫红 `#d88fae` | 青/蓝用于主线与真实源码路径，淡紫用于 `[示意代码]` 徽章 |
| 字体回退链（跨机） | CJK：`Hiragino Sans GB` → `PingFang` → `NotoSansCJK`<br>等宽：`Menlo` → `Monaco` → `DejaVuSansMono` | 可通过 `VEDIO_FONT_CJK` / `VEDIO_FONT_CJK_BOLD` / `VEDIO_FONT_MONO` 覆盖 |

## 2. 屏幕四区布局

- **顶部标题栏（`y: 0–255`）**：左侧品牌三柱标 + 系列名；右侧版本与短提交号；下方 `01 / 章节名` 与 48px 场景标题。
- **主舞台（`y: 274–790`）**：
  - 图示模式：`flow`（2–3 张圆角卡片 + 动态箭头 + 金色小包流动）、`loop`（末步叠加顶部回环箭头）、`compare`/`state`（2–3 行无箭头对照条 + 矢量图标）。
  - 代码模式：左侧竖向步骤轴（当前步金点点亮），右侧 `1196×516` 代码面板（自动缩字号与不断词换行，当前 `focus` 行金边暖琥珀高亮）。
  - 自测模式（`quiz`）：上方 `Q` 问题 + 停顿三点 + 下方 `A` 参考答案揭晓。
- **结论条（`y: 823–858`）**：左侧主题色竖条 + 一句可独立复述的核心结论（建议 `<= 32` 汉字）。
- **字幕与接力导航栏（`y: 899–1080`）**：900–1012 为居中双行字幕区；1012–1080 为底部接力式章节进度条（每章按实际时长占宽，逐格填满推进）。

## 3. `lesson.json` 完整 Schema 示例

```json
{
  "courseId": "mini-wal-storage-zh",
  "version": 1,
  "title": "Mini WAL Storage Engine 核心设计",
  "category": "编程与源码学习",
  "topic": "存储引擎与持久化",
  "series": "Mini WAL Engine",
  "versionLabel": "v1.0",
  "goal": "用真实源码与示意伪码讲清 WAL 写盘不变量、原子检查点与崩溃恢复。",
  "tags": ["WAL", "Storage", "Python"],
  "role": "core",
  "order": 1,
  "projects": ["Mini WAL Engine"],
  "repo": "source",
  "commit": "",
  "voice": "zh-CN-YunxiNeural",
  "rate": "+6%",
  "fps": 30,
  "pron": {
    "WAL": "W A L",
    "fsync": "F sync"
  },
  "chapters": [
    {
      "name": "章节介绍",
      "nav": "导览",
      "summary": "明确 WAL 解决崩溃丢数问题的三步路径：先写日志、再改内存、定期压缩快照。",
      "concepts": ["预写日志"],
      "question": "为什么不能先更新内存再异步写日志？",
      "answer": "若内存先对外可见而日志未落盘即崩溃，重启后会丢失已经确认成功的写入。",
      "scenes": [
        {
          "title": "一条写入如何安全落盘",
          "kind": "flow",
          "takeaway": "顺序追加日志并 fsync 后，才更新内存状态。",
          "visual": ["追加日志", "刷新落盘", "更新内存"],
          "beats": [
            ["客户端调用 put 写入键值对，引擎先给载荷计算 CRC32 并编码日志帧。", "编码日志帧", "组装 seq、op、key 与校验和"],
            ["接着把帧顺序追加到 wal.log，并强制调用 os.fsync 刷入磁盘。", "强制落盘", "确保崩溃后日志记录不丢失"],
            ["确认写盘成功后，才把新值写入 MemTable 并返回递增序号。", "更新 MemTable", "内存状态与持久化日志一致"]
          ]
        },
        {
          "title": "真实源码：_append 写盘边界",
          "kind": "code",
          "takeaway": "os.fsync 在 MemTable 修改之前，保证写入不变量。",
          "beats": [
            ["看 engine.py 第 40 到 47 行，先算 CRC32 再写文件并调用 fsync。", "落盘校验", "先完成 flush 与 os.fsync"],
            ["第 49 到 53 行才递增序号并更新或删除 MemTable 键。", "更新内存", "写盘成功后再变更内存状态"]
          ],
          "code": {
            "mode": "real",
            "path": "engine.py",
            "symbol": "MiniWALEngine._append",
            "ranges": [[40, 53]],
            "focus": [[44, 45, 46, 47], [49, 50, 51]]
          }
        },
        {
          "title": "示意伪码：崩溃恢复主循环",
          "kind": "code",
          "takeaway": "遇到半写尾帧校验失败时立即中止，保护已提交状态。",
          "beats": [
            ["重启时先加载最新快照，确定基准序号与初始键值表。", "载入快照", "恢复最近一次完整状态"],
            ["再逐行校验 WAL 的 CRC32；遇到损坏尾帧立即 break，其余按序重放。", "校验并重放", "安全隔离半写损坏帧"]
          ],
          "code": {
            "mode": "illustrative",
            "badge": "示意伪码",
            "title": "崩溃恢复核心流程（伪码）",
            "language": "python",
            "lines": [
              "state, seq = load_snapshot()",
              "for frame in read_wal():",
              "    if crc32(frame.body) != frame.crc:",
              "        break  # 忽略崩溃产生的半写尾帧",
              "    if frame.seq > seq:",
              "        apply(state, frame)"
            ],
            "focus": [[1], [2, 3, 4, 5, 6]]
          }
        }
      ]
    }
  ]
}
```

## 4. 编排质量检查清单

- **首章先给全局**：第一章建议命名为 `章节介绍`，先交代具体操作/问题与核心角色，再展开机制。
- **每场 2–3 个 Beat**：操作名建议 `<= 10` 汉字、状态说明 `<= 22` 汉字、旁白每句约 `20–55` 汉字。
- **代码可读性**：单场代码展示建议 `6–14` 行，去掉公共缩进后尽量每行不超过 68 字符；`focus` 数组长度必须与 `beats` 严格相等。
- **真实源码 vs 示意代码**：凡展示真实项目行为必须优先 `mode: "real"`；无对应源码仓库或仅讲抽象原理时使用 `mode: "illustrative"`，并在 `badge` 注明 `示意代码` 或 `伪码`。
