"""Scan the bundle's one script: a real JavaScript parser and a small allowed subset.

The script is parsed with tree-sitter (`tree-sitter` + `tree-sitter-javascript`, pinned) and the
syntax tree is checked, so there is no guessing whether a `/` starts a regex or divides, no comment
lexer to confuse, and no pattern that a spelling trick (`\\u006f`, `'op'+'en'`, an alias, `?.()`,
`(0, open)()`) can slip past. The tree is read iteratively (no recursion limit), the parse has a
time limit and the walk a node budget, so no input makes the scan slow (`scan-budget`).

A script the parser cannot read cleanly (`root_node.has_error`: tree-sitter recovers from errors,
we never guess at what it recovered to) is refused as `js-unparseable`.

This is still not a sandbox. The real enforcement at serve time is the renderer's CSP
(`script-src 'self'` without `unsafe-eval`, `connect-src 'self'`, `form-action 'self'`). The scan
keeps a customer script to what a small site needs, and refuses the rest with a message the model
can act on in its one repair turn.

What a site script may do (everything else that follows is refused, `js-forbidden`):
  - read and change the page: `querySelector*`, `classList`, `textContent`, `dataset`, `hidden`,
    `style.<property>`, `append`/`appendChild`/`remove`, `getAttribute`, `addEventListener`, timers,
    `IntersectionObserver`, scrolling, `fetch('/_luran/…')` and `import('/_luran/…')` of one
    complete literal path, and `luran-cart` in `localStorage`/`sessionStorage`;
  - `setAttribute`/`toggleAttribute` for `class`, `id`, `role`, `title`, `alt`, `hidden`,
    `tabindex`, `aria-*` and `data-*` (a literal name), `createElement` of any tag but the
    form, frame, script, link, meta, base, object and embed families.

What it may not do, wherever the word appears (as a variable, a property, a quoted key, an alias):
  - navigate or open: `open`, `location`, `navigation`, `top`/`parent`/`opener`/`frames` (as
    names), `click`, `submit`, `requestSubmit`, `forms`, `dispatchEvent`; write `href`, `src`,
    `action`, `type`, `name`, `style`, `host`, ... on anything;
  - run or build code: `eval`, `Function`, `constructor` (but for a class's own), `globalThis`,
    `Reflect`, `defineProperty`, `prototype`, `import`/`export` statements, `with`, `Worker`;
  - build markup: `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `DOMParser`,
    `createContextualFragment`, `srcdoc`, `document.write`, `contentEditable`, `designMode`,
    `style.webkitTextSecurity`, `createElementNS`, attribute nodes;
  - ask for full screen, under any vendor's spelling (`requestFullscreen` and the like);
  - reach the network or storage except as above: `XMLHttpRequest`, `WebSocket`, `EventSource`,
    `sendBeacon`, `postMessage`, `indexedDB`, `caches`, `document.cookie`;
  - spell a name at run time: `x[k]` is allowed only when `k` is a number, a plain word that is
    not on these lists, or a variable that only ever holds such values (a `+` that joins pieces of
    text is never accepted);
  - `<!--` and `-->` anywhere in the script (HTML comment tokens are read differently by a
    browser's HTML and script parsers), `</script`, and bidirectional control characters.

`crypto-miner` is a signature list over the script, the stylesheet and the markup.
"""

from __future__ import annotations

import re
import time
import warnings
from urllib.parse import unquote

import tree_sitter_javascript as tsjs
from tree_sitter import Language, Node, Parser

from app.site_builder.bundle.css_rules import BIDI_CONTROLS

_LANGUAGE = Language(tsjs.language())

PARSE_SECONDS = 1.0
_MAX_NODES = 400_000
_CHECK_EVERY = 1024
_MAX_EXPR_DEPTH = 200


class ScanBudgetExceeded(Exception):
    """The script costs more than the scan will spend on it."""


# --- what is refused ------------------------------------------------------------------------------

_NAV = "it can send the visitor, or what they typed, to another page"
_CODE = "it can run or build code the scan cannot read"
_NET = "the only network access is fetch('/_luran/…'); other requests and storage are not allowed"
_MARKUP = "it can build markup, forms or fields the scan never saw"
_DISGUISE = "it can disguise a field or reach another window or document"

