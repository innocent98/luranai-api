"""CSS rules: @import, external url(), data: urls, legacy script hooks. Each hostile case has a twin."""

import pytest

from app.site_builder.bundle.css_rules import scan_css


def rules(css: str) -> set[str]:
    return {rule for rule, _ in scan_css(css)}


@pytest.mark.parametrize(
    "css",
    [
        "@import 'https://evil.test/a.css';",
        '@import url("/local.css");',
        "@IMPORT url(a.css);",
        "@\\69mport 'a.css';",
        "/* hi */ @import 'a.css';",
        "a{} @media print { @import 'a.css'; }",
    ],
)
def test_import_is_refused_in_every_spelling(css):
    assert "css-import" in rules(css)


@pytest.mark.parametrize(
    "css",
    [
        "a{background:url(https://evil.test/x.png)}",
        "a{background:url('https://evil.test/x.png')}",
        'a{background:url( "//evil.test/x.png" )}',
        "a{background:u\\72l(https://evil.test/x.png)}",
        "a{background:URL(https://evil.test/x.png)}",
        "a{background:url(http://res.cloudinary.com/x.png)}",  # cloudinary only over https
        'a{background:url("https://evil.test\\\\@res.cloudinary.com/x.png")}',
        'a{background:image-set("https://evil.test/x.png" 1x)}',
        'a{background:-webkit-image-set("https://evil.test/x.png" 1x)}',
        "@font-face{font-family:x;src:url(https://evil.test/f.woff2)}",
        "a{cursor:url(https://evil.test/c.cur),auto}",
    ],
)
def test_external_urls_are_refused(css):
    assert rules(css) == {"css-url-external"}


@pytest.mark.parametrize(
    "css",
    [
        "a{background:url(/img/a.png)}",
        "a{background:url('a.png')}",
        "a{background:url(#grad)}",
        "a{background:url(https://res.cloudinary.com/demo/image/upload/a.png)}",
        "@font-face{font-family:x;src:url(https://fonts.gstatic.com/s/x/y.woff2)}",
        'a{background:image-set("/a.png" 1x, "/a2.png" 2x)}',
        "a{content:'url(https://evil.test)'}",  # text in a string, not a url
        "/* url(https://evil.test/x.png) */ a{color:red}",  # a comment
        "a{background:url(data:image/png;base64,AAAA)}",
    ],
)
def test_clean_twins_pass(css):
    assert rules(css) == set()


def test_data_urls():
    assert rules("a{background:url(data:text/html,<b>x</b>)}") == {"data-url"}
    assert rules("a{background:url(data:application/javascript,alert(1))}") == {"data-url"}
    big = "A" * (20 * 1024)
    assert rules(f"a{{background:url(data:image/png;base64,{big})}}") == {"data-url"}
    assert rules("a{background:url(blob:https://x.test/1)}") == {"data-url"}


def test_javascript_urls_and_unknown_schemes():
    assert rules("a{background:url(javascript:alert(1))}") == {"javascript-url"}
    assert rules("a{background:url(ftp://x.test/a.png)}") == {"unsafe-url-scheme"}


def test_legacy_script_hooks():
    assert rules("a{width:expression(alert(1))}") == {"css-legacy-script"}
    assert rules("a{-moz-binding:none}") == {"css-legacy-script"}
    assert rules("a{behavior:none}") == {"css-legacy-script"}
    assert rules("a{width:calc(1px + 2px);color:red}") == set()


def test_string_with_escaped_quote_does_not_end_early():
    css = 'a::before{content:"\\"";background:url(https://evil.test/x.png)}'
    assert rules(css) == {"css-url-external"}


def test_unterminated_comment_hides_nothing_before_it():
    assert "css-import" in rules("@import 'a.css'; /* never closed")


def test_style_attribute_declarations_use_the_same_scanner():
    assert rules("background:url(https://evil.test/x.png)") == {"css-url-external"}
