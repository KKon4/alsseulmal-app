"""녹음 파일 전사 (선택, P5-3). STT_PROVIDER=none이면 501 STT_UNSUPPORTED."""

import asyncio
import logging
import os
import tempfile

from app.settings import get_settings

log = logging.getLogger("alss.stt")


class SttUnsupported(Exception):
    pass


_model = None


def _local_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        _model = WhisperModel(get_settings().STT_LOCAL_MODEL, device="cpu", compute_type="int8")
    return _model


STT_LANGS = {"ko", "en", "zh", "vi", "ja"}


async def transcribe(data: bytes, filename: str, lang: str = "ko") -> str:
    lang = lang if lang in STT_LANGS else "ko"
    s = get_settings()
    if s.STT_PROVIDER == "none":
        raise SttUnsupported("STT_PROVIDER=none")
    suffix = os.path.splitext(filename or "")[1] or ".m4a"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as f:
        f.write(data)
        f.flush()
        if s.STT_PROVIDER == "local":

            def run() -> str:
                segs, _info = _local_model().transcribe(f.name, language=lang, vad_filter=True)
                return " ".join(seg.text.strip() for seg in segs).strip()

            text = await asyncio.to_thread(run)
        else:  # openai
            key = s.LLM_API_KEY
            if not key:
                raise SttUnsupported("STT_PROVIDER=openai 인데 API 키 없음")
            from openai import AsyncOpenAI

            client = AsyncOpenAI(base_url=s.LLM_BASE_URL, api_key=key)
            with open(f.name, "rb") as fh:
                r = await client.audio.transcriptions.create(model="whisper-1", file=fh, language=lang)
            text = r.text
    # 음성 파일은 임시 파일로만 쓰고 바로 지운다 (6.3). 전사문은 로그에 남기지 않는다.
    log.info('{"event": "stt", "ok": true}')
    return text