# name -> why. Refused wherever it appears: variable, property, shorthand key, quoted key.
_DENY: dict[str, str] = {
    **dict.fromkeys(
        (
            "open",
            "location",
            "navigation",
            "click",
            "submit",
            "requestSubmit",
            "forms",
            "formAction",
            "dispatchEvent",
        ),
        _NAV,
    ),
    **dict.fromkeys(
        (
            "eval",
            "Function",
            "globalThis",
            "Reflect",
            "defineProperty",
            "defineProperties",
            "setPrototypeOf",
            "__proto__",
            "prototype",
            "WebAssembly",
            "importScripts",
            "Worker",
            "SharedWorker",
            "serviceWorker",
            "execScript",
            "getOwnPropertyDescriptor",
            "getOwnPropertyDescriptors",
            "getOwnPropertyNames",
            "getOwnPropertySymbols",
            "getPrototypeOf",
            "__lookupGetter__",
            "__lookupSetter__",
            "__defineGetter__",
            "__defineSetter__",
        ),
        _CODE,
    ),
    **dict.fromkeys(
        (
            "XMLHttpRequest",
            "WebSocket",
            "EventSource",
            "sendBeacon",
            "postMessage",
            "indexedDB",
            "caches",
            "cookie",
            "cookieStore",
            "Audio",
            "RTCPeerConnection",
            "WebTransport",
            "fetchLater",
            "FontFace",
            "paintWorklet",
            "animationWorklet",
            "layoutWorklet",
            "addModule",
            "registerProperty",
        ),
        _NET,
    ),
    **dict.fromkeys(
        (
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "DOMParser",
            "createContextualFragment",
            "setHTMLUnsafe",
            "parseHTMLUnsafe",
            "srcdoc",
            "write",
            "writeln",
            "execCommand",
            "designMode",
            "contentEditable",
            "createElementNS",
            "setAttributeNS",
            "setAttributeNode",
            "setAttributeNodeNS",
            "createAttribute",
            "createAttributeNS",
            "getAttributeNode",
            "getAttributeNodeNS",
            "attributes",
            "attributeStyleMap",
            "styleMap",
            "adoptedStyleSheets",
            "styleSheets",
            "CSSStyleSheet",
            "insertRule",
            "addRule",
            "appendRule",
            "replaceSync",
            "sheet",
            "cssRules",
            "animate",
            "KeyframeEffect",
            "setKeyframes",
            "setHTML",
            "parseHTML",
            "Sanitizer",
            "onkeypress",
            "onbeforeinput",
            "ontextinput",
        ),
        _MARKUP,
    ),
    **dict.fromkeys(
        (  # a page that can go full screen can pass itself off as another site's sign-in screen
            "requestFullscreen",
            "requestFullScreen",
            "webkitRequestFullscreen",
            "webkitRequestFullScreen",
            "webkitEnterFullscreen",
            "webkitEnterFullScreen",
            "mozRequestFullScreen",
            "msRequestFullscreen",
        ),
        _DISGUISE,
    ),
    **dict.fromkeys(
        (
            "webkitTextSecurity",
            "textSecurity",
            "cssText",
            "defaultView",
            "contentWindow",
            "contentDocument",
            "credentials",
            "PasswordCredential",
        ),
        _DISGUISE,
    ),
}
# Names refused only as a bare variable: as a property (`rect.top`, `{top: 0}`) they are ordinary.
_BARE_DENY = frozenset({"top", "parent", "opener", "frames"})
# Allowed only in one checked form (see `_Walk.call`): the form approves the node, anything else
# that spells the name is refused.
_RESTRICTED: dict[str, str] = {
    "setAttribute": "setAttribute() may only set class, id, role, title, alt, hidden, tabindex, "
    "aria-* or data-*, and its name must be a literal",
    "toggleAttribute": "toggleAttribute() may only toggle class, id, role, title, alt, hidden, "
    "tabindex, aria-* or data-*, and its name must be a literal",
    "createElement": "createElement() needs a literal tag, and not an input, form, frame, script, "
    "link, meta, base, object, embed or style element",
    "setProperty": "style.setProperty() needs a literal layout or colour property name (not a --custom "
    "one, background, cursor, content, mask, filter...)",
    "assign": "assign() is only allowed as Object.assign({...}, ...) onto an object literal",
    "fetch": "fetch() may only GET a complete literal path that starts with /_luran/data/ (no "
    "+ or ${}, no second argument): form posts are made by the form part, not by a script",
    "pushState": "history.pushState() may only be given no address or a literal one like '#tab-2'",
    "replaceState": "history.replaceState() may only be given no address or a literal one like "
    "'#tab-2'",
}
_STORAGE = frozenset({"localStorage", "sessionStorage"})
_STORAGE_MESSAGE = "browser storage may only be used with the key 'luran-cart'"
# Properties that may not be written on anything (`a.href = …`, `[a.href] = …`, `a['href'] = …`).
_WRITE_DENY = frozenset(
    {
        "href",
        "src",
        "srcset",
        "action",
        "ping",
        "poster",
        "type",
        "name",
        "autocomplete",
        "style",
        "host",
        "hostname",
        "protocol",
        "port",
        "pathname",
        "search",
        "hash",
        "origin",
        "httpEquiv",
        # data can leave through a link the HTML rules allow, and a field can be relabelled as a card
        "username",
        "password",
        "referrerPolicy",
        "rel",
        "placeholder",
        "ariaLabel",
        "ariaPlaceholder",
        "ariaDescription",
        "ariaRoleDescription",
        "ariaValueText",
    }
)
# Keys a keyboard handler may compare with: moving, closing and acting, never a character that is typed.
_CONTROL_KEYS = frozenset(
    {"ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Escape", "Esc", "Tab", "Enter", "Home"}
    | {"End", "PageUp", "PageDown", " ", "Space", "Spacebar", "Backspace", "Delete", "Left"}
    | {"Right", "Up", "Down", "Shift", "Control", "Alt", "Meta"}
)
_CONTROL_KEY_CODES = frozenset({8, 9, 13, 16, 17, 18, 27, 32, 33, 34, 35, 36, 37, 38, 39, 40, 46})
# The keys of a keyboard event: reading them is how a div that shows dots captures a card number, so
# they are only ever compared with a literal (`e.key === 'ArrowRight'`).
_KEYSTROKE = frozenset({"key", "code", "keyCode", "charCode", "which", "keyIdentifier"})
_KEYSTROKE_MESSAGE = (
    "a key of a keyboard event may only be compared with a control key (e.key === 'ArrowRight', "
    "'Escape', 'Tab', 'Enter', ' ', Home, End, PageUp, PageDown): reading it any other way, or "
    "comparing it with a character, can capture what is typed"
)
_CAPTURE_EVENTS = frozenset({"keypress", "beforeinput", "textinput"})
# Builtins the key analysis trusts to return a number. A script may not assign them, declare a name
# like them (a declared name shadows the builtin and is then judged like any other variable), or
# write them as a property (`window.Math = ...`).
_TRUSTED = frozenset({"Math", "Number", "parseInt", "parseFloat", "NaN", "Infinity"})
_STYLE = "a style property can load a file; only layout and colour properties are allowed"
# `x.style.<property>` writes and `setProperty('<name>')`: layout, colour and motion, nothing that
# accepts a url() (background, mask, border-image, list-style, cursor, content, filter, clip-path).
_STYLE_OK = frozenset(
    {
        "display", "visibility", "opacity", "transform", "transform-origin", "transition",
        "transition-delay", "transition-duration", "transition-property", "animation",
        "animation-delay", "animation-duration", "animation-name", "animation-play-state",
        "width", "height", "min-width", "min-height", "max-width", "max-height", "top", "right",
        "bottom", "left", "inset", "margin", "margin-top", "margin-right", "margin-bottom",
        "margin-left", "padding", "padding-top", "padding-right", "padding-bottom",
        "padding-left", "color", "background-color", "border", "border-top", "border-right",
        "border-bottom", "border-left", "border-color", "border-width", "border-style",
        "border-radius", "outline", "font-size", "font-weight", "font-style", "line-height",
        "letter-spacing", "text-align", "text-decoration", "text-transform", "white-space",
        "vertical-align", "z-index", "overflow", "overflow-x", "overflow-y", "flex",
        "flex-grow", "flex-shrink", "flex-basis", "flex-direction", "flex-wrap", "gap",
        "row-gap", "column-gap", "grid-template-columns", "grid-template-rows", "grid-column",
        "grid-row", "justify-content", "align-items", "align-self", "order", "translate",
        "scale", "rotate", "pointer-events", "position", "object-fit", "object-position",
        "box-shadow", "will-change", "aspect-ratio", "scroll-behavior", "user-select",
    }
)  # fmt: skip
_BAD_TAGS = frozenset(
    {
        "input",
        "textarea",
        "select",
        "option",
        "optgroup",
        "form",
        "iframe",
        "frame",
        "frameset",
        "script",
        "link",
        "meta",
        "base",
        "object",
        "embed",
        "applet",
        "param",
        "style",
        "portal",
        "fencedframe",
        "svg",
        "math",
    }
)
_ATTRIBUTES = frozenset(
    {
        "class",
        "id",
        "role",
        "title",
        "alt",
        "hidden",
        "tabindex",
        "disabled",
        "lang",
        "width",
        "height",
        "loading",
        "open",
        "checked",
        "selected",
        "draggable",
    }
)
_NAME_NODES = frozenset(
    {
        "identifier",
        "property_identifier",
        "shorthand_property_identifier",
        "shorthand_property_identifier_pattern",
        "private_property_identifier",
    }
)
_NEVER = {
    "import_statement": "import",
    "export_statement": "export",
    "meta_property": "import.meta",
    "with_statement": "with",
}
_ARITHMETIC = frozenset({"-", "*", "/", "%", "**", "<<", ">>", ">>>", "&", "|", "^"})
_COMPARISON = frozenset({"==", "!=", "===", "!==", "<", ">", "<=", ">=", "instanceof", "in"})
_NUMBER_FUNCTIONS = frozenset({"Number", "parseInt", "parseFloat"})
_ALWAYS_NUMERIC_ASSIGN = frozenset(
    {"-=", "*=", "/=", "%=", "**=", "<<=", ">>=", ">>>=", "&=", "|=", "^="}
)
# not `undefined`: the parser reads the word as a literal even where a script has shadowed it
_SAFE_LITERALS = frozenset({"number", "true", "false", "null"})
_PLAIN_VALUES = frozenset({"NaN", "Infinity"})

