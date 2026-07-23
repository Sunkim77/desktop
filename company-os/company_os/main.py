"""FastAPI application entrypoint (the control plane)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .api import router
from .config import get_settings
from .db import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
    init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="A runnable multi-agent business operating system.",
        lifespan=lifespan,
    )
    app.include_router(router)

    @app.get("/health", tags=["meta"])
    def health() -> dict:
        return {
            "status": "ok",
            "app": settings.app_name,
            "env": settings.app_env,
            "mock_llm": settings.mock_llm,
            "model": settings.llm_model,
        }

    @app.get("/", tags=["meta"])
    def root() -> dict:
        return {"name": settings.app_name, "docs": "/docs", "health": "/health"}

    return app


app = create_app()
