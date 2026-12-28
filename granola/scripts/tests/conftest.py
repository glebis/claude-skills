import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import granola

NOTE = {
    "id": "not_abc123",
    "title": "Test Meeting: Q1",
    "created_at": "2026-02-28T10:00:00Z",
    "owner": {"name": "Alex Doe", "email": "alex@example.com"},
    "attendees": [
        {"name": "Alex Doe", "email": "alex@example.com"},
        {"email": "sam@example.com"},
    ],
    "calendar_event": {
        "start_time": "2026-02-28T10:00:00+01:00",
        "end_time": "2026-02-28T11:27:00+01:00",
    },
    "summary_markdown": "Test summary",
    "transcript": [
        {"start_time": "2026-02-28T10:00:05+01:00", "text": "Hello everyone", "speaker": {"source": "microphone"}},
        {"start_time": "2026-02-28T10:00:09+01:00", "text": "Hi there", "speaker": {"source": "speaker"}},
        {"start_time": "2026-02-28T10:00:12+01:00", "text": "Me too", "speaker": {"diarization_label": "Speaker B"}},
        {"start_time": "2026-02-28T10:00:15+01:00", "text": "  ", "speaker": None},
    ],
}


@pytest.fixture
def api(monkeypatch):
    """Replace the network layer: set api.responses, read api.calls."""

    class FakeApi:
        responses = {}
        calls = []

        def get(self, path, params=None):
            self.calls.append((path, params))
            response = self.responses[path]
            return response.pop(0) if isinstance(response, list) else response

    fake = FakeApi()
    fake.responses, fake.calls = {}, []
    monkeypatch.setattr(granola, "api_get", fake.get)
    return fake


@pytest.fixture
def run(monkeypatch):
    """Run the CLI through main(), so argument parsing is covered too."""

    def _run(*argv):
        monkeypatch.setattr(sys, "argv", ["granola.py", *argv])
        granola.main()

    return _run
