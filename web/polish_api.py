"""POST /api/polish {"question", "text", "company", "title"}: a polished version of the user's own short
answer (D74). Only returns text; nothing is saved here (the page replaces the user's text only when
they click "use this", and they save as usual)."""
from __future__ import annotations

import logging
from typing import Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from agent.config import AppConfig
from apply.polish import PolishError, polish
from llm.client import LLMError

log = logging.getLogger(__name__)


class PolishIn(BaseModel):
    question: str = ""
    text: str
    company: str | None = None
    title: str | None = None


def make_router(cfg: AppConfig, llm_factory: Callable[[], object] | None = None) -> APIRouter:
    r = APIRouter()

    def _llm():
        if llm_factory is not None:
            return llm_factory()
        from llm.client import from_env
        return from_env(cfg.models)

    @r.post("/api/polish")
    def polish_answer(body: PolishIn):
        try:
            return polish(_llm(), body.question, body.text, body.company, body.title)
        except PolishError as e:
            raise HTTPException(422, f"AI 的润色没通过检查（{e}），你写的没变")
        except LLMError as e:
            log.warning("polish failed: %s", e)
            raise HTTPException(502, "AI 暂时连不上，你写的没变")
        except ValueError as e:
            raise HTTPException(400, str(e))

    return r
