"""Mini Write-Ahead Log (WAL) key-value storage engine for Vedio sample course."""
from __future__ import annotations

import json
import os
from pathlib import Path
import zlib


class MiniWALEngine:
    """A minimal crash-safe KV engine: WAL append -> MemTable -> Checkpoint -> Recover."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.wal_path = self.data_dir / "wal.log"
        self.snapshot_path = self.data_dir / "snapshot.json"
        self.memtable: dict[str, str] = {}
        self.seq: int = 0
        self.recover()

    def put(self, key: str, value: str) -> int:
        """Persist a SET record to WAL before updating in-memory state."""
        return self._append("SET", key, value)

    def delete(self, key: str) -> int:
        """Persist a DEL tombstone to WAL before removing from MemTable."""
        return self._append("DEL", key, None)

    def get(self, key: str) -> str | None:
        return self.memtable.get(key)

    def _append(self, op: str, key: str, value: str | None) -> int:
        next_seq = self.seq + 1
        payload = json.dumps(
            {"seq": next_seq, "op": op, "key": key, "value": value},
            separators=(",", ":"),
            ensure_ascii=False,
        )
        crc = zlib.crc32(payload.encode("utf-8")) & 0xFFFFFFFF
        frame = f"{crc:08x}\t{payload}\n"

        # Write-ahead invariant: flush and fsync WAL before mutating MemTable.
        with self.wal_path.open("a", encoding="utf-8") as fh:
            fh.write(frame)
            fh.flush()
            os.fsync(fh.fileno())

        self.seq = next_seq
        if op == "SET" and value is not None:
            self.memtable[key] = value
        elif op == "DEL":
            self.memtable.pop(key, None)
        return next_seq

    def checkpoint(self) -> int:
        """Atomically persist MemTable snapshot, then safely truncate WAL."""
        tmp = self.data_dir / "snapshot.json.tmp"
        body = json.dumps(
            {"seq": self.seq, "data": self.memtable},
            ensure_ascii=False,
            indent=2,
        )
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.snapshot_path)

        # Snapshot is now durable; truncate old WAL frames.
        with self.wal_path.open("w", encoding="utf-8") as fh:
            fh.flush()
            os.fsync(fh.fileno())
        return self.seq

    def recover(self) -> int:
        """Rebuild MemTable from snapshot plus valid WAL frames; ignore torn tail."""
        self.memtable.clear()
        self.seq = 0
        if self.snapshot_path.is_file():
            snap = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
            self.seq = int(snap.get("seq", 0))
            self.memtable = dict(snap.get("data", {}))

        if not self.wal_path.is_file():
            return 0

        replayed = 0
        for raw_line in self.wal_path.read_text(encoding="utf-8").splitlines():
            if "\t" not in raw_line:
                break  # Stop on torn tail frame after a crash.
            crc_hex, payload = raw_line.split("\t", 1)
            expected = zlib.crc32(payload.encode("utf-8")) & 0xFFFFFFFF
            if crc_hex != f"{expected:08x}":
                break  # Checksum mismatch indicates incomplete tail write.
            record = json.loads(payload)
            if record["seq"] <= self.seq:
                continue
            self.seq = record["seq"]
            if record["op"] == "SET":
                self.memtable[record["key"]] = record["value"]
            elif record["op"] == "DEL":
                self.memtable.pop(record["key"], None)
            replayed += 1
        return replayed
