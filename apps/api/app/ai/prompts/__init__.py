"""프롬프트 파일 로더. 코드는 {변수}만 채운다 (명세 8장)."""

import re
from functools import cache
from pathlib import Path

_DIR = Path(__file__).parent
_VAR = re.compile(r"\{([a-z_]+)\}")


@cache
def load(name: str) -> str:
    return (_DIR / f"{name}.md").read_text(encoding="utf-8")


def render(name: str, **vars: object) -> str:
    """알려진 {name}만 치환한다. JSON 예시의 중괄호는 그대로 둔다."""
    tpl = load(name)
    return _VAR.sub(lambda m: str(vars[m.group(1)]) if m.group(1) in vars else m.group(0), tpl)
