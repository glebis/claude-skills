import json

import pytest

from .conftest import NOTE


def test_export_writes_fathom_compatible_markdown(api, run, capsys, tmp_path):
    api.responses["/notes/not_abc123"] = NOTE
    run("export", "not_abc123", "--vault", str(tmp_path))

    result = json.loads(capsys.readouterr().out)
    path = tmp_path / "Sessions" / "20260228-test-meeting-q1.md"
    assert result["exported"] == str(path)
    assert result["participants"] == ["Alex Doe", "sam@example.com"]
    assert result["duration"] == "01:27"

    content = path.read_text(encoding="utf-8")
    assert content.startswith("---\ngranola_id: not_abc123\n")
    assert 'title: "Test Meeting: Q1"' in content
    assert "date: 2026-02-28" in content
    assert "duration: 01:27" in content
    assert "source: granola" in content
    assert "## Summary\n\nTest summary" in content


def test_export_attributes_speakers_and_skips_blank_lines(api, run, capsys, tmp_path):
    api.responses["/notes/not_abc123"] = NOTE
    out = tmp_path / "custom.md"
    run("export", "not_abc123", "--output", str(out))
    transcript = out.read_text(encoding="utf-8").split("## Transcript\n\n")[1]
    assert transcript.strip().split("\n\n") == [
        "**Alex Doe**: Hello everyone",
        "**Other**: Hi there",
        "**Speaker B**: Me too",
    ]


@pytest.mark.parametrize("event", [{}, None, {"start_time": "2026-02-28T10:00:00Z"}, {"start_time": "x", "end_time": "y"}])
def test_export_omits_unknown_duration(api, run, capsys, tmp_path, event):
    api.responses["/notes/not_abc123"] = {**NOTE, "calendar_event": event}
    out = tmp_path / "custom.md"
    run("export", "not_abc123", "--output", str(out))
    assert json.loads(capsys.readouterr().out)["duration"] is None
    assert "duration:" not in out.read_text(encoding="utf-8")
