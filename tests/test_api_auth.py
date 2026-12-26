"""Tokenförnyelse: ett slutligt 401 ska räknas som utgången inloggning, inte som tillfälligt fel."""

from __future__ import annotations

import time

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from custom_components.malarenergi import api
from custom_components.malarenergi.api import AuthError, MalarenergiClient, Tokens


async def _server(monkeypatch, *, second_status: int, data_status: int = 401):
    calls: list[tuple[str, str]] = []
    data_requests = 0

    async def token(request: web.Request) -> web.Response:
        calls.append(("POST", "/connect/token"))
        return web.json_response({"access_token": "new", "refresh_token": "new-refresh", "expires_in": 3600})

    async def data(request: web.Request) -> web.Response:
        nonlocal data_requests
        data_requests += 1
        calls.append(("GET", "/api/v2/test"))
        if data_requests == 2 and data_status == 200:
            return web.json_response({"ok": True})
        return web.Response(status=second_status if data_requests > 1 else 401)

    app = web.Application()
    app.router.add_post("/connect/token", token)
    app.router.add_get("/api/v2/test", data)
    server = TestServer(app)
    await server.start_server()
    monkeypatch.setattr(api, "BFF", str(server.make_url("")).rstrip("/"))
    monkeypatch.setattr(api, "IDENTITY", str(server.make_url("")).rstrip("/"))
    return server, calls


async def test_final_401_after_refresh_raises_auth_error(monkeypatch):
    server, calls = await _server(monkeypatch, second_status=401)
    try:
        async with ClientSession() as session:
            client = MalarenergiClient(session, Tokens("old", "refresh", time.time() + 3600))
            with pytest.raises(AuthError):
                await client.get("/api/v2/test")
            assert calls == [("GET", "/api/v2/test"), ("POST", "/connect/token"), ("GET", "/api/v2/test")]
    finally:
        await server.close()


async def test_successful_refresh_is_persisted_and_request_retried(monkeypatch):
    server, calls = await _server(monkeypatch, second_status=401, data_status=200)
    saved: list[Tokens] = []
    try:
        async with ClientSession() as session:
            client = MalarenergiClient(session, Tokens("old", "refresh", time.time() + 3600), saved.append)
            assert await client.get("/api/v2/test") == {"ok": True}
            assert client.tokens.access_token == "new"
            assert client.tokens.refresh_token == "new-refresh"
            assert saved[0].access_token == "new"
            assert calls == [("GET", "/api/v2/test"), ("POST", "/connect/token"), ("GET", "/api/v2/test")]
    finally:
        await server.close()
