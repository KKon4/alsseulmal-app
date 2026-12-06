"""스트리밍 JSON에서 "phrase" 값만 글자 단위로 꺼낸다 (ADR-005). JSON 이스케이프(\\" \\\\ \\n \\uXXXX)를 푼다."""

import re

_KEY = re.compile(r'"phrase"\s*:\s*"')
_ESC = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}


class PhraseExtractor:
    def __init__(self) -> None:
        self.buf = ""
        self.pos = -1  # phrase 값 시작 위치 (아직 못 찾았으면 -1)
        self.done = False
        self.out: list[str] = []

    def feed(self, chunk: str) -> str:
        """조각을 넣고 새로 확정된 phrase 글자들을 돌려준다."""
        self.buf += chunk
        if self.done:
            return ""
        if self.pos < 0:
            m = _KEY.search(self.buf)
            if not m:
                return ""
            self.pos = m.end()
        new: list[str] = []
        i = self.pos
        b = self.buf
        while i < len(b):
            c = b[i]
            if c == '"':
                self.done = True
                i += 1
                break
            if c == "\\":
                if i + 1 >= len(b):
                    break  # 다음 조각을 기다림
                e = b[i + 1]
                if e == "u":
                    if i + 6 > len(b):
                        break
                    hexs = b[i + 2 : i + 6]
                    try:
                        cp = int(hexs, 16)
                    except ValueError:
                        cp = 0xFFFD
                    # 서로게이트 쌍
                    if 0xD800 <= cp <= 0xDBFF:
                        if i + 12 > len(b):
                            break
                        if b[i + 6 : i + 8] == "\\u":
                            lo = int(b[i + 8 : i + 12], 16)
                            new.append(chr(0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00)))
                            i += 12
                            continue
                    new.append(chr(cp))
                    i += 6
                    continue
                new.append(_ESC.get(e, e))
                i += 2
                continue
            new.append(c)
            i += 1
        self.pos = i
        s = "".join(new)
        self.out.append(s)
        return s

    @property
    def phrase(self) -> str:
        return "".join(self.out)
