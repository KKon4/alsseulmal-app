"""{ data, error } 봉투로 에러를 돌려준다. error = { code, message, hint }."""

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def api_error(
    status: int, code: str, message: str, hint: str | None = None, headers: dict[str, str] | None = None
) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, "hint": hint}, headers=headers)


def install(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def _http(_req: Request, exc: HTTPException) -> JSONResponse:
        d: dict[str, Any] = (
            dict(exc.detail) if isinstance(exc.detail, dict) else {"code": "HTTP_ERROR", "message": str(exc.detail)}
        )
        d.setdefault("hint", None)
        return JSONResponse(status_code=exc.status_code, content={"data": None, "error": d}, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_req: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [".".join(str(p) for p in e.get("loc", [])[1:]) for e in exc.errors()]
        msg = exc.errors()[0].get("msg", "잘못된 요청") if exc.errors() else "잘못된 요청"
        return JSONResponse(
            status_code=422,
            content={
                "data": None,
                "error": {"code": "VALIDATION_ERROR", "message": str(msg), "hint": ", ".join(fields)},
            },
        )
