from fastapi import FastAPI

from app import __version__
from app.api.routes import quotes

app = FastAPI(title="Overseas Warehouse Gateway", version=__version__)
app.include_router(quotes.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}