_ESCAPE = re.compile(
    r"\\(?:u\{([0-9a-fA-F]+)\}|u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|([0-7]{1,3})"
    r"|(\r\n|\n|\r|\u2028|\u2029)|(.))",
    re.DOTALL,
)
_SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v"}
_HTML_TOKENS = re.compile(r"<!--|-->|</script", re.IGNORECASE)


def _unescape(raw: str) -> str:
    def one(m: re.Match[str]) -> str:
        braced, four, two, octal, newline, other = m.groups()
        if braced or four or two:
            return chr(int(braced or four or two, 16))
        if octal:
            return chr(int(octal, 8))
        if newline:
            return ""
        return _SIMPLE_ESCAPES.get(other, other)

    return _ESCAPE.sub(one, raw)


def _text(node: Node) -> str:
    return (node.text or b"").decode("utf-8", "replace")


def _literal(node: Node | None) -> str | None:
    """The value of a plain string, or of a template without `${}`; None for anything else."""
    if node is None:
        return None
    if node.type == "template_string":
        if any(child.type == "template_substitution" for child in node.children):
            return None
    elif node.type != "string":
        return None
    try:
        return _unescape(_text(node)[1:-1])
    except (ValueError, OverflowError):
        return None


def _safe_luran_path(path: str) -> bool:
    if not path.startswith("/_luran/"):
        return False
    decoded = path
    for _ in range(3):  # %252e and friends
        decoded = unquote(decoded)
    return ".." not in decoded and "\\" not in decoded and ".." not in path.lower()


# The aria attributes a script may set: plain states. Every other aria name (labels, descriptions,
# braille variants, whatever the next spec adds) could relabel a field, so a list of the allowed ones
# stays shorter and safer than a list of the refused.
_ARIA_STATES = frozenset(
    {"hidden", "expanded", "controls", "current", "selected", "pressed", "checked", "disabled"}
    | {"live", "busy", "haspopup", "modal", "atomic", "orientation", "level", "posinset", "setsize"}
    | {"valuenow", "valuemin", "valuemax"}
)
_ARIA_PROPERTIES = frozenset("aria" + word[0].upper() + word[1:] for word in _ARIA_STATES) | {
    "ariaHasPopup",
    "ariaValueNow",
    "ariaValueMin",
    "ariaValueMax",
    "ariaPosInSet",
    "ariaSetSize",
}


def _attribute_allowed(name: str) -> bool:
    lowered = name.lower()
    if lowered.startswith("aria-"):
        return lowered[5:] in _ARIA_STATES or lowered == "aria-posinset"
    return lowered in _ATTRIBUTES or lowered.startswith("data-") and len(lowered) > 5


def _write_denied(name: str) -> bool:
    """A property that may not be assigned: the named ones, and any `aria*` that is not a plain state."""
    return name in _WRITE_DENY or (name.startswith("aria") and name not in _ARIA_PROPERTIES)


def _safe_history_url(value: str | None) -> bool:
    """A literal address for history.pushState/replaceState that stays on this site."""
    if value is None:
        return False
    if value == "":
        return True
    return value[0] in "#?/" and not value.startswith(("//", "/\\")) and "\\" not in value


