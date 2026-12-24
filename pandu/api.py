from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .agent import PanduAgent
from .funnel import FunnelTracker
from .models import ChatRequest, ChatResponse, HandoffTicket, HealthResponse, Metrics
from .store import CatalogStore, HandoffStore, SessionStore
from .tools import ToolBox

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(static_dir: Path | str | None = None) -> FastAPI:
    static_path = Path(static_dir) if static_dir is not None else STATIC_DIR
    catalog = CatalogStore.load()
    handoffs = HandoffStore()
    sessions = SessionStore()
    funnel = FunnelTracker()
    tools = ToolBox(catalog, handoffs)
    agent = PanduAgent(tools, sessions, funnel)

    app = FastAPI(
        title="Pandu",
        version="0.1.0",
        description="Grounded product-answer-to-checkout assistant for the fictional Aksen apparel store.",
    )
    app.state.catalog = catalog
    app.state.handoffs = handoffs
    app.state.sessions = sessions
    app.state.funnel = funnel
    app.state.tools = tools
    app.state.agent = agent

    @app.get("/", include_in_schema=False)
    def index() -> Response:
        index_file = static_path / "index.html"
        if index_file.is_file():
            return FileResponse(index_file)
        return JSONResponse(
            {
                "name": "Pandu",
                "message": "API aktif. UI belum tersedia di folder static.",
                "health": "/api/health",
                "chat": "/api/chat",
                "metrics": "/api/metrics",
                "handoffs": "/api/handoffs",
                "docs": "/docs",
            }
        )

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(status="ok", planner="rules", shop_domain=catalog.shop_domain)

    @app.post("/api/chat", response_model=ChatResponse)
    def chat(request: ChatRequest) -> ChatResponse:
        return agent.handle(request.session_id or "", request.message, request.city)

    @app.get("/api/metrics", response_model=Metrics)
    def metrics() -> Metrics:
        return Metrics(**funnel.metrics())

    @app.get("/api/handoffs", response_model=list[HandoffTicket])
    def list_handoffs() -> list[HandoffTicket]:
        return handoffs.list()

    if static_path.is_dir():
        app.mount("/static", StaticFiles(directory=str(static_path), check_dir=False), name="static")
    return app


app = create_app()
