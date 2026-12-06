"""Copy buttons work on a panel opened at http://<lan address>: the browser has no navigator.clipboard there (it is not
a secure context), so every copy goes through app.js copyText, which falls back to a selected textarea."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"


def test_copy_buttons_go_through_the_fallback():
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "async function copyText(" in app and 'execCommand("copy")' in app
    for js in WEB.glob("*.js"):
        if js.name == "app.js":
            continue
        text = js.read_text(encoding="utf-8")
        assert "navigator.clipboard" not in text, f"{js.name}: copy with copyText(), not the clipboard API"


def test_a_shown_token_wraps_on_a_phone():
    settings = (WEB / "settings.js").read_text(encoding="utf-8")
    assert 'h("span", { class: "mono shownonce" }, apiTokenShown.token)' in settings
    css = (WEB / "style.css").read_text(encoding="utf-8")
    assert re.search(r"\.shownonce \{[^}]*overflow-wrap: anywhere", css)


# -- wording by head (#134). What each page says for each head is tested in tests/test_head_words.py; these keep the
#    mower-only phrases from coming back as fixed text, in the pages and in the Help pages the panel serves.
DOCS = WEB.parent / "docs" / "user"
GONE_FROM_PAGES = ["Time mowing", "Area mowed", "Last mow\"", "\"Mows\"", "mowing track", "mowing part of the track",
                   "counted as a mow", "over mows", " mows\"", "running mow", "a mow already", "while a mow",
                   "start mows", "spins the blades", "never mows past", "Deck and compute", "m deck on a"]
GONE_FROM_HELP = ["across mows", "two mows or more", "a mow paused", "what that run mowed", "one mow split",
                  "Deck and CPU", "with every mow", "a mow that was stopped", "the last mow went", "while it mows",
                  "a mow that is already", "spins the blades", "start mows", "busy mowing"]
GONE_FROM_SERVER = ["mowed no area", "follows now is mowing", "next mow adds", "a running mow", "blades stopped, no RTK",
                    "On a real mow", "start mows"]


def test_the_pages_hold_no_fixed_mower_only_wording():
    for name in ("app.js", "ops.js", "settings.js", "studio.js", "index.html"):
        text = (WEB / name).read_text(encoding="utf-8")
        for phrase in GONE_FROM_PAGES:
            assert phrase not in text, f"{name}: “{phrase}” is said for every head; word it with headWords()"


def test_the_help_pages_hold_no_mower_only_wording_for_any_run():
    for page in DOCS.glob("*.md"):
        text = page.read_text(encoding="utf-8")
        for phrase in GONE_FROM_HELP:
            assert phrase not in text, f"{page.name}: “{phrase}” is true of a mow only"


def test_the_words_for_a_head_are_chosen_in_one_place():
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "function headWords(" in app
    for word in ('"mowed"', '"cleared"', '"clearing"', '"snow runs"', '"good to mow"'):
        assert app.count(word) == 1, f"{word} belongs in HEAD_WORDS (or lawnSummary) only"
    for name in ("ops.js", "settings.js", "studio.js"):
        text = (WEB / name).read_text(encoding="utf-8")
        assert "good to mow" not in text and '"mowed"' not in text and '"cleared"' not in text, name


def test_the_server_says_no_mow_for_every_head():
    for path in (WEB.parent / "app").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for phrase in GONE_FROM_SERVER:
            assert phrase not in text, f"{path.name}: “{phrase}” is said for every head"


def test_the_help_names_healths_head_card_as_the_page_does():
    assert 'card("Head and compute",' in (WEB / "app.js").read_text(encoding="utf-8")
    assert "**Head and compute:**" in (DOCS / "health.md").read_text(encoding="utf-8")
