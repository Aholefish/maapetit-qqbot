import asyncio

from fastapi.responses import JSONResponse, Response


def register(app, console):
    @app.post('/api/control/start')
    async def api_control_start():
        reply = await console.kernel.engine._remote_start('console', local=True)
        return {'ok': reply.text.startswith('已确认宿主开始任务'), 'detail': reply.text}

    @app.post('/api/control/stop')
    async def api_control_stop():
        engine = console.kernel.engine
        from ...core.router import Route
        reply = await engine._stop('console', Route(intent='stop', confidence=1, raw='/停止'), local=True)
        confirmed = reply.text == '已确认宿主任务已停止。'
        return {'ok': confirmed, 'detail': reply.text}

    # ------------------------------ 截图
    @app.get("/api/shot")
    async def api_shot():
        k = console.kernel
        shot = await k.shots.capture(force=True)
        if shot.ok and shot.jpeg:
            return Response(
                content=shot.jpeg,
                media_type="image/png" if shot.jpeg.startswith(b'\x89PNG') else "image/jpeg",
                headers={"X-Shot-Source": shot.source, "Cache-Control": "no-store"},
            )
        return JSONResponse({"ok": False, "caption": shot.caption or shot.reason})

    # ------------------------------ 测试台
    @app.post("/api/testbench")
    async def api_testbench(payload: dict):
        k = console.kernel
        text = str((payload or {}).get("text") or "")
        return await asyncio.to_thread(k.engine.preview, text)

    @app.get("/api/testbench/recent")
    async def api_testbench_recent():
        k = console.kernel
        return {"routes": [r.as_dict() for r in reversed(k.engine.last_routes[-30:])]}

    @app.post("/api/alerts/test")
    async def api_alert_test():
        k = console.kernel
        ok = await k.alerts.send_test()
        return {"ok": bool(ok), "detail": "QQ 已接受推送" if ok else "未确认送达，请检查白名单、连接和发送日志"}
