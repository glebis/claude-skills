"""Offline tests for the pure parts: lint, prep, emotion rendering, Orpheus chunking.
Run: python3 -m pytest podcast-briefing/tests -q
"""
import pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import emotion, textprep  # noqa: E402
from providers.orpheus import chunk  # noqa: E402


def codes(text, **kw):
    issues, _ = textprep.lint(f"---\nlanguage: en\n---\n\n## A\n{text}\n", **kw)
    return {(i["code"], i["severity"]) for i in issues if i["seg"]}


def test_clean_news_text_has_no_findings():
    assert codes("OpenAI released GPT-6.2 Astra. Revenue grew 3.5% to $1.2 million in 2026.") == set()


def test_url_email_table_are_errors():
    c = codes("See https://example.com/a?b=1 or mail press@example.com. | a | b |")
    assert {("url", "error"), ("email", "error")} <= c


def test_domain_inside_email_reported_once():
    issues, _ = textprep.lint("---\n---\n\n## A\nWrite to press@example.com today.\n")
    assert [i["code"] for i in issues if i["seg"]] == ["email"]


def test_model_names_warn_but_hashes_error():
    assert ("model-name", "warning") in codes("Llama-3.1-405B-Instruct and eleven_v4_turbo were compared.")
    assert ("id-hash", "error") in codes("Order A1b2C3d4E5f6G7h8 shipped.")
    assert not any(sev == "error" for _, sev in codes("Llama-3.1-405B-Instruct was released."))


def test_long_numbers_and_phones():
    assert ("long-number", "error") in codes("The code is 123456.")
    assert ("phone", "error") in codes("Call +1 (555) 123-4567.")
    assert ("number-group", "warning") in codes("It cost 1,234,567,890 dollars.")


def test_prep_strips_markdown_and_alternates_speakers():
    out = textprep.prep("# Title\n\n**Bold** [link](https://x.org) text.\n\nSecond para.\n\nThird.")
    _, segs = textprep.parse_script(out)
    assert [s["speaker"] for s in segs] == ["A", "B", "A"]
    assert segs[0]["text"] == "Bold link text."


def test_emotion_render_per_style():
    t = "[excited] Big news! [laugh] Wow. [whisper] Quiet."
    assert emotion.render(t, "elevenlabs", True) == "[excited] Big news! [laughs] Wow. [whispers] Quiet."
    assert emotion.render(t, "orpheus-tokens", True) == "Big news! <laugh> Wow. Quiet."
    assert emotion.render(t, "orpheus-directions", True).startswith("[excited] Big news! [laughing]")
    assert emotion.render(t, "elevenlabs", False) == "Big news! Wow. Quiet."


def test_token_style_rejects_delivery_tags_in_lint():
    c = codes("[excited] Hello there.", tag_style="orpheus-tokens", emotion_on=True)
    assert ("tag-unsupported", "error") in c


def test_chunk_respects_limit_and_keeps_text():
    text = "[excited] " + "This sentence is about forty-five characters long. " * 8
    parts = chunk(text.strip(), 200)
    assert all(len(p) <= 200 for p in parts)
    assert " ".join(parts).split() == text.split()


def test_chunk_never_emits_tag_only_pieces():
    parts = chunk("[excited] " + "word " * 60, 40)
    assert all(emotion.strip(p) for p in parts)
