from src.webhooks import sender


class FakeResponse:
    status_code = 200


def test_send_returns_status(monkeypatch):
    monkeypatch.setattr(sender.requests, "post", lambda *a, **k: FakeResponse())
    assert sender.send("https://example.com/hook", {"event": "ping"}) == 200
