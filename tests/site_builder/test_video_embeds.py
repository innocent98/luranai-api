"""Video on a site: the model writes `<div data-luran-video="the pasted link">`, code turns it into a
YouTube or Vimeo player, or a "Watch video" button for any other link (nothing is embedded then)."""

import gc
import time

import pytest

from app.site_builder.bundle.html_rules import scan_html
from app.site_builder.bundle.video import expand_videos
from app.site_builder.engine.directives import (
    assemble_bundle,
    ops_from_blocks,
    parse_directives,
)
from app.site_builder.engine.grounding import find_ungrounded_claims
from app.site_builder.engine.prompts import build_system_prompt, edit_system_prompt
from tests.site_builder.engine_helpers import brief, corpus, edit_answer

YT = "dQw4w9WgXcQ"
YT_PLAYER = f'src="https://www.youtube-nocookie.com/embed/{YT}"'


def marker(link: str, extra: str = "") -> str:
    return f'<div data-luran-video="{link}"{extra}></div>'


def rules(html: str) -> set[str]:
    return {rule for rule, _message in scan_html(html)}


@pytest.mark.parametrize(
    "link",
    [
        f"https://www.youtube.com/watch?v={YT}",
        f"https://youtube.com/watch?v={YT}&amp;t=42s",
        f"https://m.youtube.com/watch?feature=share&amp;v={YT}",
        f"https://youtu.be/{YT}?si=Ab12Cd34",
        f"https://www.youtube.com/shorts/{YT}",
        f"https://www.youtube.com/embed/{YT}",
        f"https://www.youtube.com/live/{YT}",
        f"https://www.youtube-nocookie.com/embed/{YT}",
        f"http://youtu.be/{YT}",
        f"youtu.be/{YT}",
        f"www.youtube.com/watch?v={YT}",
    ],
)
def test_a_youtube_link_becomes_a_nocookie_player(link):
    out = expand_videos(marker(link))
    assert YT_PLAYER in out and out.count("<iframe") == 1
    assert rules(out) == set()


@pytest.mark.parametrize(
    "link, player",
    [
        ("https://vimeo.com/76979871", "https://player.vimeo.com/video/76979871"),
        ("https://www.vimeo.com/76979871/", "https://player.vimeo.com/video/76979871"),
        ("https://player.vimeo.com/video/76979871", "https://player.vimeo.com/video/76979871"),
        (
            "https://vimeo.com/76979871/8272103f6e",
            "https://player.vimeo.com/video/76979871?h=8272103f6e",
        ),
        (
            "https://vimeo.com/76979871?h=8272103f6e",
            "https://player.vimeo.com/video/76979871?h=8272103f6e",
        ),
        (
            "https://player.vimeo.com/video/76979871?h=8272103f6e&amp;badge=0",
            "https://player.vimeo.com/video/76979871?h=8272103f6e",
        ),
        (
            "https://vimeo.com/channels/staffpicks/76979871",
            "https://player.vimeo.com/video/76979871",
        ),
    ],
)
def test_a_vimeo_link_becomes_a_player_and_keeps_an_unlisted_hash(link, player):
    out = expand_videos(marker(link))
    assert f'src="{player}"' in out
    assert rules(out) == set()


@pytest.mark.parametrize(
    "link",
    [
        "https://www.tiktok.com/@adas/video/7300000000000000000",
        "https://www.facebook.com/watch/?v=123456",
        "https://cdn.example.test/tour.mp4",
        "https://www.youtube.com/playlist?list=PL1234567890",
        "https://www.youtube.com/@adaskitchen",
        "https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=short",
        "https://youtu.be/dQw4w9WgXcQ%22onload",
        "https://vimeo.com/adaskitchen",
    ],
)
def test_any_other_video_link_becomes_a_button_and_embeds_nothing(link):
    out = expand_videos(marker(link))
    assert "<iframe" not in out
    assert ">Watch video</a>" in out
    assert f'href="{link}"' in out and 'target="_blank"' in out and "noopener" in out
    assert rules(out) == set()


@pytest.mark.parametrize(
    "link", ["javascript:alert(1)", "data:text/html,x", "VIDEO_URL", "", "tour.mp4", "file:///x"]
)
def test_what_is_not_a_web_link_becomes_nothing(link):
    assert expand_videos(marker(link)) == marker(link)


def test_the_player_is_responsive_titled_and_able_to_play_in_the_preview():
    out = expand_videos(marker(f"https://youtu.be/{YT}", ' title="A tour of the bakery"'))
    player = out[out.index("<iframe") :]
    assert 'title="A tour of the bakery"' in player
    assert "width:100%" in player and "aspect-ratio:16/9" in player
    # the preview page is served with `Referrer-Policy: no-referrer`; YouTube refuses to play without one
    assert 'referrerpolicy="strict-origin-when-cross-origin"' in player
    assert "fullscreen" in player and "allowfullscreen" in player


