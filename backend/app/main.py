from fastapi import FastAPI
from pydantic import BaseModel

from app import __version__
from app.api.routes import orders, quotes
from app.core.errors import install_error_handlers

app = FastAPI(title="Overseas Warehouse Gateway", version=__version__)
install_error_handlers(app)
app.include_router(quotes.router)
app.include_router(orders.router)


class HealthResponse(BaseModel):
    status: str
    version: str


@app.get("/health", response_model=HealthResponse, tags=["health"])
def health() -> HealthResponse:
    return HealthResponse(status="ok", version=__version__)
