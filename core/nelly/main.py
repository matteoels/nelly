"""Point d'entrée : `python -m nelly.main` ou `uvicorn nelly.main:create_app --factory`."""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from .api import admin, internal, public
from .app import App
from .config import Config, load_config

WEB = Path(__file__).parent / "web"


def create_app(config: Config | None = None) -> FastAPI:
    config = config or load_config()
    logging.basicConfig(
        level=getattr(logging, config.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    nelly = App(config)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await nelly.start()
        admin.write_updater_settings(nelly)
        yield
        await nelly.stop()

    app = FastAPI(title="Nelly", version=config.version, lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
    app.state.nelly = nelly
    app.include_router(public.router)
    app.include_router(admin.router)
    app.include_router(internal.router)

    version = config.version

    def page(folder: str) -> HTMLResponse:
        # La version est injectée dans la page : le hub sait ainsi quand le serveur a changé.
        html = (WEB / folder / "index.html").read_text(encoding="utf-8").replace("__NELLY_VERSION__", version)
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    @app.get("/hub", include_in_schema=False)
    @app.get("/hub/", include_in_schema=False)
    async def hub_page():
        return page("hub")

    @app.get("/admin/", include_in_schema=False)
    @app.get("/admin", include_in_schema=False)
    async def admin_page():
        return page("admin")

    @app.get("/hub/manifest.webmanifest", include_in_schema=False)
    async def hub_manifest():
        return FileResponse(WEB / "hub" / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/hub/sw.js", include_in_schema=False)
    async def hub_sw():
        return FileResponse(WEB / "hub" / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-store"})

    app.mount("/hub/static", StaticFiles(directory=WEB / "hub"), name="hub-static")
    app.mount("/admin/static", StaticFiles(directory=WEB / "admin"), name="admin-static")
    return app


def main() -> None:
    import uvicorn

    uvicorn.run(
        "nelly.main:create_app",
        factory=True,
        host=os.environ.get("NELLY_BIND", "0.0.0.0"),
        port=int(os.environ.get("NELLY_PORT", "8000")),
        proxy_headers=True,
        forwarded_allow_ips="*",
        ws_max_size=4 * 1024 * 1024,
    )


if __name__ == "__main__":
    main()