def test_a_player_has_a_title_even_when_none_was_given():
    assert 'title="Video"' in expand_videos(marker(f"https://youtu.be/{YT}"))


def test_a_shorts_video_is_upright():
    out = expand_videos(marker(f"https://youtube.com/shorts/{YT}"))
    assert "aspect-ratio:9/16" in out and "max-width:360px" in out


def test_the_button_says_what_the_site_language_says():
    out = expand_videos(marker("https://cdn.example.test/a.mp4", ' data-label="Voir la vidéo"'))
    assert ">Voir la vidéo</a>" in out


def test_a_title_cannot_break_out_of_its_attribute():
    out = expand_videos(marker(f"https://youtu.be/{YT}", " title='\"><script>x</script>'"))
    assert "<script>x" not in out[out.index("<iframe") :]


@pytest.mark.parametrize(
    "link", [f"https://youtu.be/{YT}", "https://cdn.example.test/a.mp4", "https://vimeo.com/1234"]
)
def test_expanding_twice_changes_nothing(link):
    once = expand_videos(marker(link))
    assert expand_videos(once) == once


def test_what_else_is_inside_the_marker_stays_and_a_copied_player_is_not_doubled():
    html = (
        f'<p>Before</p>\n<div class="video" data-luran-video="https://youtu.be/{YT}">\n'
        f'  <iframe src="https://www.youtube-nocookie.com/embed/{YT}"></iframe>\n'
        "  <p>Our kitchen at work</p>\n</div>\n<p>After</p>"
    )
    out = expand_videos(html)
    assert out.count("<iframe") == 1
    assert "<p>Our kitchen at work</p>" in out
    assert out.startswith('<p>Before</p>\n<div class="video"') and out.endswith("<p>After</p>")


def test_changing_the_link_on_the_marker_replaces_the_player():
    first = expand_videos(marker(f"https://youtu.be/{YT}"))
    changed = first.replace(
        f'data-luran-video="https://youtu.be/{YT}"', 'data-luran-video="https://vimeo.com/1234"'
    )
    out = expand_videos(changed)
    assert "player.vimeo.com/video/1234" in out and "youtube" not in out


@pytest.mark.parametrize(
    "src",
    [
        f"https://www.youtube.com/watch?v={YT}",
        f"https://youtu.be/{YT}",
        f"https://www.youtube.com/embed/{YT}",
    ],
)
def test_an_iframe_the_model_wrote_anyway_is_converted(src):
    out = expand_videos(
        f'<div class="v"><iframe src="{src}" title="Tour" width="560"></iframe></div>'
    )
    assert YT_PLAYER in out and 'title="Tour"' in out and "width=" not in out
    assert rules(out) == set()


@pytest.mark.parametrize(
    "html",
    [
        '<iframe src="https://evil.test/x"></iframe>',
        '<iframe src="https://www.google.com/maps/embed?pb=1"></iframe>',
        '<iframe srcdoc="<b>x</b>"></iframe>',
        "<p>No video here, data-luran-video is only a word</p>",
    ],
)
def test_anything_else_is_left_exactly_as_it_was(html):
    assert expand_videos(html) == html


def test_the_refusal_says_how_to_add_a_video():
    (message,) = [m for r, m in scan_html('<iframe src="https://evil.test"></iframe>')]
    assert "Vimeo" in message and "data-luran-video" in message


@pytest.mark.parametrize(
    "src",
    [
        f"https://www.youtube-nocookie.com/embed/{YT}",
        "https://player.vimeo.com/video/76979871",
        "https://player.vimeo.com/video/76979871?h=8272103f6e",
    ],
)
def test_the_scan_accepts_the_two_players(src):
    assert rules(f'<iframe src="{src}"></iframe>') == set()


@pytest.mark.parametrize(
    "src",
    [
        "https://player.vimeo.com/",
        "https://player.vimeo.com/video/",
        "https://player.vimeo.com/video/abc",
        "https://player.vimeo.com/video/1/../../x",
        "http://player.vimeo.com/video/1",
        "https://player.vimeo.com.evil.test/video/1",
        "https://vimeo.com/1",
        "https://www.youtube-nocookie.com/",
        "https://www.youtube-nocookie.com/redirect?q=x",
        "https://www.youtube-nocookie.com/embed/a/b",
    ],
)
def test_the_scan_refuses_everything_else_on_those_hosts(src):
    assert "external-iframe" in rules(f'<iframe src="{src}"></iframe>')


# -- where the model's answer is read -------------------------------------------------------------


