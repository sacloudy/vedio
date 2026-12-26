# Mini WAL Storage Engine 核心设计

[从头播放](video.mp4#t=0) · 00:15 · 3 个核心锚点 · 配套真实源码 `engine.py`

> 本示例课用于快速体验 Vedio 的完整源码学习链路：时间轴锚点、字幕与源码行同步、库内自包含 SHA-256 快照核验、统一 FTS5 检索与主题架构图。

## 为什么需要 Write-Ahead Log？

直接修改内存状态（`MemTable`）速度很快，但一旦进程崩溃就会丢失最近写入。如果每次修改都整份重写数据文件，又会面临写入放大与半写损坏。WAL 通过「顺序追加日志 + 定期原子快照 + 重启重放」在性能与崩溃安全之间取得平衡。

## 三个核心锚点

| 时间 | 锚点 | 核心方法 | 要核实的不变量 |
| --- | --- | --- | --- |
| [00:00](video.mp4#t=0) | WAL 先写盘不变量 | `MiniWALEngine._append` | 先 `flush()` + `os.fsync()`，再修改 `self.memtable` |
| [00:05](video.mp4#t=5) | 原子 Checkpoint 与截断 | `MiniWALEngine.checkpoint` | 先写 `snapshot.json.tmp` 并 `os.replace`，最后才清空 `wal.log` |
| [00:10](video.mp4#t=10) | 崩溃恢复与尾帧校验 | `MiniWALEngine.recover` | 跳过 `seq <= snapshot.seq` 的旧帧，遇 CRC32 失配立即 `break` |

### [00:00] 1. WAL 先写盘不变量

在 `_append` 中，每条记录由 8 位十六进制 CRC32 与 JSON 载荷组成。若进程在 `os.fsync` 返回前崩溃，调用方尚未收到成功回执，内存也未对外暴露该写入；若在 `os.fsync` 之后崩溃，重启即可从 `wal.log` 完整恢复。

### [00:05] 2. 原子 Checkpoint 与日志截断

`checkpoint()` 绝不原地覆写 `snapshot.json`：它先将完整快照写入临时文件并 `fsync`，再借助同一文件系统上的 `os.replace` 完成原子切换。即便在截断 `wal.log` 之前断电，重启也会载入新快照并跳过已包含的旧序号。

### [00:10] 3. 崩溃恢复与半写尾帧隔离

`recover()` 先加载快照，再逐行校验 `wal.log`。若崩溃发生在写日志中途导致末尾出现半写（Torn Write），`crc_hex != f"{expected:08x}"` 会立即中止重放，确保已提交的前序数据保持一致。

## 动手验证

你可以在任意目录直接运行标准库 Python 复现一次「写入 → Checkpoint → 注入半写尾帧 → 重启恢复」：

```bash
python3 - <<'PY'
from pathlib import Path
import tempfile, importlib.util

spec = importlib.util.spec_from_file_location("engine", "examples/sample-course/source/engine.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    eng = mod.MiniWALEngine(d)
    eng.put("alpha", "1")
    eng.checkpoint()
    eng.put("beta", "2")
    with (d / "wal.log").open("a", encoding="utf-8") as fh:
        fh.write("deadbeef\t{\"seq\":3,\"op\":\"SET\"")  # 模拟半写尾帧
    reopened = mod.MiniWALEngine(d)
    print("recovered:", reopened.memtable, "seq:", reopened.seq)
PY
```
