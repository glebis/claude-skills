import json

from .conftest import NOTE


def test_show_text_output(api, run, capsys):
    api.responses["/notes/not_abc123"] = NOTE
    run("show", "not_abc123", "--transcript")
    out = capsys.readouterr().out
    assert "# Test Meeting: Q1" in out
    assert "Time: 10:00–11:27" in out
    assert "Test summary" in out
    assert "[10:00] [microphone] Hello everyone" in out
    assert "[10:00] [Speaker B] Me too" in out


def test_show_requests_transcript_only_when_asked(api, run, capsys):
    api.responses["/notes/not_abc123"] = NOTE
    run("show", "not_abc123", "--format", "json")
    assert json.loads(capsys.readouterr().out)["id"] == "not_abc123"
    run("show", "not_abc123", "--transcript")
    assert api.calls == [
        ("/notes/not_abc123", None),
        ("/notes/not_abc123", {"include": "transcript"}),
    ]
