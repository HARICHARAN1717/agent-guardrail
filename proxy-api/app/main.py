"""FastAPI application entrypoint for the AI Agent Blockchain Guardrail Proxy."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db.session import init_db
from app.routes.intent import router as intent_router
from app.routes.policies import router as policies_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize database tables on service startup."""
    init_db()
    yield


app = FastAPI(
    title="AI Agent Blockchain Guardrail Proxy",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(policies_router)
app.include_router(intent_router)


@app.get("/health")
def health_check() -> dict[str, str]:
    """Return service health status."""
    return {"status": "ok"}
