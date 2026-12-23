from ... import settings


def register(app, console):
    # ------------------------------ 初始化向导
    @app.get("/api/detect-host")
    async def api_detect_host():
        detected = settings.detect_host_path()
        if detected:
            return {"host_path": detected, "detail": f"已找到：{detected}"}
        return {"host_path": "", "detail": "未自动找到，请手动填写 MaaPetit.exe 所在目录"}

    @app.get("/api/setup-state")
    async def api_setup_state():
        k = console.kernel
        cfg = k.store.snapshot()
        return {
            "host_path": cfg.host_path,
            "appid": cfg.qq.appid,
            "secret_mask": settings.mask_secret(cfg.qq.secret),
            "setup_done": cfg.setup_done,
        }

    @app.post("/api/setup")
    async def api_setup(payload: dict):
        k = console.kernel
        payload = payload or {}
        host_path = settings.normalize_host_path(str(payload.get("host_path") or ""))
        checks: list[dict[str, object]] = []
        if host_path:
            ok, detail = settings.validate_host_path(host_path)
            checks.append({"label": "MaaPetit 路径", "ok": ok, "detail": detail})
            if not ok:
                return {"ok": False, "detail": "路径校验失败，请检查后重试", "checks": checks}
        cfg = k.store.snapshot()
        if host_path:
            cfg.host_path = host_path
        appid = str(payload.get("appid") or "").strip()
        secret = str(payload.get("secret") or "").strip()
        token = str(payload.get("token") or "").strip()
        if appid:
            cfg.qq.appid = appid
        if secret:
            cfg.qq.set_secret(secret)
        if token:
            cfg.qq.token = token
        checks.append(
            {
                "label": "QQ 凭据",
                "ok": bool(cfg.qq.appid and cfg.qq.secret),
                "detail": "已加密保存" if cfg.qq.secret else "未填写 AppSecret（机器人将不连接）",
            }
        )
        for entry in payload.get("whitelist") or []:
            cfg.add_whitelist(str(entry))
        cfg.setup_done = True
        k.store.save(cfg)
        result = await k.rebuild()
        health = [h.as_dict() for h in k.hub.health()]
        for item in health:
            checks.append({"label": item["label"], "ok": item["ok"], "detail": item["detail"]})
        return {
            "ok": True,
            "detail": "已保存。若刚填入 QQ 凭据，连接会在宿主运行后生效。",
            "checks": checks,
            "sources": result.get("sources", []),
        }
