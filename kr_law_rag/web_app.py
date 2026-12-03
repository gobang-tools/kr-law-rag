"""Minimal 1-page FastAPI web server for offline Korean public-law RAG."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from kr_law_rag.engine import LawSearchEngine

STATIC_DIR = Path(__file__).resolve().parent / "static"


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field(min_length=1, max_length=500)
    as_of: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    pack_ids: list[str] | None = Field(default=None, max_length=64)
    top_k: int = Field(default=8, ge=1, le=30)
    follow_up: bool = True


def create_app(engine: LawSearchEngine | None = None) -> FastAPI:
    app = FastAPI(title="kr-law-rag", version="1.0.0")
    app.state.engine = engine or LawSearchEngine()

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        eng: LawSearchEngine = app.state.engine
        return {
            "status": "ok",
            "pack_count": len(eng.packs),
            "semantic_search": eng.embedder.status(),
        }

    @app.get("/api/packs")
    def packs() -> dict[str, Any]:
        eng: LawSearchEngine = app.state.engine
        return {"packs": eng.list_packs()}

    @app.post("/api/search")
    def search(req: SearchRequest) -> dict[str, Any]:
        eng: LawSearchEngine = app.state.engine
        try:
            return eng.search(
                req.q,
                as_of=req.as_of,
                pack_ids=req.pack_ids,
                top_k=req.top_k,
                follow_up=req.follow_up,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return app


app = create_app()
