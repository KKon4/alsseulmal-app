"""data/collect 스크립트가 apps/api의 app 패키지와 collect 패키지를 import 하기 위한 경로 설정."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
API = ROOT / "apps" / "api"
DATA = ROOT / "data"
RAW = DATA / "raw"
for p in (API, DATA):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
