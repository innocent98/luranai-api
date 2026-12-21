"""URL classification shared by the HTML and CSS rules: what a browser would load or run."""

import pytest

from app.site_builder.bundle.urls import parse_url


@pytest.mark.parametrize(
    "raw,kind,scheme",
    [
        ("/about", "relative", ""),
        ("about.html", "relative", ""),
        ("#top", "relative", ""),
        ("?q=1", "relative", ""),
        ("//evil.test/x", "protocol_relative", ""),
        ("\\\\evil.test/x", "protocol_relative", ""),
        ("https://res.cloudinary.com/x.png", "absolute", "https"),
        ("  JaVaScRiPt:alert(1)", "scheme", "javascript"),
        ("java\tscri\npt:alert(1)", "scheme", "javascript"),
        ("\x01 javascript:alert(1)", "scheme", "javascript"),
        ("mailto:a@b.co", "scheme", "mailto"),
        ("data:text/html,<b>", "scheme", "data"),
    ],
)
def test_parse_kinds(raw, kind, scheme):
    info = parse_url(raw)
    assert (info.kind, info.scheme) == (kind, scheme)


@pytest.mark.parametrize(
    "raw,host",
    [
        ("https://res.cloudinary.com/a.png", "res.cloudinary.com"),
        ("https://res.cloudinary.com@evil.test/a.png", "evil.test"),
        ("https://evil.test\\@res.cloudinary.com/a.png", "evil.test"),
        ("//Evil.Test:8080/x", "evil.test"),
        ("http://EXAMPLE.com", "example.com"),
    ],
)
def test_host_extraction_is_not_fooled_by_userinfo_or_backslashes(raw, host):
    assert parse_url(raw).host == host
