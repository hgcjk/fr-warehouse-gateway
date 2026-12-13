from fastapi import FastAPI
from pydantic import BaseModel

from app import __version__
from app.api.routes import quotes

app = FastAPI(title="Overseas Warehouse Gateway", version=__version__)
app.include_router(quotes.router)


class HealthResponse(BaseModel):
    status: str
    version: str


@app.get("/health", response_model=HealthResponse, tags=["health"])
def health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__)
