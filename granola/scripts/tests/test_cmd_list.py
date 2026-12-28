import json

from .conftest import NOTE


def test_list_json_output(api, run, capsys):
    api.responses["/notes"] = {"notes": [NOTE], "hasMore": False}
    run("list", "--format", "json")
    output = json.loads(capsys.readouterr().out)
    assert output["count"] == 1
    assert output["notes"][0]["id"] == "not_abc123"


def test_list_text_output_falls_back_to_email(api, run, capsys):
    api.responses["/notes"] = {"notes": [NOTE], "hasMore": False}
    run("list")
    out = capsys.readouterr().out
    assert "Found 1 notes" in out
    assert "2026-02-28  Test Meeting: Q1 with Alex Doe, sam@example.com" in out


def test_list_reads_one_page_by_default(api, run, capsys):
    api.responses["/notes"] = [{"notes": [NOTE], "hasMore": True, "cursor": "c1"}]
    run("list")
    assert api.calls == [("/notes", None)]


def test_list_all_follows_cursor_and_keeps_date_filter(api, run, capsys):
    api.responses["/notes"] = [
        {"notes": [NOTE], "hasMore": True, "cursor": "c1"},
        {"notes": [NOTE], "hasMore": False},
    ]
    run("list", "--all", "--after", "2026-02-01", "--format", "json")
    assert json.loads(capsys.readouterr().out)["count"] == 2
    assert api.calls == [
        ("/notes", {"created_after": "2026-02-01"}),
        ("/notes", {"cursor": "c1", "created_after": "2026-02-01"}),
    ]
