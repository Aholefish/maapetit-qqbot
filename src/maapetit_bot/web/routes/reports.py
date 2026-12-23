from fastapi.responses import Response

from ...render import cards


def register(app, console):
    # ------------------------------ 报表
    @app.get("/api/report")
    async def api_report(days: int = 1):
        k = console.kernel
        days = 7 if days >= 7 else 1
        report = k.history.report(days)
        return {
            "days": days,
            "text": cards.report_card(report, "周报" if days == 7 else "日报"),
            "computed_at": report["computed_at"].strftime("%H:%M:%S"),
            "totals": report["totals"],
        }

    # ------------------------------ 钓鱼统计
    @app.get("/api/fishing")
    async def api_fishing(mode: str = "daily"):
        k = console.kernel
        if mode == "round":
            stats = k.state.round_stats()
            return {"mode": "round", "text": cards.round_text(stats), "active": stats.active}
        if mode == "total":
            snap = k.state.snapshot()
            return {"mode": "total", "text": cards.stats_card(snap.stats, snap), "active": snap.stats is not None}
        day = k.history.fishing_day()
        prev = k.history.fishing_day(day.day - __import__("datetime").timedelta(days=1))
        text = cards.daily_fishing_text(day, prev if prev.sessions else None)
        return {"mode": "daily", "text": text, "active": bool(day.sessions), "day": day.day.isoformat(),
                "issue": day.issue}

    @app.get("/api/fishing.png")
    async def api_fishing_png(mode: str = "daily"):
        engine = console.kernel.engine
        if mode not in {'round','total','daily','yesterday','last'}:
            return Response(status_code=400)
        handler = {'round':engine._fishing_round, 'total':engine._stats, 'daily':engine._fishing_daily,
                   'last':engine._fishing_last, 'yesterday':engine._fishing_yesterday}[mode]
        reply = handler()
        if not reply.images:
            return Response(status_code=404)
        png = reply.images[0]
        return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})
