"""Hugging Face 데이터셋 parquet을 샤드 → row group 단위로 스트리밍 읽기.

330MB 샤드를 통째로 파이썬 객체로 올리지 않는다.
"""

from __future__ import annotations

import fnmatch
import json
import logging
from collections.abc import Iterator
from typing import Any

import pyarrow.parquet as pq

from app.settings import get_settings

log = logging.getLogger("collect.hf")


def resolve_files(cfg: dict[str, Any]) -> list[str]:
    """config.files(명시 목록) 또는 config.file_glob(원격 목록에서 glob) → 정렬된 파일 이름. max_shards로 자른다."""
    if cfg.get("files"):
        files = list(cfg["files"])
    else:
        from huggingface_hub import HfApi

        token = get_settings().HF_TOKEN or None
        names = HfApi(token=token).list_repo_files(cfg["repo"], repo_type="dataset")
        files = sorted(n for n in names if fnmatch.fnmatch(n, cfg["file_glob"]))
    if cfg.get("max_shards"):
        files = files[: int(cfg["max_shards"])]
    return files


def download(repo: str, filename: str) -> str:
    from huggingface_hub import hf_hub_download

    token = get_settings().HF_TOKEN or None
    log.info(json.dumps({"event": "hf_download", "repo": repo, "file": filename}))
    return hf_hub_download(repo, filename, repo_type="dataset", token=token)


def iter_row_groups(path: str, columns: list[str], start_rg: int = 0) -> Iterator[tuple[int, dict[str, list]]]:
    """(row_group 번호, {col: [values]}) 를 차례로. start_rg 이전은 건너뛴다(재시작)."""
    pf = pq.ParquetFile(path)
    for rg in range(start_rg, pf.num_row_groups):
        tbl = pf.read_row_group(rg, columns=columns)
        yield rg, tbl.to_pydict()
