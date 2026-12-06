"""글자 인식(OCR) 어댑터 — 서류 사진·스캔 PDF에서 글자를 꺼낸다 (R1 서류 촬영 입력, ADR-015).

OCR_PROVIDER
  tesseract : 컨테이너에 설치된 tesseract(kor+eng) + poppler(pdftotext·pdftoppm) + ffmpeg(전처리).
              실행 파일이 없으면 미지원
  none      : 항상 미지원 → 라우터가 501 OCR_UNSUPPORTED ('붙여넣기로 입력해 주세요')
  fake      : 테스트 전용 — 파일 바이트를 그대로 글자로 돌려준다

LLM 브리지는 이미지를 받지 못하므로(도구·비전 없음) 글자 인식은 여기서만 한다.
올린 파일은 임시 폴더에만 쓰고 끝나면 지운다. 인식한 글자는 로그에 남기지 않는다.
"""

import asyncio
import json
import logging
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from app.settings import get_settings

log = logging.getLogger("alss.ocr")


class OcrUnsupported(Exception):
    """이 서버는 글자 인식을 할 수 없다 (도구 없음·설정 꺼짐)."""


class OcrError(Exception):
    """파일을 읽을 수 없다 (형식·크기·손상). 메시지는 사용자에게 그대로 보여 준다."""


@dataclass
class OcrResult:
    text: str
    pages: int
    method: Literal["pdf_text", "ocr", "fake"]  # 글자가 든 PDF | 사진·스캔 | 테스트
    confidence: float  # 0~1 (pdf_text 는 0.99)
    warnings: list[str] = field(default_factory=list)


_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF8", "gif"),
    (b"BM", "bmp"),
    (b"II*\x00", "tif"),
    (b"MM\x00*", "tif"),
)


def sniff(data: bytes) -> str | None:
    """앞머리 바이트로 형식을 본다 (파일 이름·Content-Type 은 믿지 않는다)."""
    for magic, kind in _MAGIC:
        if data.startswith(magic):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"heif"):
        return "heic"
    return None


def available() -> bool:
    s = get_settings()
    if s.OCR_PROVIDER == "fake":
        return True
    return s.OCR_PROVIDER == "tesseract" and shutil.which("tesseract") is not None


async def _run(argv: list[str], timeout: float, stdin: bytes | None = None) -> tuple[int, bytes]:
    """셸을 거치지 않고 실행한다(인자 배열). 시간이 넘으면 죽인다."""
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except TimeoutError as e:
        proc.kill()
        await proc.wait()
        raise OcrError("글자 인식이 너무 오래 걸려요. 더 선명하게 찍거나 필요한 쪽만 넣어 주세요") from e
    return proc.returncode or 0, out


async def _image_size(path: Path, timeout: float) -> tuple[int, int] | None:
    if not shutil.which("ffprobe"):
        return None
    code, out = await _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "json",
            str(path),
        ],
        timeout,
    )
    try:
        st = json.loads(out)["streams"][0]
        return int(st["width"]), int(st["height"])
    except (ValueError, KeyError, IndexError):
        return None


async def _prepare(src: Path, dst: Path, timeout: float) -> Path:
    """회색조 + (작으면) 2배 확대한 PNG. ffmpeg 가 없거나 실패하면 원본 그대로."""
    s = get_settings()
    size = await _image_size(src, timeout)
    if size and size[0] * size[1] > s.OCR_MAX_PIXELS:
        raise OcrError("사진이 너무 커요. 해상도를 낮춰 다시 찍어 주세요")
    if not shutil.which("ffmpeg"):
        return src
    scale = "scale=iw*2:ih*2:flags=lanczos," if size and max(size) < 1600 else ""
    code, _ = await _run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-frames:v", "1", "-vf", f"{scale}format=gray", str(dst)],
        timeout,
    )
    return dst if code == 0 and dst.exists() and dst.stat().st_size > 0 else src


def _tsv_confidence(tsv: str) -> float:
    """tesseract TSV 의 낱말 신뢰도 평균(0~1).

    글 자체는 txt 출력에서 읽는다 — TSV 의 낱말을 이어 붙이면 한글 사이가 벌어진다."""
    confs: list[float] = []
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
            continue
        try:
            c = float(cols[10])
        except ValueError:
            continue
        if c >= 0:
            confs.append(c)
    return sum(confs) / len(confs) / 100 if confs else 0.0


async def _tesseract(image: Path, timeout: float) -> tuple[str, float]:
    s = get_settings()
    base = image.with_name(image.stem + "-out")
    code, _ = await _run(["tesseract", str(image), str(base), "-l", s.OCR_LANGS, "--psm", "4", "txt", "tsv"], timeout)
    txt, tsv = base.with_suffix(".txt"), base.with_suffix(".tsv")
    if code != 0 or not txt.exists():
        raise OcrError("사진에서 글자를 읽지 못했어요. 다시 찍거나 붙여넣기로 입력해 주세요")
    text = txt.read_text(encoding="utf-8", errors="replace").replace("\x0c", "").strip()
    conf = _tsv_confidence(tsv.read_text(encoding="utf-8", errors="replace")) if tsv.exists() else 0.0
    return text, conf