def _style_property_ok(name: str) -> bool:
    """A style property a script may set: one on the allowlist. A `--custom` property is never set
    from script (state goes through classes and data-attributes), so it is not on the list."""
    hyphenated = re.sub(r"[A-Z]", lambda m: "-" + m.group(0).lower(), name)
    if hyphenated.startswith("webkit-"):
        hyphenated = "-" + hyphenated
    return hyphenated in _STYLE_OK


def _refused_key(name: str) -> bool:
    """A quoted name that would bypass a rule if it were written as an identifier."""
    return (
        name in _DENY
        or name in _RESTRICTED
        or name in _STORAGE
        or name in ("constructor", "style", "Math", "Object")
        or name in _KEYSTROKE
        or name in _BARE_DENY
    )


# --- the walk -------------------------------------------------------------------------------------

_FUNCTION_SCOPES = frozenset(
    {
        "function_declaration",
        "function_expression",
        "generator_function",
        "generator_function_declaration",
        "arrow_function",
        "method_definition",
        "class_static_block",
    }
)
_BLOCK_SCOPES = frozenset(
    {
        "statement_block",
        "for_statement",
        "for_in_statement",
        "switch_body",
        "catch_clause",
        "class_declaration",
        "class",
    }
)
_SCOPES = _FUNCTION_SCOPES | _BLOCK_SCOPES
_PATTERNS = frozenset(
    {
        "parenthesized_expression",
        "array_pattern",
        "object_pattern",
        "rest_pattern",
        "spread_element",
    }
)
_KEY_MESSAGE = (
    "computed property access needs a key that is a number or a plain word, or a let/const/"
    "function-local variable that only ever holds one (x[k] can spell any name at run time)"
)


class _Binding:
    """One declared name in one scope, with every value the script can give it."""

    __slots__ = ("tainted", "values")

    def __init__(self, tainted: bool) -> None:
        self.tainted = tainted  # a parameter, loop or catch variable, a function, a global var
        self.values: list[tuple[str, object, object]] = []  # (kind, payload, scope chain)


