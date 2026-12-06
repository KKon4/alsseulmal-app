from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLM, get_llm
from app.auth_deps import current_user
from app.db import get_db
from app.errors import api_error
from app.models import User
from app.schemas import ContextIn2, ContextResult, Envelope
from app.services import context_service, group_service

router = APIRouter(tags=["context"])


@router.post("/context")
async def context(
    req: ContextIn2,
    _user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
    llm: LLM = Depends(get_llm),
) -> Envelope[ContextResult]:
    by_id = {g.id: g.code for g in await group_service.list_groups(db)}
    bad = [i for i in req.src_group_ids + req.tgt_group_ids if i not in by_id]
    if bad:
        raise api_error(400, "VALIDATION_ERROR", f"알 수 없는 집단 id: {bad}", "group_ids")
    try:
        return Envelope(
            data=await context_service.explain(
                db,
                req.text,
                [by_id[i] for i in req.src_group_ids],
                [by_id[i] for i in req.tgt_group_ids],
                relation=req.relation,
                situation=req.situation,
                mood=req.mood,
                llm=llm,
            )
        )
    except ValueError as e:
        raise api_error(400, "VALIDATION_ERROR", str(e)) from e
