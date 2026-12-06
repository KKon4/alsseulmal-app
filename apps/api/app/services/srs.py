"""간격 반복 SM-2 간소화 (6.4).

정답: interval ← max(1, interval×ease), ease ← min(2.5, ease+0.1) / 오답: interval 1일, lapses+1.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

EASE_MAX = 2.5
KST = ZoneInfo("Asia/Seoul")


@dataclass
class Schedule:
    interval_days: float
    ease: float
    lapses: int
    due_at: datetime


def next_schedule(interval: float, ease: float, lapses: int, correct: bool, now: datetime) -> Schedule:
    if correct:
        interval = max(1.0, interval * ease)
        ease = min(EASE_MAX, ease + 0.1)
    else:
        interval = 1.0
        lapses += 1
    return Schedule(
        interval_days=round(interval, 2), ease=round(ease, 2), lapses=lapses, due_at=now + timedelta(days=interval)
    )


def local_day(ts: datetime) -> date:
    return ts.astimezone(KST).date()


def streak(days: set[date], today: date) -> int:
    """오늘(또는 어제)까지 이어진 연속 학습일."""
    d = today if today in days else today - timedelta(days=1)
    n = 0
    while d in days:
        n += 1
        d -= timedelta(days=1)
    return n
