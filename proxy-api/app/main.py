"""Minimal FastAPI application entrypoint for Phase 0."""

from fastapi import FastAPI

app = FastAPI(title="AI Agent Blockchain Guardrail Proxy", version="0.1.0")


@app.get("/health")
def health_check() -> dict[str, str]:
    """Return service health status."""
    return {"status": "ok"}