def test_a_first_build_gets_players():
    text = "\n".join(
        [
            "@@meta",
            '{"title": "T", "description": "D", "lang": "en"}',
            "@@header id=site-header",
            marker(f"https://youtu.be/{YT}"),
            '@@page path=/ title="Home" description="D"',
            "@@section id=hero",
            marker("https://vimeo.com/1234"),
            "@@footer id=site-footer",
            marker("https://cdn.example.test/a.mp4"),
            "@@end",
        ]
    )
    doc, problems = assemble_bundle(parse_directives(text).blocks)
    assert problems == []
    assert YT_PLAYER in doc["layout"]["header"]["html"]
    assert "player.vimeo.com/video/1234" in doc["pages"][0]["sections"][0]["html"]
    assert ">Watch video</a>" in doc["layout"]["footer"]["html"]


def test_every_edit_block_that_carries_markup_gets_players():
    link = marker(f"https://youtu.be/{YT}")
    text = edit_answer(
        "@@replace id=a",
        link,
        "@@add_after after=a id=b",
        link,
        "@@add_page path=/watch title=Watch",
        "@@section id=c",
        link,
        "@@header",
        link,
        "@@footer",
        link,
    )
    ops, problems = ops_from_blocks(parse_directives(text).blocks)
    assert problems == []
    written = [
        ops[0]["html"],
        ops[1]["html"],
        ops[2]["page"]["sections"][0]["html"],
        ops[3]["header"]["html"],
        ops[4]["footer"]["html"],
    ]
    assert all(YT_PLAYER in html for html in written)


# -- a video the owner never gave -------------------------------------------------------------------


def claims(html: str, said: str) -> list[tuple[str, str]]:
    bundle = corpus("portfolio-developer")
    section = bundle.pages[0].sections[0]
    changed = section.model_copy(update={"html": html})
    page = bundle.pages[0].model_copy(update={"sections": [changed]})
    bundle = bundle.model_copy(update={"pages": [page]})
    found = find_ungrounded_claims(bundle, brief(said))
    return [(c.kind, c.text) for c in found if c.kind == "video"]


@pytest.mark.parametrize(
    "written, said",
    [
        (f"https://youtu.be/{YT}", f"add this video https://youtu.be/{YT} to the home page"),
        (f"https://youtu.be/{YT}", f"my video: https://www.youtube.com/watch?v={YT}"),
        ("https://vimeo.com/76979871", "put https://vimeo.com/76979871 on the site"),
        ("https://www.tiktok.com/@a/video/1", "show tiktok.com/@a/video/1 please"),
    ],
)
def test_a_video_the_owner_pasted_is_grounded(written, said):
    assert claims(expand_videos(marker(written)), said) == []


@pytest.mark.parametrize(
    "html",
    [
        marker(f"https://youtu.be/{YT}"),
        f'<iframe src="https://www.youtube-nocookie.com/embed/{YT}"></iframe>',
        marker("https://www.tiktok.com/@someone/video/9"),
        marker("VIDEO_URL"),
    ],
)
def test_a_video_nobody_gave_is_refused(html):
    assert len(claims(expand_videos(html), "add a video section")) == 1


def test_the_guide_tells_a_build_and_an_edit_how_to_add_a_video():
    assert "data-luran-video" in build_system_prompt()
    assert "data-luran-video" in edit_system_prompt()


# -- the check cannot be walked around ----------------------------------------------------------------

STRANGER = "xxxxxxxxxxx"
EMBED = "https://www.youtube-nocookie.com/embed/"
MINE = f"add this video https://youtu.be/{YT}"


@pytest.mark.parametrize(
    "html",
    [
        f'<iframe src="{EMBED}{STRANGER}" src="{EMBED}{YT}"></iframe>',
        f'<div data-luran-video="https://youtu.be/{STRANGER}" data-luran-video="https://youtu.be/{YT}"></div>',
        f'<!--><iframe src="{EMBED}{STRANGER}"></iframe>-->',
        f'<iframe src="{EMBED}x?listType=playlist&list=PL123"></iframe>',
    ],
)
def test_a_strangers_video_is_claimed_however_it_is_written(html):
    assert len(claims(html, MINE)) == 1
    assert len(claims(expand_videos(html), MINE)) == 1


@pytest.mark.parametrize(
    "html",
    [
        f'<iframe src="{EMBED}{STRANGER}" src="{EMBED}{YT}"></iframe>',
        f'<div data-luran-video="https://youtu.be/{STRANGER}" data-luran-video="https://youtu.be/{YT}"></div>',
    ],
)
def test_the_first_of_a_doubled_attribute_is_the_one_played(html):
    out = expand_videos(html)
    assert f'src="{EMBED}{STRANGER}"' in out and f'src="{EMBED}{YT}"' not in out


@pytest.mark.parametrize(
    "written, said",
    [
        ("https://vimeo.com/12345", "call me on 08012345678"),
        (f"https://youtu.be/{YT.lower()}", MINE),
        ("https://www.tiktok.com/@a/video/1", "show tiktok.com/@a/video/12 please"),
    ],
)
def test_part_of_something_the_owner_wrote_is_not_their_video(written, said):
    assert len(claims(expand_videos(marker(written)), said)) == 1


