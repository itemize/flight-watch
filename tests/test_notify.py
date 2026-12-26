"""텔레그램이 잠깐 안 될 때 다시 시도하고, 끝내 안 돼도 멈추지 않기."""
from types import SimpleNamespace

import pytest
import requests

from flightwatch import main, notify


def fake(monkeypatch, *results):
    calls = []

    def post(url, **kw):
        r = results[len(calls)]
        calls.append(kw["json"]["text"])
        if isinstance(r, Exception):
            raise r

        def check():
            if r >= 400:
                raise requests.HTTPError(str(r))
        return SimpleNamespace(status_code=r, raise_for_status=check)

    monkeypatch.setattr(notify.requests, "post", post)
    monkeypatch.setattr(notify.time, "sleep", lambda s: None)
    return calls


def test_send_retries(monkeypatch):
    calls = fake(monkeypatch, requests.ReadTimeout(), 502, 200)
    notify.send("t", "c", "안녕")
    assert len(calls) == 3


def test_send_does_not_retry_bad_request(monkeypatch):
    calls = fake(monkeypatch, 400, 200)
    with pytest.raises(requests.HTTPError):
        notify.send("t", "c", "x")
    assert len(calls) == 1


def test_deliver_reports_failure_without_raising(monkeypatch, capsys):
    fake(monkeypatch, *[requests.ConnectionError("https://api.telegram.org/botSECRET/")] * 3)
    assert main.deliver("SECRET", "c", ["x"]) is False
    assert "SECRET" not in capsys.readouterr().out
    fake(monkeypatch, 200, 200)
    assert main.deliver("t", "c", ["a", "b"]) is True
