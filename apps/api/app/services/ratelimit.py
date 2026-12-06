"""요청 한도 (5장): 번역 30회/분/사용자, 질문 10회/일. 초과 시 429 + Retry-After.

단일 프로세스 메모리 슬라이딩 윈도. 서버를 여러 대로 늘리면(ER-6) Redis로 바꾼다.
"""

import time
from collections import defaultdict, deque

_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)


class RateLimited(Exception):
    def __init__(self, retry_after: int):
        super().__init__("요청이 너무 많아요")
        self.retry_after = retry_after


def check(bucket: str, key: str, limit: int, window_s: int) -> None:
    now = time.monotonic()
    q = _hits[(bucket, key)]
    while q and now - q[0] >= window_s:
        q.popleft()
    if len(q) >= limit:
        raise RateLimited(max(1, int(window_s - (now - q[0])) + 1))
    q.append(now)


def reset() -> None:
    _hits.clear()