@pytest.mark.parametrize(
    "written, said",
    [
        (f"https://youtu.be/{YT}", f"my clip (https://youtu.be/{YT})."),
        (f"https://youtu.be/{YT}", f"[watch](https://www.youtube.com/watch?v={YT})"),
        ("https://vimeo.com/76979871", "the film:https://vimeo.com/76979871, thanks"),
        ("https://example.com/clip?a=1&amp;b=2", "add https://example.com/clip?a=1&b=2"),
    ],
)
def test_a_link_inside_the_owners_sentence_is_found(written, said):
    assert claims(expand_videos(marker(written)), said) == []


def test_a_map_is_not_taken_for_a_video():
    assert claims('<iframe src="https://www.google.com/maps/embed?pb=1"></iframe>', MINE) == []


@pytest.mark.parametrize(
    "src",
    [
        f"{EMBED}x",
        f"{EMBED}{YT}x",
        f"{EMBED}{YT}?list=PL123",
        f"{EMBED}videoseries",
        f"{EMBED}videoseries?list=PL123",
        f"{EMBED}live_stream?channel=UC123",
        "https://player.vimeo.com/video/76979871?h=zz",
        f"{EMBED}{YT}?rel=0&list=PL123",
        f"{EMBED}{YT}?rel=0&playlist={YT}",
        f"{EMBED}{YT}?origin=https://evil.test",
    ],
)
def test_the_scan_refuses_a_player_that_can_show_something_else(src):
    assert rules(f'<iframe src="{src}"></iframe>') == {"external-iframe"}


def test_an_unlisted_vimeo_player_keeps_its_hash():
    assert (
        rules('<iframe src="https://player.vimeo.com/video/76979871?h=8272103f6e"></iframe>')
        == set()
    )


@pytest.mark.parametrize(
    "link",
    [
        "https://www.youtube.com/embed/videoseries?list=PL123",
        "https://www.youtube.com/playlist?list=PL123",
        "https://www.youtube.com/embed/live_stream?channel=UC123",
    ],
)
def test_a_playlist_link_becomes_a_button(link):
    out = expand_videos(marker(link))
    assert ">Watch video</a>" in out and "<iframe" not in out
    assert rules(out) == set()


# -- it cannot be made slow ---------------------------------------------------------------------------


def _seconds_to_expand(markup: str) -> float:
    """CPU time, best of 5, garbage collector off: a busy runner or a collection of the whole
    suite's heap then does not count against the code."""
    taken = []
    gc.disable()
    try:
        for _ in range(5):
            started = time.process_time()
            expand_videos(markup)
            taken.append(time.process_time() - started)
    finally:
        gc.enable()
    return min(taken)


# Each builds its markup from a number of quarters: 4 is the largest section.
@pytest.mark.parametrize(
    "markup",
    [
        lambda n: "<b>" * (3_250 * n) + f'<iframe src="{EMBED}{YT}"></iframe>',
        lambda n: "<b>" * (1_500 * n) + "</x>" * (1_250 * n) + marker(f"https://youtu.be/{YT}"),
        lambda n: marker(f"https://youtu.be/{YT}") * (150 * n),
        lambda n: f'<iframe src="{EMBED}{YT}"></iframe>' * (125 * n),
    ],
    ids=["unclosed-tags", "stray-end-tags", "many-markers", "many-iframes"],
)
def test_expanding_stays_fast_on_the_largest_section(markup):
    quarter, full = _seconds_to_expand(markup(1)), _seconds_to_expand(markup(4))
    assert full < 10 * quarter  # four times the input: linear work is 4x, quadratic 16x
    assert full < 5.0  # about 0.1 s when measured; only catches a gross slowdown


def test_markup_far_over_the_size_limit_is_left_for_the_scan_to_refuse():
    markup = marker(f"https://youtu.be/{YT}") + "a" * 100_000
    assert expand_videos(markup) == markup


# A page saved before the player rules were tightened keeps its harmless player settings.
@pytest.mark.parametrize(
    "src",
    [
        f"{EMBED}{YT}?rel=0",
        f"{EMBED}{YT}?rel=0&amp;start=30&amp;autoplay=1",
        f"{EMBED}{YT}?si=Ab_12-cd&amp;controls=0&amp;modestbranding=1&amp;playsinline=1",
        "https://player.vimeo.com/video/76979871?h=8272103f6e&amp;title=0&amp;byline=0",
        "https://player.vimeo.com/video/76979871?dnt=1",
    ],
)
def test_the_scan_accepts_harmless_player_settings(src):
    assert rules(f'<iframe src="{src}"></iframe>') == set()
