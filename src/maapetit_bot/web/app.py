"""本机 Web 控制台（FastAPI + 原生 HTML/JS）。

仅绑定 127.0.0.1，随机高位端口写入 ``port.txt``；所有页面与 API 使用本地会话 Cookie。
"""

from __future__ import annotations

import asyncio
import logging
import secrets

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from .. import __version__
from . import templates
from .routes import control, logs, preferences, reports, setup, status, updates

COOKIE_NAME = "mpq_session"


class WebConsole:
    def __init__(self, kernel) -> None:
        self.kernel = kernel
        self.token = ""
        self._server: uvicorn.Server | None = None
        self._server_task: asyncio.Task | None = None
        self.app = self._build()

    # ---------------------------------------------------------- 启动
    def prepare(self) -> None:
        cfg = self.kernel.store.config
        if not cfg.session_token:
            cfg.session_token = secrets.token_urlsafe(24)
            self.kernel.store.save(cfg)
        self.token = cfg.session_token

    async def serve(self) -> uvicorn.Server:
        """启动本机控制台；端口被占用时自动换端口重试，并保留 task 引用防止被回收。"""
        for attempt in range(3):
            if attempt:
                self.kernel._pick_port()
            config = uvicorn.Config(
                self.app,
                host="127.0.0.1",
                port=self.kernel.port,
                log_level="warning",
                access_log=False,
                loop="asyncio",
            )
            server = uvicorn.Server(config)
            self._server = server
            self._server_task = asyncio.create_task(server.serve(), name="web-console")
            for _ in range(60):
                if server.started:
                    return server
                if self._server_task.done():
                    break
                await asyncio.sleep(0.1)
            server.should_exit = True
            try:
                await self._server_task
            except Exception:
                pass
            logging.getLogger("bot").warning("控制台端口 %s 启动失败，换端口重试", self.kernel.port)
        return self._server

    # ---------------------------------------------------------- 路由
    def _build(self) -> FastAPI:
        app = FastAPI(title="MaaPetit QQ Bot Console", docs_url=None, redoc_url=None)
        console = self

        @app.middleware("http")
        async def auth(request: Request, call_next):
            path = request.url.path
            if path == "/healthz":
                return await call_next(request)
            cookie = request.cookies.get(COOKIE_NAME)
            if path.startswith("/api"):
                if cookie != console.token:
                    return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
                return await call_next(request)
            response = await call_next(request)
            if cookie != console.token:
                response.set_cookie(COOKIE_NAME, console.token, httponly=True, samesite="lax")
            return response

        @app.get("/healthz")
        async def healthz():
            return {"ok": True, "version": __version__}

        @app.get('/avatar.png')
        async def avatar():
            from pathlib import Path
            data = (Path(__file__).resolve().parents[1] / 'assets/avatar.png').read_bytes()
            return Response(content=data, media_type='image/png')

        @app.get("/", response_class=HTMLResponse)
        async def index():
            return templates.CONSOLE_HTML.replace("__CSS__", templates.BASE_CSS).replace(
                "__VERSION__", __version__
            )

        @app.get("/wizard", response_class=HTMLResponse)
        async def wizard():
            return templates.WIZARD_HTML.replace("__CSS__", templates.BASE_CSS).replace(
                "__VERSION__", __version__
            )

        control.register(app, console)
        updates.register(app, console)
        status.register(app, console)
        logs.register(app, console)
        reports.register(app, console)
        preferences.register(app, console)
        setup.register(app, console)
        return app
