"""不启动服务器或宿主，检查控制台的公开契约。"""
from types import SimpleNamespace

import httpx
import pytest

from maapetit_bot import __version__
from maapetit_bot.web.app import WebConsole


def test_route_inventory():
    groups = {
        'GET': 'updates state events logs/tail report fishing fishing.png shot testbench/recent settings commands diag detect-host setup-state',
        'POST': 'control/start control/stop updates/channel updates/check testbench settings whitelist alerts/test setup',
        'DELETE': 'whitelist',
    }
    expected = {(method, '/api/' + path) for method, paths in groups.items() for path in paths.split()}
    actual = [(method, route.path) for route in WebConsole(None).app.routes
              if route.path.startswith('/api/') for method in route.methods]
    assert sorted(actual) == sorted(expected)


@pytest.mark.asyncio
async def test_console_pages_and_api_session():
    console = WebConsole(SimpleNamespace(engine=SimpleNamespace(last_routes=[])))
    console.token = 'local-test-only'
    transport = httpx.ASGITransport(app=console.app)
    async with httpx.AsyncClient(transport=transport, base_url='http://localhost') as client:
        assert (await client.get('/healthz')).json() == {'ok': True, 'version': __version__}
        assert (await client.get('/api/testbench/recent')).status_code == 401
        for path, marker in [('/', 'control-start'), ('/wizard', 'host-path')]:
            page = await client.get(path)
            assert page.status_code == 200 and marker in page.text
            assert '<style>' in page.text and '<script>' in page.text
            assert all(tag not in page.text for tag in ('__CSS__', '__VERSION__', '__SCRIPT__'))
            if path == '/':
                assert 'v' + __version__ in page.text
        assert (await client.get('/api/testbench/recent')).json() == {'routes': []}
        assert (await client.get('/avatar.png')).content.startswith(b'\x89PNG')


@pytest.mark.asyncio
async def test_logs_read_only_fixture(tmp_path):
    path = tmp_path / 'sample.log'
    path.write_text('ok\nwarn first\nerror last\nprogress\n', encoding='utf-8')
    console = WebConsole(SimpleNamespace(hub=SimpleNamespace(path=lambda *args: path)))
    console.token = 'local-log-test'
    transport = httpx.ASGITransport(app=console.app)
    async with httpx.AsyncClient(transport=transport, base_url='http://localhost') as client:
        await client.get('/')
        assert (await client.get('/api/logs/tail?lines=1')).json()['lines'] == ['error last']
