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


# ---------- live mixing ----------
import mixer  # noqa: E402

LIVE = """---
mix: live
---

## A
Here is the first big story of the day {B: mm-hm} and it matters a lot.

## B -0.4
Wait, really?

## A sting
Next topic.
"""


def test_parse_header_mods_and_reactions():
    meta, segs = textprep.parse_script(LIVE)
    assert meta["mix"] == "live"
    assert segs[0]["text"] == "Here is the first big story of the day and it matters a lot."
    (r,) = segs[0]["overlays"]
    assert r["speaker"] == "B" and r["text"] == "mm-hm" and 0.5 < r["at"] < 0.75
    assert (segs[1]["gap"], segs[1]["sting"]) == (-0.4, None)
    assert (segs[2]["gap"], segs[2]["sting"]) == (None, True)


def test_header_label_is_ignored_and_old_scripts_unchanged():
    _, segs = textprep.parse_script("## A — intro\nHello there.\n\n## B\nHi.\n")
    assert [(s["gap"], s["sting"], s["overlays"]) for s in segs] == [(None, None, [])] * 2


def test_lint_flags_self_reaction_and_long_reaction():
    c = {code for code, _ in codes("Well {A: yes} that is so {B: I really do think that is right} true.")}
    assert {"self-reaction", "long-reaction"} <= c


def test_live_estimate_is_shorter_than_segmented():
    plain = "---\nmix: {}\n---\n\n## A\nOne line.\n\n## B\nTwo lines.\n\n## A\nThree.\n"
    seg = textprep.lint(plain.format("segmented"))[1]["estimated_seconds"]
    live = textprep.lint(plain.format("live"))[1]["estimated_seconds"]
    assert live < seg


CUES = {"ident": 3.6, "sting1": 0.8, "sting2": 0.8, "sting3": 0.8, "outro": 4.0}


def _turns():
    return [{"file": "01_A", "speaker": "A", "text": "One.", "dur": 5.0, "gap": None, "sting": None,
             "overlays": [{"file": "01r1_B", "at": 0.5, "dur": 0.4}]},
            {"file": "02_B", "speaker": "B", "text": "Two?", "dur": 3.0, "gap": -0.5, "sting": None, "overlays": []},
            {"file": "03_A", "speaker": "A", "text": "Three.", "dur": 2.0, "gap": None, "sting": True, "overlays": []}]


def test_timeline_overlap_ducks_previous_and_places_reaction():
    ev = mixer.plan_timeline(_turns(), CUES, mode="live")
    starts = {(k, str(key)): s for k, key, s, _ in ev}
    a1 = starts[("voice", "0")]
    assert abs(a1 - 2.8) < 1e-9                                   # ident 3.6 - 0.8 overlap
    assert abs(starts[("voice", "1")] - (a1 + 5.0 - 0.5)) < 1e-9   # B cuts in 0.5 s early
    duck = next(x for k, key, _, x in ev if k == "voice" and key == 0)
    assert duck["duck_from"] == 4.5
    assert abs(starts[("reaction", "(0, 0)")] - (a1 + 2.5 + mixer.REACTION_LAG)) < 1e-9
    assert [key for k, key, _, _ in ev if k == "cue"] == ["ident", "sting1", "outro"]  # only the asked-for sting


def test_segmented_mode_keeps_stings_unless_gap_given():
    ev = mixer.plan_timeline(_turns(), CUES, mode="segmented")
    assert [key for k, key, _, _ in ev if k == "cue"] == ["ident", "sting1", "outro"]  # turn 2 has a gap -> no sting
    t = [{"file": f, "dur": 2.0} for f in "abc"]
    ev = mixer.plan_timeline(t, CUES, mode="segmented")
    assert [key for k, key, _, _ in ev if k == "cue"] == ["ident", "sting1", "sting2", "outro"]


def test_overlap_never_starts_before_previous_turn():
    t = [{"file": "a", "dur": 1.0}, {"file": "b", "dur": 1.0, "gap": -3.0}]
    ev = mixer.plan_timeline(t, CUES, mode="live")
    v = [s for k, _, s, _ in ev if k == "voice"]
    assert abs(v[1] - v[0] - mixer.MIN_TURN_LEAD) < 1e-9