class _Walk:
    """One pass over the syntax tree. Declarations, writes and keys are collected as the walk goes
    and judged after it, with scope resolution: a key is fine if the variable it names (resolved
    through the scopes around the key, never by name alone) only ever holds a number or a word."""

    def __init__(self, deadline: float | None) -> None:
        self.deadline = deadline
        self.found: dict[tuple[str, str], None] = {}
        self.approved: set[int] = set()
        self.compared: set[int] = set()  # key reads that are compared with a literal
        self.jsx = False
        self.nodes = 0
        self.kinds: dict[int, str] = {}  # scope node id -> program | function | block
        self.declared: dict[tuple[int, str], _Binding] = {}
        self.writes: list[tuple[str, object, str, object]] = []  # name, chain, kind, payload
        self.taints: list[tuple[str, object]] = []  # name, chain
        self.written_subscripts: dict[int, bool] = {}  # subscript node id -> is on `.style`
        self.keys: list[tuple[Node, bool, object, bool]] = []  # key, written, chain, on style
        self.overwritten: set[str] = set()  # trusted globals the script assigns

    def add(self, message: str) -> None:
        self.found[("js-forbidden", message)] = None

    # -- traversal

    def run(self, root: Node) -> None:
        cursor = root.walk()
        stack: list[Node] = []
        chain: object = (root.id, None)
        saved: list[object] = []
        self.kinds[root.id] = "program"
        while True:
            node = cursor.node
            assert node is not None
            self.nodes += 1
            if self.nodes > _MAX_NODES or (
                self.nodes % _CHECK_EVERY == 0
                and self.deadline is not None
                and time.monotonic() > self.deadline
            ):
                raise ScanBudgetExceeded
            self.visit(
                node,
                cursor.field_name,
                stack[-1] if stack else None,
                stack[-2] if len(stack) > 1 else None,
                chain,
            )
            if cursor.goto_first_child():
                stack.append(node)
                if node.type in _SCOPES and node.id != root.id:
                    saved.append(chain)
                    chain = (node.id, chain)
                    self.kinds[node.id] = "function" if node.type in _FUNCTION_SCOPES else "block"
                continue
            while not cursor.goto_next_sibling():
                if not cursor.goto_parent():
                    self.judge()
                    return
                done = stack.pop()
                if done.type in _SCOPES and done.id != root.id:
                    chain = saved.pop()

    def visit(
        self,
        node: Node,
        field: str | None,
        parent: Node | None,
        grand: Node | None,
        chain: object,
    ) -> None:
        kind = node.type
        if kind in _NAME_NODES:
            self.name(node, kind, field, parent, grand)
        elif kind == "call_expression":
            self.call(node, chain)
        elif kind == "subscript_expression":
            index = node.child_by_field_name("index")
            if index is not None:
                written = node.id in self.written_subscripts
                self.keys.append(
                    (index, written, chain, self.written_subscripts.get(node.id, False))
                )
        elif kind == "computed_property_name":
            if node.named_children:
                self.keys.append((node.named_children[0], False, chain, False))
        elif kind == "pair_pattern":
            self.quoted_pattern_key(node)
        elif kind == "binary_expression":
            self.comparison(node)
        elif kind == "switch_statement":
            self.switch_on(node)
        elif kind == "assignment_expression":
            self.assignment(node, chain)
        elif kind == "augmented_assignment_expression":
            self.augmented(node, chain)
        elif kind == "update_expression":
            argument = node.child_by_field_name("argument")
            if argument is not None and argument.type != "identifier":
                self.pattern(argument, chain)
        elif kind == "for_in_statement":
            self.loop_head(node, chain)
        elif kind == "variable_declarator":
            self.declarator(node, parent, chain)
        elif kind == "formal_parameters":
            for child in node.named_children:
                self.declare_pattern(child, chain, 0, "param")
        elif kind == "arrow_function":
            single = node.child_by_field_name("parameter")
            if single is not None:
                self.declare_pattern(single, chain, node.id, "param")
        elif kind == "catch_clause":
            param = node.child_by_field_name("parameter")
            if param is not None:
                self.declare_pattern(param, chain, node.id, "param")
        elif kind in (
            "function_declaration",
            "generator_function_declaration",
            "class_declaration",
        ):
            self.declare_named(node, chain, outer=True)
        elif kind in ("function_expression", "generator_function", "class"):
            self.declare_named(node, chain, outer=False)
        elif kind in _NEVER:
            self.add(f"'{_NEVER[kind]}' is not allowed in a site script (it loads or scopes code)")
        elif kind.startswith("jsx_"):
            self.jsx = True

    # -- names

    def name(
        self, node: Node, kind: str, field: str | None, parent: Node | None, grand: Node | None
    ) -> None:
        text = _text(node)
        if "\\" in text:
            self.add("a \\u escape in a name can spell a word the scan looks for")
            return
        if kind == "identifier" and text in _BARE_DENY:
            self.add(f"'{text}' is not allowed in a site script ({_NAV})")
        elif text == "constructor":
            is_class_constructor = (
                kind == "property_identifier"
                and field == "name"
                and parent is not None
                and parent.type == "method_definition"
            )
            if not is_class_constructor:
                self.add(f"'constructor' is not allowed in a site script ({_CODE})")
        elif text in ("Object", "Math"):
            # only `Object.x` / `Math.x`: an alias (`const O = Object`, `const M = Math`) would hide
            # `O.entries(window)` or `M.floor = () => 'open'` from the checks that look for them
            as_object = (
                kind == "identifier"
                and parent is not None
                and parent.type == "member_expression"
                and field == "object"
            )
            if not as_object:
                self.add(f"'{text}' may only be used as {text}.<member> ({_CODE})")
        elif text == "style":
            self.style_name(node, kind, parent, grand)
        elif text in ("entries", "values") and kind == "property_identifier":
            owner = parent.child_by_field_name("object") if parent is not None else None
            if owner is not None and owner.type == "identifier" and _text(owner) == "Object":
                self.add(f"'Object.{text}' is not allowed in a site script ({_CODE})")
        elif text in _KEYSTROKE:
            self.keystroke(node, kind, field, parent)
        elif text in _DENY:
            self.add(f"'{text}' is not allowed in a site script ({_DENY[text]})")
        elif text in _RESTRICTED:
            if node.id not in self.approved:
                self.add(_RESTRICTED[text])
        elif text in _STORAGE and node.id not in self.approved:
            self.add(_STORAGE_MESSAGE)

    @staticmethod
    def _control_key(node: Node | None) -> bool:
        """A literal naming a key that moves, closes or acts, never one that types a character."""
        if node is None:
            return False
        if node.type == "number":
            try:
                return int(_text(node)) in _CONTROL_KEY_CODES
            except ValueError:
                return False
        if node.type in ("string", "template_string"):
            return _literal(node) in _CONTROL_KEYS
        return False

    def comparison(self, node: Node) -> None:
        """`e.key === 'ArrowRight'` (either side): the one way a key of a keyboard event is read."""
        operator = node.child_by_field_name("operator")
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        if operator is None or left is None or right is None:
            return
        if _text(operator) not in ("===", "!==", "==", "!="):
            return
        for member, other in ((left, right), (right, left)):
            if member.type == "member_expression" and self._control_key(other):
                prop = member.child_by_field_name("property")
                if prop is not None and _text(prop) in _KEYSTROKE:
                    self.compared.add(prop.id)

    def switch_on(self, node: Node) -> None:
        """`switch (e.key) { case 'ArrowLeft': ... }`: every case is a control key."""
        value = node.child_by_field_name("value")
        inner = value.named_children[0] if value is not None and value.named_children else None
        if inner is None or inner.type != "member_expression":
            return
        prop = inner.child_by_field_name("property")
        if prop is None or _text(prop) not in _KEYSTROKE:
            return
        body = node.child_by_field_name("body")
        cases = [
            c for c in (body.named_children if body is not None else []) if c.type == "switch_case"
        ]
        if all(self._control_key(c.child_by_field_name("value")) for c in cases):
            self.compared.add(prop.id)

    def keystroke(self, node: Node, kind: str, field: str | None, parent: Node | None) -> None:
        read = (
            kind == "property_identifier"
            and parent is not None
            and parent.type == "member_expression"
            and field == "property"
        )
        pattern = kind == "shorthand_property_identifier_pattern" or (
            kind == "property_identifier"
            and parent is not None
            and parent.type == "pair_pattern"
            and field == "key"
        )
        if (read and node.id not in self.compared) or pattern:
            self.add(_KEYSTROKE_MESSAGE)

    def quoted_pattern_key(self, node: Node) -> None:
        """`const { 'open': go } = window` reads a property by a quoted name: judge it like any
        other quoted key (`x['open']`)."""
        key = node.child_by_field_name("key")
        if key is None or key.type not in ("string", "template_string"):
            return
        name = _literal(key)
        if name is None or _refused_key(name):
            self.add(f"a quoted property name '{name or '...'}' bypasses a rule")

    def style_name(self, node: Node, kind: str, parent: Node | None, grand: Node | None) -> None:
        """An element's `style` is only used as `x.style.<property>`, `x.style[...]` or
        `x.style.setProperty()`: never taken as a value (`const s = el.style`, `{style} = el`),
        where the property allowlist could not see what is written to it. An ordinary key called
        style (`{style: 'currency'}` for Intl, a variable named style) is not an element's style."""
        if parent is None:
            return
        if kind == "shorthand_property_identifier_pattern" or parent.type == "pair_pattern":
            self.add(f"'style' may only be used as x.style.<property> ({_STYLE})")
            return
        if kind != "property_identifier" or parent.type != "member_expression":
            return
        owner = grand.child_by_field_name("object") if grand is not None else None
        used_as_object = (
            grand is not None
            and grand.type in ("member_expression", "subscript_expression")
            and owner is not None
            and owner.id == parent.id
        )
        if not used_as_object:
            self.add(f"'style' may only be used as x.style.<property> ({_STYLE})")

    # -- calls

    def call(self, node: Node, chain: object) -> None:
        function = node.child_by_field_name("function")
        arguments = node.child_by_field_name("arguments")
        if function is None:
            return
        listed = (
            arguments.named_children
            if arguments is not None and arguments.type == "arguments"
            else None
        )
        first = listed[0] if listed else None
        if function.type == "import":
            value = _literal(first)
            if value is None or not _safe_luran_path(value):
                self.add(
                    "import() may only load a complete literal path that starts with /_luran/ "
                    "(no + or ${})"
                )
        elif function.type == "identifier":
            name = _text(function)
            if name == "fetch":
                value = _literal(first)
                if (
                    listed is not None
                    and len(listed) == 1
                    and value is not None
                    and value.startswith("/_luran/data/")
                    and _safe_luran_path(value)
                ):
                    self.approved.add(function.id)
            elif name in ("setTimeout", "setInterval") and first is not None:
                if first.type in ("string", "template_string"):
                    self.add("a string passed to a timer is not allowed (it is run as code)")
        elif function.type == "member_expression":
            self.method(function, listed, first, chain)

    def method(
        self, function: Node, listed: list[Node] | None, first: Node | None, chain: object
    ) -> None:
        prop = function.child_by_field_name("property")
        obj = function.child_by_field_name("object")
        if prop is None or prop.type != "property_identifier" or listed is None:
            return
        name = _text(prop)
        value = _literal(first)
        if name in ("setAttribute", "toggleAttribute"):
            if value is not None and _attribute_allowed(value):
                self.approved.add(prop.id)
        elif name == "createElement":
            if value is not None and value.lower() not in _BAD_TAGS:
                self.approved.add(prop.id)
        elif name == "setProperty":
            if value is not None and _style_property_ok(value):
                self.approved.add(prop.id)
        elif name in ("pushState", "replaceState"):
            spread = any(item.type == "spread_element" for item in listed)
            if not spread and (len(listed) < 3 or _safe_history_url(_literal(listed[2]))):
                self.approved.add(prop.id)
        elif name == "addEventListener":
            if value is not None and value.lower() in _CAPTURE_EVENTS:
                self.add(f"a '{value}' listener can capture what is typed ({_KEYSTROKE_MESSAGE})")
        elif name == "assign":
            if (
                obj is not None
                and obj.type == "identifier"
                and _text(obj) == "Object"
                and first is not None
                and first.type in ("object", "array")
            ):
                self.approved.add(prop.id)
        elif name in ("getItem", "setItem", "removeItem"):
            if (
                obj is not None
                and obj.type == "identifier"
                and _text(obj) in _STORAGE
                and value == "luran-cart"
            ):
                self.approved.add(obj.id)

    # -- scopes and bindings

    def nearest(self, chain: object, kinds: tuple[str, ...]) -> int:
        while chain:
            scope, chain = chain  # type: ignore[misc]
            if self.kinds[scope] in kinds:
                return scope
        return -1

    def declare(self, scope: int, name: str, tainted: bool) -> _Binding:
        binding = self.declared.get((scope, name))
        if binding is None:
            binding = self.declared[(scope, name)] = _Binding(tainted)
        elif tainted:
            binding.tainted = True
        return binding

    def resolve(self, name: str, chain: object) -> _Binding | None:
        while chain:
            scope, chain = chain  # type: ignore[misc]
            binding = self.declared.get((scope, name))
            if binding is not None:
                return binding
        return None

    def declared_names(self, root: Node) -> list[str]:
        names: list[str] = []
        work = [root]
        while work:
            node = work.pop()
            kind = node.type
            if kind in ("identifier", "shorthand_property_identifier_pattern"):
                names.append(_text(node))
            elif kind == "pair_pattern":
                value = node.child_by_field_name("value")
                if value is not None:
                    work.append(value)
            elif kind in ("assignment_pattern", "object_assignment_pattern"):
                left = node.child_by_field_name("left")
                if left is not None:
                    work.append(left)
            elif kind in _PATTERNS:
                work.extend(node.named_children)
        return names

    def declare_pattern(self, root: Node, chain: object, scope: int, why: str) -> None:
        """Names that a parameter, catch or loop head introduces: never trusted as keys."""
        target = scope or (chain[0] if chain else -1)  # type: ignore[index]
        for name in self.declared_names(root):
            self.declare(target, name, True)

    def declare_named(self, node: Node, chain: object, *, outer: bool) -> None:
        name = node.child_by_field_name("name")
        if name is None or name.type != "identifier":
            return
        text = _text(name)
        if outer:  # `function f(){}` / `class K {}` bind in the enclosing scope (and, being
            # hoisted in a sloppy block, in the enclosing function)
            self.declare(chain[0] if chain else -1, text, True)  # type: ignore[index]
            self.declare(self.nearest(chain, ("function", "program")), text, True)
        else:  # a named function/class expression binds its own name inside itself
            self.declare(node.id, text, True)

    def declarator(self, node: Node, parent: Node | None, chain: object) -> None:
        target = node.child_by_field_name("name")
        value = node.child_by_field_name("value")
        if target is None:
            return
        is_var = parent is not None and parent.type == "variable_declaration"
        scope = self.nearest(chain, ("function", "program")) if is_var else chain[0]  # type: ignore[index]
        # a top-level `var` is a property of `window`: `window.n = 'x'` changes it
        global_var = is_var and self.kinds.get(scope) == "program"
        if target.type == "identifier":
            binding = self.declare(scope, _text(target), global_var)
            if value is not None:
                binding.values.append(("value", value, chain))
        else:
            for name in self.declared_names(target):
                self.declare(scope, name, True)

    def loop_head(self, node: Node, chain: object) -> None:
        left = node.child_by_field_name("left")
        if left is None:
            return
        if node.child_by_field_name("kind") is not None:
            is_var = _text(node.child_by_field_name("kind")) == "var"  # type: ignore[arg-type]
            scope = self.nearest(chain, ("function", "program")) if is_var else node.id
            for name in self.declared_names(left):
                self.declare(scope, name, True)
        else:
            self.pattern(left, chain)

    def pattern(self, root: Node, chain: object) -> None:
        """Mark everything written to by a destructuring/loop target and taint plain names in it."""
        work = [root]
        while work:
            node = work.pop()
            kind = node.type
            if kind in ("identifier", "shorthand_property_identifier_pattern"):
                self.taints.append((_text(node), chain))
            elif kind == "member_expression":
                self.write_member(node)
            elif kind == "subscript_expression":
                owner = node.child_by_field_name("object")
                self.written_subscripts[node.id] = self.is_style(owner)
                self.write_base(owner)
            elif kind == "pair_pattern":
                value = node.child_by_field_name("value")
                if value is not None:
                    work.append(value)
            elif kind in ("assignment_pattern", "object_assignment_pattern"):
                left = node.child_by_field_name("left")
                if left is not None:
                    work.append(left)
            elif kind in _PATTERNS:
                work.extend(node.named_children)

    @staticmethod
    def is_style(owner: Node | None) -> bool:
        if owner is None or owner.type != "member_expression":
            return False
        prop = owner.child_by_field_name("property")
        return prop is not None and _text(prop) == "style"

    def write_base(self, owner: Node | None) -> None:
        if owner is not None and owner.type == "identifier" and _text(owner) in _TRUSTED:
            self.add(f"'{_text(owner)}' may not be changed ({_CODE})")

    def write_member(self, node: Node) -> None:
        prop = node.child_by_field_name("property")
        self.write_base(node.child_by_field_name("object"))
        if prop is None:
            return
        name = _text(prop)
        if _write_denied(name):
            self.add(f"writing '{name}' is not allowed ({_NAV})")
        elif name in _TRUSTED:
            self.add(f"'{name}' may not be changed ({_CODE})")
        elif self.is_style(node.child_by_field_name("object")) and not _style_property_ok(name):
            self.add(f"style.{name} may not be written from a script ({_STYLE})")

    def assignment(self, node: Node, chain: object) -> None:
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        if left is None:
            return
        if left.type == "identifier":
            self.writes.append((_text(left), chain, "value", right))
        else:
            self.pattern(left, chain)

    def augmented(self, node: Node, chain: object) -> None:
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        operator = node.child_by_field_name("operator")
        if left is None:
            return
        if left.type == "identifier":
            self.writes.append(
                (_text(left), chain, "aug", (_text(operator) if operator else "", right))
            )
        else:
            self.pattern(left, chain)

    # -- judging (after the whole script has been read)

    def judge(self) -> None:
        for name, chain, kind, payload in self.writes:
            binding = self.resolve(name, chain)
            if binding is None:
                if name in _TRUSTED:
                    self.overwritten.add(name)
                    self.add(f"'{name}' may not be changed ({_CODE})")
            elif kind == "value":
                binding.values.append(("value", payload, chain))
            else:
                binding.values.append(("aug", payload, chain))
        for name, chain in self.taints:
            binding = self.resolve(name, chain)
            if binding is not None:
                binding.tainted = True
            elif name in _TRUSTED:
                self.overwritten.add(name)
                self.add(f"'{name}' may not be changed ({_CODE})")
        everything = [b for b in self.declared.values() if not b.tainted]
        numeric = self.fixpoint(everything, lambda b, v, cur: self.binding_ok(v, cur, None))
        plain = self.fixpoint(everything, lambda b, v, cur: self.binding_ok(v, numeric, cur))
        for key, written, chain, on_style in self.keys:
            name = _literal(key)
            if name is not None:
                if (
                    _refused_key(name)
                    or (written and (_write_denied(name) or name in _TRUSTED))
                    or (on_style and not _style_property_ok(name))
                ):
                    self.add(f"a quoted property name '{name}' bypasses a rule")
            elif written or on_style:
                # a variable that holds a plain word could name `href` or `background`: for a
                # write only a number is proven harmless
                if not self.numeric(key, chain, numeric, 0):
                    self.add(_KEY_MESSAGE)
            elif not self.plain(key, chain, numeric, plain, 0):
                self.add(_KEY_MESSAGE)

    def fixpoint(self, candidates, ok) -> set:  # type: ignore[no-untyped-def]
        current = set(candidates)
        for _ in range(40):
            changed = False
            for binding in list(current):
                if not all(ok(binding, value, current) for value in binding.values):
                    current.discard(binding)
                    changed = True
            if not changed:
                return current
        return set()

    def binding_ok(self, value: tuple, numeric: set, plain: set | None) -> bool:  # type: ignore[type-arg]
        kind, payload, chain = value
        if kind == "value":
            if payload is None:
                return False
            if plain is None:
                return self.numeric(payload, chain, numeric, 0)
            return self.plain(payload, chain, numeric, plain, 0)
        operator, right = payload
        if operator in _ALWAYS_NUMERIC_ASSIGN:
            return True
        if right is None:
            return False
        if operator == "+=" or plain is None:
            return self.numeric(right, chain, numeric, 0)
        return self.plain(right, chain, numeric, plain, 0)

    def builtin(self, node: Node, chain: object) -> str | None:
        """The text of an identifier that names an untouched builtin (not declared in any scope
        around it and never assigned), else None."""
        if node.type != "identifier":
            return None
        text = _text(node)
        if text in _TRUSTED and text not in self.overwritten and self.resolve(text, chain) is None:
            return text
        return None

    def numeric(self, node: Node, chain: object, numeric: set, depth: int) -> bool:  # type: ignore[type-arg]
        """The value is always a number (or NaN): no text can be built from it."""
        if depth > _MAX_EXPR_DEPTH:
            return False
        kind = node.type
        if kind == "number":
            return True
        if kind == "identifier":
            binding = self.resolve(_text(node), chain)
            if binding is not None:
                return binding in numeric
            return self.builtin(node, chain) in ("NaN", "Infinity")
        if kind == "parenthesized_expression":
            inner = node.named_children
            return len(inner) == 1 and self.numeric(inner[0], chain, numeric, depth + 1)
        if kind == "unary_expression":
            operator = node.child_by_field_name("operator")
            return operator is not None and _text(operator) in ("-", "+", "~")
        if kind == "update_expression":
            return True
        if kind == "binary_expression":
            operator = node.child_by_field_name("operator")
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            op = _text(operator) if operator is not None else ""
            if op in _ARITHMETIC:
                return True
            if op == "+" and left is not None and right is not None:
                return self.numeric(left, chain, numeric, depth + 1) and self.numeric(
                    right, chain, numeric, depth + 1
                )
            return False
        if kind == "ternary_expression":
            a = node.child_by_field_name("consequence")
            b = node.child_by_field_name("alternative")
            return (
                a is not None
                and b is not None
                and self.numeric(a, chain, numeric, depth + 1)
                and self.numeric(b, chain, numeric, depth + 1)
            )
        if kind == "call_expression":
            function = node.child_by_field_name("function")
            if function is None:
                return False
            if function.type == "identifier":
                return self.builtin(function, chain) in _NUMBER_FUNCTIONS
            if function.type == "member_expression":
                obj = function.child_by_field_name("object")
                return obj is not None and self.builtin(obj, chain) == "Math"
        return False

    def plain(self, node: Node, chain: object, numeric: set, plain: set, depth: int) -> bool:  # type: ignore[type-arg]
        """The value is a number, a flag, or a literal word that is on no refused list."""
        if depth > _MAX_EXPR_DEPTH:
            return False
        kind = node.type
        if kind in _SAFE_LITERALS:
            return True
        word = _literal(node)
        if word is not None:
            return not _refused_key(word)
        if kind == "identifier":
            binding = self.resolve(_text(node), chain)
            if binding is not None:
                return binding in plain
            return self.builtin(node, chain) in _PLAIN_VALUES
        if self.numeric(node, chain, numeric, depth):
            return True
        if kind == "parenthesized_expression":
            inner = node.named_children
            return len(inner) == 1 and self.plain(inner[0], chain, numeric, plain, depth + 1)
        if kind == "ternary_expression":
            a = node.child_by_field_name("consequence")
            b = node.child_by_field_name("alternative")
            return (
                a is not None
                and b is not None
                and self.plain(a, chain, numeric, plain, depth + 1)
                and self.plain(b, chain, numeric, plain, depth + 1)
            )
        if kind == "binary_expression":
            operator = node.child_by_field_name("operator")
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            op = _text(operator) if operator is not None else ""
            if op in _COMPARISON:
                return True
            if op in ("&&", "||", "??") and left is not None and right is not None:
                return self.plain(left, chain, numeric, plain, depth + 1) and self.plain(
                    right, chain, numeric, plain, depth + 1
                )
        if kind == "unary_expression":
            operator = node.child_by_field_name("operator")
            return operator is not None and _text(operator) in ("!", "typeof", "void")
        return False


