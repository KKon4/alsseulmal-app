"""Urban Dictionary (HF parquet: word, definition, example) → 영어 후보. 라이선스 불명 → 레지스트리 기본 꺼짐."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from collect.adapters import hf_common
from collect.base import Candidate, Collector, Doc
from collect.registry import Source


def to_candidate(word: str, definition: str, example: str | None) -> Candidate | None:
    word = " ".join((word or "").split())
    definition = " ".join((definition or "").split())
    if not word or len(word) > 40 or len(definition) < 10:
        return None
    gloss = definition if not example else f"{definition} (e.g. {' '.join(example.split())})"
    return Candidate(
        surface=word,
        gloss=gloss[:600],
        source="urban_dictionary",
        title=word,
        url=f"https://www.urbandictionary.com/define.php?term={word.replace(' ', '+')}",
        lang="en",
    )


class UrbanCollector(Collector):
    def iterate(self) -> Iterator[Doc | Candidate]:
        files = hf_common.resolve_files(self.cfg)
        shard0, rg0 = int(self.cursor.get("shard", 0)), int(self.cursor.get("rg", 0))
        for si in range(shard0, len(files)):
            path = hf_common.download(self.cfg["repo"], files[si])
            for rg, data in hf_common.iter_row_groups(
                path, ["word", "definition", "example"], rg0 if si == shard0 else 0
            ):
                for w, d, e in zip(data["word"], data["definition"], data["example"], strict=True):
                    c = to_candidate(w, d, e)
                    if c:
                        yield c
                self.cursor.update({"shard": si, "rg": rg + 1})
            self.cursor.update({"shard": si + 1, "rg": 0})
        self.cursor["done"] = True


def make(source: Source, cursor: dict[str, Any]) -> Collector:
    return UrbanCollector(source, cursor)
