"""사람이 승인받아 내려받은 말뭉치 파일 적재: data/raw/<dir>/*.jsonl | *.txt

jsonl: 한 줄 = {"text": ..., "external_id"?, "board"?, "kind"?, "posted_at"?(ISO), "title"?}. txt: 한 줄 = 글 하나.
커서 {files: {파일명: 처리한 줄 수}} — 파일·줄 단위로 이어받는다.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from collect._paths import RAW
from collect.base import Candidate, Collector, Doc, parse_dt
from collect.registry import Source


def parse_jsonl_line(line: str, default_board: str) -> Doc | None:
    try:
        o = json.loads(line)
    except ValueError:
        return None
    if not isinstance(o, dict) or not (o.get("text") or "").strip():
        return None
    at = o.get("posted_at")
    posted: datetime | None = None
    if isinstance(at, str):
        try:
            posted = datetime.fromisoformat(at)
        except ValueError:
            posted = parse_dt(at)
    return Doc(
        text=o["text"],
        kind=str(o.get("kind") or "row")[:8],
        external_id=str(o["external_id"])[:80] if o.get("external_id") else None,
        board=str(o.get("board") or default_board)[:60],
        posted_at=posted,
        title=o.get("title"),
    )


class LocalFilesCollector(Collector):
    def iterate(self) -> Iterator[Doc | Candidate]:
        base = Path(self.cfg.get("root") or RAW) / self.cfg.get("dir", self.source.code)
        done: dict[str, int] = dict(self.cursor.get("files") or {})
        self.cursor["files"] = done
        if not base.exists():
            self.cursor["note"] = f"{base} 없음"
            return
        for path in sorted(p for p in base.iterdir() if p.suffix in (".jsonl", ".txt")):
            skip = int(done.get(path.name, 0))
            n = 0
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    n += 1
                    if n <= skip:
                        continue
                    line = line.strip()
                    if not line:
                        done[path.name] = n
                        continue
                    if path.suffix == ".jsonl":
                        d = parse_jsonl_line(line, path.stem)
                        if d is None:
                            done[path.name] = n
                            continue
                    else:
                        d = Doc(text=line, kind="row", board=path.stem[:60])
                    yield d
                    done[path.name] = n
        self.cursor["done"] = True


def make(source: Source, cursor: dict[str, Any]) -> Collector:
    return LocalFilesCollector(source, cursor)