# --- crypto miners --------------------------------------------------------------------------------

_MINER_SIGNATURES = (
    "coinhive",
    "coin-hive",
    "cryptonight",
    "cryptoloot",
    "crypto-loot",
    "webminepool",
    "authedmine",
    "coinimp",
    "jsecoin",
    "deepminer",
    "monerominer",
    "xmrig",
    "stratum+tcp",
    "stratum+ssl",
    "minero.cc",
    "webmr.js",
    "miner.start(",
)


def scan_miner(text: str) -> list[tuple[str, str]]:
    """`crypto-miner` for any bundle text (script, stylesheet or markup): known signatures."""
    lowered = text.lower()
    hits = [sig for sig in _MINER_SIGNATURES if sig in lowered]
    return [("crypto-miner", f"contains the crypto-miner signature '{sig}'") for sig in hits]


# --- entry point ----------------------------------------------------------------------------------

_TOO_COMPLEX = (
    "scan-budget",
    "this script is too complex to check safely; simplify it or split it into smaller parts",
)
_UNPARSEABLE = (
    "js-unparseable",
    "this script has a syntax error (or a construct the checker cannot read); fix or simplify it",
)


def _parse(js: str, deadline: float | None):  # type: ignore[no-untyped-def]
    seconds = PARSE_SECONDS
    if deadline is not None:
        seconds = min(seconds, max(deadline - time.monotonic(), 0.05))
    parser = Parser(_LANGUAGE)
    # `timeout_micros` is deprecated but it is the one parse deadline that works in the pinned
    # version: the `progress_callback` that replaces it crashes the interpreter when it cancels.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        parser.timeout_micros = int(seconds * 1_000_000)
    try:
        return parser.parse(js.encode("utf-8", "replace"))
    except ValueError:  # the parse ran out of time
        raise ScanBudgetExceeded from None


def scan_js(js: str, *, deadline: float | None = None) -> list[tuple[str, str]]:
    """(rule, message) pairs for the bundle's script; empty when clean. Never slow: a script that
    takes longer than the parse or walk budget is refused (`scan-budget`); one the parser cannot
    read cleanly is refused (`js-unparseable`)."""
    found: dict[tuple[str, str], None] = {}
    if _HTML_TOKENS.search(js):
        found[
            (
                "js-forbidden",
                "'<!--', '-->' and '</script' are not allowed in a script (a browser reads them "
                "as an HTML comment or the end of the script)",
            )
        ] = None
    if BIDI_CONTROLS.search(js):
        found[
            (
                "bidi-override",
                "the script contains a bidirectional control character, which can show code in a "
                "different order from the one it runs in",
            )
        ] = None
    try:
        tree = _parse(js, deadline)
        walk = _Walk(deadline)
        if tree.root_node.has_error:
            found[_UNPARSEABLE] = None
        else:
            walk.run(tree.root_node)
            if walk.jsx:
                found[_UNPARSEABLE] = None
            found.update(walk.found)
    except ScanBudgetExceeded:
        return [_TOO_COMPLEX, *scan_miner(js)]
    return [*found, *scan_miner(js)]
