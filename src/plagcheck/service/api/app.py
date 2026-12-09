"""FastAPI application (ARCHITECTURE.md §3.1, contract docs/api/openapi-v0.json).

Loading the settings here fails fast on a bad configuration, e.g. results inside the corpus
folder (PLAN M4-Q2).
"""

from __future__ import annotations

from fastapi import FastAPI

from plagcheck.config import Settings, get_settings
from plagcheck.engine.pipeline import PIPELINE_VERSION
from plagcheck.service.api.schemas import API_VERSION, Health


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(
        title="Swantech Plagiarism Check Service",
        version=API_VERSION,
        docs_url=None,
        redoc_url=None,
    )
    app.state.settings = settings

    @app.get("/v1/health", tags=["ops"], operation_id="health", response_model_exclude_none=True)
    def health() -> Health:
        """Liveness and versions; DB / queue probes come with PLAN M4 T10."""
        return Health(status="ok", api_version=API_VERSION, pipeline_version=PIPELINE_VERSION)

    return app


app = create_app(get_settings())
