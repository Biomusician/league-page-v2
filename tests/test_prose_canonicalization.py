"""Machine-wrapped prose must never reach the editor box.

`nl2br` makes a stored newline a real line break, which is right for the
prose Jonathan types and wrong for the prose Claude Code writes to a file,
because that is hard-wrapped at about 78 columns so a diff reads well. The
symptom was a textarea full of breaks mid-sentence that he repaired by
hand with DELETE and SPACE, and that came back every time the card
re-rendered.

These lock down the rule and the two boundaries it is applied at.
"""
from __future__ import annotations

from leaguepage.prose import canonicalize, render

WRAPPED = """\
<b>Tyler Shough, QB (Sealed) - New Orleans at Baltimore</b>

The most useful player in Disco last week was on a bench. Shough
scored 23.20
for Goff'n with the Boys while Sealed started Jared Goff for 15.44 and
Justin Herbert for 14.26.
"""


def test_the_reported_paragraph_comes_back_as_one_line():
    out = canonicalize(WRAPPED)
    assert ("The most useful player in Disco last week was on a bench. "
            "Shough scored 23.20 for Goff'n with the Boys while Sealed "
            "started Jared Goff for 15.44 and Justin Herbert for 14.26."
            ) in out


def test_the_html_header_survives_untouched():
    out = canonicalize(WRAPPED)
    assert "<b>Tyler Shough, QB (Sealed) - New Orleans at Baltimore</b>" in out
    # and it is still on a line of its own, not folded into the paragraph
    assert out.splitlines()[0].endswith("</b>")


def test_blank_lines_still_separate_paragraphs():
    text = ("One wrapped paragraph that runs along for a while and then\n"
            "carries straight on past the margin here.\n"
            "\n"
            "A second wrapped paragraph that also runs along for a while\n"
            "and carries on past its own margin too.\n")
    out = canonicalize(text)
    paras = [p for p in out.split("\n\n") if p.strip()]
    assert len(paras) == 2
    assert all("\n" not in p.strip() for p in paras)


def test_no_double_spaces_and_no_words_run_together():
    out = canonicalize(WRAPPED)
    assert "  " not in out
    assert "Shoughscored" not in out
    assert "benchShough" not in out
    # every original word is still present, in order
    assert "on a bench. Shough scored 23.20 for" in out


def test_crlf_input_is_handled():
    out = canonicalize(WRAPPED.replace("\n", "\r\n"))
    assert "\r" not in out
    assert ("Shough scored 23.20 for Goff'n with the Boys") in out


def test_a_short_line_is_a_break_he_meant():
    text = ("Eek.\n"
            "Ew.\n"
            "Yikes.\n")
    assert canonicalize(text) == text


def test_one_line_verdicts_after_a_long_paragraph_survive():
    text = ("A long wrapped sentence that keeps going well past the margin\n"
            "and finishes on the next line here.\n"
            "\n"
            "Enough said.\n")
    out = canonicalize(text)
    assert "Enough said." in out.split("\n\n")[-1]


def test_lists_are_not_destroyed():
    text = ("- first item that is quite long and runs along past the wrap\n"
            "  margin and continues here\n"
            "- second item\n"
            "\n"
            "1. numbered item\n"
            "2. another\n")
    out = canonicalize(text)
    assert out.count("\n- ") >= 1 or out.startswith("- ")
    assert "- second item" in out
    assert "1. numbered item" in out
    assert "2. another" in out


def test_headings_and_tables_are_left_alone():
    text = ("## A heading\n"
            "\n"
            "| a | b |\n"
            "| - | - |\n"
            "| 1 | 2 |\n")
    assert canonicalize(text) == text


def test_fenced_code_is_never_joined():
    text = ("```\n"
            "a line that is quite long and would otherwise look wrapped to us\n"
            "another line carrying on\n"
            "```\n")
    assert canonicalize(text) == text


def test_it_is_idempotent_so_it_can_sit_on_a_read_path():
    once = canonicalize(WRAPPED)
    assert canonicalize(once) == once


def test_commissioner_stanzas_are_not_flattened():
    """His typed breaks are content. This is the case canonicalize must
    never be pointed at, and the reason it is not applied to sections."""
    stanza = ("The Dude Abides.\n"
              "VHS Cowboys.\n"
              "Stafford and Sons.\n")
    assert canonicalize(stanza) == stanza


def test_rendering_a_canonical_paragraph_has_no_stray_break():
    html = render(canonicalize(WRAPPED))
    body = html.split("</b>", 1)[1]
    assert "<br" not in body


def test_rendering_the_wrapped_original_is_what_the_bug_looked_like():
    """Proof the fix is load-bearing rather than cosmetic."""
    assert "<br" in render(WRAPPED)


def test_a_wrap_where_the_sentence_ended_at_the_margin_is_still_joined():
    """The residual case: the wrapper broke after a full stop because the
    line had run to column 78, not because anybody meant a break there."""
    text = ("The football case is that RotoBaller ranks him the QB9 for 2026.\n"
            "Bandit has since replaced Maye with Brock Purdy and left him.\n")
    out = canonicalize(text)
    assert out.count("\n") <= 1
    assert "for 2026. Bandit has since" in out


def test_a_short_verdict_after_a_full_stop_is_still_a_break_he_meant():
    text = ("Woof.\n"
            "Enough said.\n")
    assert canonicalize(text) == text


def test_a_ranking_label_row_is_never_joined_onto_its_capsule():
    """Shipped in Disco week 2: `**1. Team** · was 6 · 2-0 · 169.20` ends in
    a number, read as a wrap, and swallowed the note beneath it."""
    text = ("**1. The Dude Abides (The Dude)** · was 6 · 2-0 · 169.20\n"
            "League-best score, the week's widest margin at 43.00.\n")
    assert canonicalize(text) == text


def test_a_bold_label_standing_alone_stays_on_its_own_line():
    text = ("**Tier 1**\n"
            "The teams that won the week and earned it.\n")
    assert canonicalize(text) == text


def test_a_bold_lead_followed_by_prose_still_unwraps():
    text = ("**Top Score: The Dude Abides (The Dude), 169.20.** The best score in\n"
            "Disco and the widest margin of the week.\n")
    out = canonicalize(text)
    assert "The best score in Disco and the widest margin" in out
