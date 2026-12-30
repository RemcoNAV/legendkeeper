import time

import pytest
from fake_legendkeeper import KEY, FakeLegendKeeper
from starlette.testclient import TestClient

import app
import signin
from legendkeeper import LegendKeeper

URL = "https://connector.example.com"
CLIENT_ID = "connector-client"
READER = "reader@example.com"
SETTINGS = {
    "PUBLIC_URL": URL, "GOOGLE_CLIENT_ID": CLIENT_ID, "ALLOWED_EMAILS": READER,
    "LEGENDKEEPER_API_KEY": KEY, "ALLOW_WRITING": "true",
}


def google_says(**changes):
    return {"aud": CLIENT_ID, "sub": "1", "email": READER, "email_verified": "true",
            "scope": "openid email", "exp": str(int(time.time()) + 3600), **changes}


@pytest.fixture
def google(monkeypatch):
    """Stand in for Google: maps a token to Google's answer about it."""
    answers = {"good": google_says()}

    async def ask_google(token):
        answer = answers.get(token)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(signin, "ask_google", ask_google)
    return answers


@pytest.fixture
def lk(monkeypatch):
    async def no_wait(_seconds):
        pass

    monkeypatch.setattr(LegendKeeper.__init__, "__defaults__", (None, no_wait))
    return FakeLegendKeeper()


class Claude:
    def __init__(self, client):
        self.client = client

    def post(self, method="tools/list", params=None, token="good", **headers):
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return self.client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            headers={"Accept": "application/json, text/event-stream", **headers})

    def tools(self):
        return {tool["name"] for tool in self.post().json()["result"]["tools"]}

    def use(self, tool, fails=False, **arguments):
        result = self.post("tools/call", {"name": tool, "arguments": arguments}).json()["result"]
        answer = result["content"][0]["text"]
        assert bool(result.get("isError")) is fails, answer
        return answer


@pytest.fixture
def connect(google, lk):
    open_clients = []

    def start(**settings):
        client = TestClient(app.create_app({**SETTINGS, **settings}, lk.transport()), base_url=URL)
        client.__enter__()
        open_clients.append(client)
        return Claude(client)

    yield start
    for client in open_clients:
        client.__exit__(None, None, None)


@pytest.fixture
def claude(connect):
    return connect()
