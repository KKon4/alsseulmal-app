"""출처 어댑터. registry.Source.adapter 이름으로 모듈을 찾고 그 안의 `make(source, cursor)`를 부른다."""

from __future__ import annotations

import importlib
from typing import Any

from collect.base import Collector
from collect.registry import Source


def make(source: Source, cursor: dict[str, Any]) -> Collector:
    mod = importlib.import_module(f"collect.adapters.{source.adapter}")
    return mod.make(source, cursor)
