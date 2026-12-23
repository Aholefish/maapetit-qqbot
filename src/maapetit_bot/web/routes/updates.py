from fastapi.responses import JSONResponse

from ... import __version__


def register(app, console):
    from ...core.updates import UpdateChecker, history as release_history, RELEASES
    update_checker = UpdateChecker()

    def channel():
        from ...core.updates import version_key
        selected = console.kernel.store.snapshot().ui.update_channel
        if selected in ('stable', 'beta'):
            return selected
        return 'beta' if version_key(__version__)[3] < 3 else 'stable'

    @app.get('/api/updates')
    async def updates():
        return {'current': __version__, 'history': release_history(), 'url': RELEASES, 'channel': channel()}

    @app.post('/api/updates/channel')
    async def save_channel(payload: dict):
        selected = payload.get('channel')
        if selected not in ('stable', 'beta'):
            return JSONResponse({'error': '无效的更新渠道'}, status_code=400)
        console.kernel.store.update(**{'ui.update_channel': selected})
        return {'channel': selected}

    @app.post('/api/updates/check')
    async def check_updates(force: bool = False):
        return await update_checker.check(force, channel())
