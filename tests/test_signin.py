import httpx2
import pytest
from conftest import CLIENT_ID, SETTINGS, URL, google_says

import app


def test_without_sign_in_claude_is_told_where_to_sign_in(claude):
    response = claude.post(token=None)
    assert response.status_code == 401
    pointer = f"{URL}/.well-known/oauth-protected-resource/mcp"
    assert f'resource_metadata="{pointer}"' in response.headers["WWW-Authenticate"]
    assert claude.client.get(pointer).json()["authorization_servers"] == ["https://accounts.google.com"]


@pytest.mark.parametrize("answer", [
    None, google_says(aud="another-app"), google_says(email="stranger@example.com"),
    google_says(email_verified="false"), {"aud": CLIENT_ID, "exp": "9999999999"},
    google_says(exp="1000000000"), google_says(exp="soon"), httpx2.ConnectError("unreachable"),
], ids=["made up", "other app", "not invited", "unverified", "no email", "expired", "no end", "unreachable"])
def test_every_other_token_is_refused(claude, google, lk, answer):
    google["bad"] = answer
    response = claude.post("tools/call", {"name": "list_pages", "arguments": {}}, token="bad")
    assert response.status_code == 401
    assert not lk.calls


def test_other_websites_and_addresses_are_refused(claude):
    assert claude.post(Origin="https://evil.example").status_code == 403
    assert claude.post(Host="evil.example").status_code == 421
    assert claude.client.post("/mcp?access_token=good", json={}).status_code == 401


@pytest.mark.parametrize("name", [name for name in SETTINGS if name != "ALLOW_WRITING"])
def test_a_missing_or_empty_setting_stops_the_app(name):
    with pytest.raises(KeyError):
        app.create_app({key: SETTINGS[key] for key in SETTINGS if key != name})
    with pytest.raises(ValueError):
        app.create_app({**SETTINGS, name: ""})


def test_logs_hold_no_token_address_key_or_search_words(claude, google, caplog):
    caplog.set_level("INFO")
    google["secret-token"] = google_says(email="stranger@example.com")
    claude.post(token="secret-token")
    claude.use("search", query="hiddenvillain")
    assert "not invited" in caplog.text
    for private in ("secret-token", "stranger", "lk_test", "hiddenvillain"):
        assert private not in caplog.text
