import json
from pathlib import Path

import httpx
import pytest

from investigator.__main__ import main
from investigator.demo import create
from investigator.intake import Ticket, email_text


@pytest.mark.parametrize("provider", ["jira", "youtrack"])
def test_tickets(provider, monkeypatch):
    calls = []
    monkeypatch.setenv(provider.upper() + "_URL", "https://example.invalid")
    monkeypatch.setenv(provider.upper() + "_TOKEN", "test-only")
    monkeypatch.setenv("JIRA_EMAIL", "test@example.invalid")

    def respond(request):
        calls.append(request.method)
        if provider == "jira":
            assert request.headers["authorization"].startswith("Basic ")
            assert request.url.path.startswith("/rest/api/3/issue/OPS-12")
        else:
            assert request.headers["authorization"] == "Bearer test-only"
            assert request.url.path.startswith("/api/issues/OPS-12")
        if request.method == "POST":
            payload = json.loads(request.content)
            assert "body" in payload if provider == "jira" else "text" in payload
            assert "test-only" not in str(payload)
            return httpx.Response(201, json={})
        fields = {"summary": "Generation", "description": "power down"}
        if provider == "jira":
            fields = {
                "fields": {
                    "summary": "Generation",
                    "description": {
                        "content": [{"type": "text", "text": "power down"}]
                    },
                }
            }
        return httpx.Response(200, json=fields)

    t = Ticket(provider, "OPS-12", httpx.MockTransport(respond))
    assert "power down" in t.read()
    assert calls == ["GET"]
    t.comment(
        {
            "primary": {
                "end": "2026-06-28",
                "before": {"total": 4},
                "after": {"total": 2},
            },
            "metric": "power",
            "finding": "volume_drop",
            "next_check": "Check sources.",
        }
    )
    assert calls == ["GET", "POST"]
    with pytest.raises(ValueError):
        Ticket(provider, "../../x")
    monkeypatch.setenv(provider.upper() + "_URL", "http://example.invalid")
    with pytest.raises(ValueError):
        Ticket(provider, "OPS-4")


def test_mail_launch_and_deduplication(tmp_path, monkeypatch):
    raw = Path("examples/alert.eml").read_bytes()
    assert "solar" in email_text(raw)
    assert email_text(raw, {"wrong@example.invalid"}) is None
    with pytest.raises(ValueError):
        email_text(b"x" * 512001)

    class Mail:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def login(self, *a):
            return "OK"

        def select(self, folder, readonly):
            assert readonly
            return "OK", []

        def response(self, *a):
            return "OK", [b"1"]

        def uid(self, op, *args):
            if op == "search":
                return "OK", [b"9"]
            assert args[-1] == "(BODY.PEEK[])"
            return "OK", [(None, raw)]

    monkeypatch.setattr("imaplib.IMAP4_SSL", Mail)
    for key in ("HOST", "USER", "FOLDER", "PASSWORD", "SENDERS"):
        monkeypatch.setenv("IMAP_" + key, "alarms@example.invalid")
    p = tmp_path / "fixture.sqlite"
    create(p)
    monkeypatch.setenv("INCIDENT_DSN", str(p))
    monkeypatch.setattr(
        "sys.argv",
        [
            "investigator",
            "run",
            "--inbox",
            "--end",
            "2026-06-28",
            "--offline",
            "--out",
            str(tmp_path / "out"),
        ],
    )
    main()
    main()
    results = list((tmp_path / "out").glob("*/evidence.json"))
    assert len(results) == 1
    assert json.loads(results[0].read_text())["finding"] == "packet_rejection"
