"""HF parquet 말뭉치 → corpus_docs (kind=row/comment). 커서 {shard, rg}: 샤드·row group 단위로 이어받는다.

config: repo, files|file_glob, max_shards, text_column, kind, board
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from collect.adapters import hf_common
from collect.base import Candidate, Collector, Doc
from collect.registry import Source


class HFDatasetCollector(Collector):
    def iterate(self) -> Iterator[Doc | Candidate]:
        files = hf_common.resolve_files(self.cfg)
        col = self.cfg["text_column"]
        kind = self.cfg.get("kind", "row")
        board = self.cfg.get("board")
        shard0 = int(self.cursor.get("shard", 0))
        rg0 = int(self.cursor.get("rg", 0))
        self.cursor["n_shards"] = len(files)
        for si in range(shard0, len(files)):
            path = hf_common.download(self.cfg["repo"], files[si])
            start = rg0 if si == shard0 else 0
            for rg, cols in hf_common.iter_row_groups(path, [col], start):
                for text_value in cols[col]:
                    if not text_value:
                        continue
                    yield Doc(text=str(text_value), kind=kind, board=board)
                # row group을 다 내보낸 뒤 커서 전진(다음 flush에 저장). 중간 재시작은 해시 중복 제거로 흡수
                self.cursor.update({"shard": si, "rg": rg + 1})
            self.cursor.update({"shard": si + 1, "rg": 0})
        self.cursor["done"] = True


def make(source: Source, cursor: dict[str, Any]) -> Collector:
    return HFDatasetCollector(source, cursor)