def _hangulish(text: str) -> int:
    return sum(1 for ch in text if ch.isalnum())


def _unmapped(text: str) -> int:
    """PDF 도구가 무슨 글자인지 알아내지 못한 자리의 수 (U+0000 · U+FFFD · 사용자 정의 영역)."""
    return sum(1 for ch in text if ch in "\x00\ufffd" or "\ue000" <= ch <= "\uf8ff")


async def _pdf_pages(src: Path, timeout: float) -> int:
    """PDF 의 쪽수 (pdfinfo). 알 수 없으면 0."""
    if not shutil.which("pdfinfo"):
        return 0
    code, out = await _run(["pdfinfo", str(src)], timeout)
    if code != 0:
        return 0
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("Pages:"):
            try:
                return int(line.split(":", 1)[1])
            except ValueError:
                return 0
    return 0


async def extract(data: bytes, filename: str = "") -> OcrResult:
    """이미지·PDF 바이트 → 글자. 미지원이면 OcrUnsupported, 파일 문제면 OcrError."""
    s = get_settings()
    if not data:
        raise OcrError("빈 파일이에요")
    if len(data) > s.OCR_MAX_BYTES:
        raise OcrError(f"파일이 너무 커요 ({s.OCR_MAX_BYTES // (1024 * 1024)}MB 이하)")
    if s.OCR_PROVIDER == "fake":
        return OcrResult(data.decode("utf-8", "replace"), 1, "fake", 0.9)
    kind = sniff(data)
    if kind is None:
        raise OcrError("사진(JPG·PNG·WEBP)이나 PDF 파일만 넣을 수 있어요")
    if not available():
        raise OcrUnsupported(f"OCR_PROVIDER={s.OCR_PROVIDER}")
    timeout = s.OCR_TIMEOUT_S
    warnings: list[str] = []
    with tempfile.TemporaryDirectory(prefix="alss-ocr-") as tmp:
        d = Path(tmp)
        src = d / f"in.{kind}"
        src.write_bytes(data)
        if kind == "pdf":
            if not shutil.which("pdftotext") or not shutil.which("pdftoppm"):
                raise OcrUnsupported("poppler 없음")
            total = await _pdf_pages(src, timeout)
            code, out = await _run(
                ["pdftotext", "-enc", "UTF-8", "-nopgbrk", "-l", str(s.OCR_TEXT_MAX_PAGES), str(src), "-"], timeout
            )
            text = out.decode("utf-8", "replace").strip() if code == 0 else ""
            lost = _unmapped(text)
            broken = lost > max(3, len(text) * 0.02)  # 글자층이 깨졌다 — 믿지 않고 글자 인식으로 읽는다
            if _hangulish(text) >= 60 and not broken:
                read = min(total, s.OCR_TEXT_MAX_PAGES) if total else 0
                if total > s.OCR_TEXT_MAX_PAGES:
                    warnings.append(f"앞에서부터 {s.OCR_TEXT_MAX_PAGES}쪽까지만 읽었어요 (전체 {total}쪽).")
                if lost:
                    warnings.append(f"읽지 못한 글자가 {lost}곳 있어요. 그 자리를 원본과 맞춰 보세요.")
                log.info(json.dumps({"event": "ocr", "method": "pdf_text", "pages": read, "chars": len(text)}))
                return OcrResult(text, read, "pdf_text", 0.99, warnings)
            if broken:
                warnings.append("이 PDF는 글자 정보가 온전하지 않아 글자 인식으로 읽었어요.")
            code, _ = await _run(
                ["pdftoppm", "-r", "200", "-png", "-l", str(s.OCR_MAX_PAGES), str(src), str(d / "page")], timeout
            )
            pages = sorted(d.glob("page*.png"))
            if code != 0 or not pages:
                raise OcrError("PDF를 열 수 없어요. 암호가 걸려 있지 않은지 확인해 주세요")
            if (total or len(pages)) > s.OCR_MAX_PAGES or (not total and len(pages) >= s.OCR_MAX_PAGES):
                warnings.append(f"앞에서부터 {s.OCR_MAX_PAGES}쪽까지만 읽었어요.")
        else:
            pages = [await _prepare(src, d / "prep.png", timeout)]
        texts, confs = [], []
        for p in pages:
            t, c = await _tesseract(p, timeout)
            if t:
                texts.append(t)
                confs.append(c)
    text = "\n\n".join(texts).strip()
    conf = round(sum(confs) / len(confs), 2) if confs else 0.0
    if _hangulish(text) < 10:
        raise OcrError("글자를 거의 읽지 못했어요. 밝은 곳에서 서류가 화면에 가득 차게 다시 찍어 주세요")
    if conf < 0.7:
        warnings.append("글자가 흐리게 읽혔어요. 날짜·금액이 원본과 같은지 꼭 확인해 주세요.")
    log.info(json.dumps({"event": "ocr", "method": "ocr", "pages": len(pages), "chars": len(text), "conf": conf}))
    return OcrResult(text, len(pages), "ocr", conf, warnings)
