import pytest
import requests
from bot import inbox


@pytest.fixture
def delays(monkeypatch):
    result = []
    monkeypatch.setenv("AMU_HOOK_READ", "test")
    monkeypatch.setattr(inbox.time, "sleep", result.append)
    monkeypatch.setattr(inbox.telegram, "api", lambda *a: pytest.fail("Unexpected Telegram API call"))
    return result


def test_reset_does_not_lose_or_duplicate_events(monkeypatch, delays):
    state = {"hook_cursor": 3}
    attempts = []
    def read(path, after):
        attempts.append((path, after))
        if len(attempts) == 1:
            raise requests.ConnectionError(ConnectionResetError(104, "Connection reset by peer"))
        if len(attempts) == 2:
            raise requests.Timeout()
        return [{"seq": n, "update": n} for n in (3, 4, 4, 5)]
    monkeypatch.setattr(inbox, "call", read)
    assert list(inbox.updates(None, state)) == [4, 5]
    assert state["hook_cursor"] == 5
    assert attempts == [("/queue", 3)] * 3
    assert delays == [1, 3]


@pytest.mark.parametrize("status,expected", [(503, [1, 3, 7]), (403, [])])
def test_persistent_error_stays_visible(monkeypatch, delays, status, expected):
    state = {"hook_cursor": 7}
    def fail(*args, **kwargs):
        response = requests.Response()
        response.status_code = status
        response.raise_for_status()
    monkeypatch.setattr(inbox, "call", fail)
    with pytest.raises(requests.HTTPError):
        list(inbox.updates(None, state))
    assert delays == expected
    assert state["hook_cursor"] == 7
