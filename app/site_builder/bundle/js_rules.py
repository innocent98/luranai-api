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
        ),
        _MARKUP,
    ),
    **dict.fromkeys(
        (
            "webkitTextSecurity",
            "textSecurity",
            "cssText",
            "defaultView",
            "contentWindow",
            "contentDocument",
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
    "setProperty": "style.setProperty() needs a literal property name, and not one that sets "
    "text-security or an image",
    "assign": "assign() is only allowed as Object.assign({...}, ...) onto an object literal",
    "fetch": "fetch() may only call a complete literal path that starts with /_luran/ (no + or ${})",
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
        "backgroundImage",
        "borderImage",
        "listStyleImage",
        "maskImage",
        "webkitMaskImage",
    }
)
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
_SAFE_LITERALS = frozenset({"number", "true", "false", "null", "undefined"})
_PLAIN_VALUES = frozenset({"undefined", "NaN", "Infinity"})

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


def _attribute_allowed(name: str) -> bool:
    lowered = name.lower()
    return lowered in _ATTRIBUTES or lowered.startswith(("aria-", "data-")) and len(lowered) > 5


def _refused_key(name: str) -> bool:
    """A quoted name that would bypass a rule if it were written as an identifier."""
    return (
        name in _DENY
        or name in _RESTRICTED
        or name in _STORAGE
        or name == "constructor"
        or name in _BARE_DENY
    )


# --- the walk -------------------------------------------------------------------------------------


class _Walk:
    """One pass over the syntax tree; keys and name bindings are judged after it (they need the
    whole script: a key is fine if the variable only ever holds a number)."""

    def __init__(self, deadline: float | None) -> None:
        self.deadline = deadline
        self.found: dict[tuple[str, str], None] = {}
        self.approved: set[int] = set()
        self.written_subscripts: set[int] = set()
        self.keys: list[tuple[Node, bool]] = []
        self.bindings: list[tuple[str, str, object]] = []
        self.tainted: set[str] = set()
        self.jsx = False
        self.nodes = 0

    def add(self, message: str) -> None:
        self.found[("js-forbidden", message)] = None

    # -- traversal

    def run(self, root: Node) -> None:
        cursor = root.walk()
        stack: list[Node] = []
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
            self.visit(node, cursor.field_name, stack[-1] if stack else None)
            if cursor.goto_first_child():
                stack.append(node)
                continue
            while not cursor.goto_next_sibling():
                if not cursor.goto_parent():
                    self.judge_keys()
                    return
                stack.pop()

    def visit(self, node: Node, field: str | None, parent: Node | None) -> None:
        kind = node.type
        if kind in _NAME_NODES:
            self.name(node, kind, field, parent)
        elif kind == "call_expression":
            self.call(node)
        elif kind == "subscript_expression":
            index = node.child_by_field_name("index")
            if index is not None:
                self.keys.append((index, node.id in self.written_subscripts))
        elif kind == "computed_property_name":
            if node.named_children:
                self.keys.append((node.named_children[0], False))
        elif kind == "assignment_expression":
            self.assignment(node)
        elif kind == "augmented_assignment_expression":
            self.augmented(node)
        elif kind == "update_expression":
            argument = node.child_by_field_name("argument")
            if argument is not None and argument.type != "identifier":
                self.pattern(argument)
        elif kind == "for_in_statement":
            left = node.child_by_field_name("left")
            if left is not None:
                self.pattern(left)
        elif kind == "variable_declarator":
            self.declarator(node)
        elif kind in ("formal_parameters", "catch_clause"):
            self.parameters(node)
        elif kind == "arrow_function":
            single = node.child_by_field_name("parameter")
            if single is not None:
                self.pattern(single)
        elif kind in (
            "function_declaration",
            "generator_function_declaration",
            "class_declaration",
        ):
            self.taint_name(node.child_by_field_name("name"))
        elif kind in _NEVER:
            self.add(f"'{_NEVER[kind]}' is not allowed in a site script (it loads or scopes code)")
        elif kind.startswith("jsx_"):
            self.jsx = True

    # -- names

    def name(self, node: Node, kind: str, field: str | None, parent: Node | None) -> None:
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
        elif text in _DENY:
            self.add(f"'{text}' is not allowed in a site script ({_DENY[text]})")
        elif text in _RESTRICTED:
            if node.id not in self.approved:
                self.add(_RESTRICTED[text])
        elif text in _STORAGE and node.id not in self.approved:
            self.add(_STORAGE_MESSAGE)

    # -- calls

    def call(self, node: Node) -> None:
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
                if listed is not None and value is not None and _safe_luran_path(value):
                    self.approved.add(function.id)
            elif name in ("setTimeout", "setInterval") and first is not None:
                if first.type in ("string", "template_string"):
                    self.add("a string passed to a timer is not allowed (it is run as code)")
        elif function.type == "member_expression":
            self.method(function, listed, first)

    def method(self, function: Node, listed: list[Node] | None, first: Node | None) -> None:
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
            if value is not None and not any(w in value.lower() for w in ("security", "image")):
                self.approved.add(prop.id)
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

    # -- assignment targets and bindings

    def taint_name(self, node: Node | None) -> None:
        if node is not None and node.type == "identifier":
            self.tainted.add(_text(node))

    def pattern(self, root: Node) -> None:
        """Mark everything written to by a destructuring/loop target and taint plain names in it."""
        work = [root]
        while work:
            node = work.pop()
            kind = node.type
            if kind == "identifier" or kind == "shorthand_property_identifier_pattern":
                self.tainted.add(_text(node))
            elif kind == "member_expression":
                prop = node.child_by_field_name("property")
                if prop is not None and _text(prop) in _WRITE_DENY:
                    self.add(f"writing '{_text(prop)}' is not allowed ({_NAV})")
            elif kind == "subscript_expression":
                self.written_subscripts.add(node.id)
            elif kind == "pair_pattern":
                value = node.child_by_field_name("value")
                if value is not None:
                    work.append(value)
            elif kind in ("assignment_pattern", "object_assignment_pattern"):
                left = node.child_by_field_name("left")
                if left is not None:
                    work.append(left)
            elif kind in (
                "parenthesized_expression",
                "array_pattern",
                "object_pattern",
                "rest_pattern",
                "spread_element",
            ):
                work.extend(node.named_children)

    def assignment(self, node: Node) -> None:
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        if left is None:
            return
        if left.type == "identifier":
            self.bindings.append((_text(left), "value", right))
            return
        # a member target is a write: one pass marks it, the identifier case above never reaches it
        self.pattern(left)
        if left.type == "member_expression":
            return

    def augmented(self, node: Node) -> None:
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        operator = node.child_by_field_name("operator")
        if left is None:
            return
        if left.type == "identifier":
            self.bindings.append((_text(left), "aug", (_text(operator) if operator else "", right)))
        else:
            self.pattern(left)

    def declarator(self, node: Node) -> None:
        target = node.child_by_field_name("name")
        value = node.child_by_field_name("value")
        if target is None:
            return
        if target.type == "identifier":
            if value is not None:
                self.bindings.append((_text(target), "value", value))
        else:
            self.pattern(target)

    def parameters(self, node: Node) -> None:
        if node.type == "catch_clause":
            param = node.child_by_field_name("parameter")
            if param is not None:
                self.pattern(param)
            return
        for child in node.named_children:
            self.pattern(child)

    # -- keys (judged once the whole script is known)

    def judge_keys(self) -> None:
        numeric, plain = self.classify()
        for key, written in self.keys:
            name = _literal(key)
            if name is not None:
                if _refused_key(name) or (written and name in _WRITE_DENY):
                    self.add(f"a quoted property name '{name}' bypasses a rule")
            elif not self.plain(key, numeric, plain, 0):
                self.add(
                    "computed property access needs a key that is a number or a plain word, or a "
                    "variable that only holds one (x[k] can spell any name at run time)"
                )

    def classify(self) -> tuple[set[str], set[str]]:
        names = {name for name, _, _ in self.bindings} - self.tainted
        numeric = self.fixpoint(
            names, lambda kind, value, current: self.binding_ok(kind, value, current, None)
        )
        plain = self.fixpoint(
            names, lambda kind, value, current: self.binding_ok(kind, value, numeric, current)
        )
        return numeric, plain

    def fixpoint(self, names: set[str], ok) -> set[str]:  # type: ignore[no-untyped-def]
        current = set(names)
        for _ in range(40):
            changed = False
            for name, kind, value in self.bindings:
                if name in current and not ok(kind, value, current):
                    current.discard(name)
                    changed = True
            if not changed:
                return current
        return set()

    def binding_ok(
        self, kind: str, value: object, numeric: set[str], plain: set[str] | None
    ) -> bool:
        if kind == "value":
            node = value  # type: ignore[assignment]
            if node is None:
                return False
            if plain is None:
                return self.numeric(node, numeric, 0)  # type: ignore[arg-type]
            return self.plain(node, numeric, plain, 0)  # type: ignore[arg-type]
        operator, right = value  # type: ignore[misc]
        if operator in _ALWAYS_NUMERIC_ASSIGN:
            return True
        if right is None:
            return False
        if operator == "+=" or plain is None:
            return self.numeric(right, numeric, 0)
        return self.plain(right, numeric, plain, 0)

    def numeric(self, node: Node, names: set[str], depth: int) -> bool:
        """The value is always a number (or NaN): no text can be built from it."""
        if depth > _MAX_EXPR_DEPTH:
            return False
        kind = node.type
        if kind == "number":
            return True
        if kind == "identifier":
            text = _text(node)
            return text in names or text in ("NaN", "Infinity")
        if kind == "parenthesized_expression":
            inner = node.named_children
            return len(inner) == 1 and self.numeric(inner[0], names, depth + 1)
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
                return self.numeric(left, names, depth + 1) and self.numeric(
                    right, names, depth + 1
                )
            return False
        if kind == "ternary_expression":
            a = node.child_by_field_name("consequence")
            b = node.child_by_field_name("alternative")
            return (
                a is not None
                and b is not None
                and self.numeric(a, names, depth + 1)
                and self.numeric(b, names, depth + 1)
            )
        if kind == "call_expression":
            function = node.child_by_field_name("function")
            if function is None:
                return False
            if function.type == "identifier":
                return _text(function) in _NUMBER_FUNCTIONS
            if function.type == "member_expression":
                obj = function.child_by_field_name("object")
                return obj is not None and obj.type == "identifier" and _text(obj) == "Math"
        return False

    def plain(self, node: Node, numeric: set[str], plain: set[str], depth: int) -> bool:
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
            text = _text(node)
            return text in plain or text in _PLAIN_VALUES
        if self.numeric(node, numeric, depth):
            return True
        if kind == "parenthesized_expression":
            inner = node.named_children
            return len(inner) == 1 and self.plain(inner[0], numeric, plain, depth + 1)
        if kind == "ternary_expression":
            a = node.child_by_field_name("consequence")
            b = node.child_by_field_name("alternative")
            return (
                a is not None
                and b is not None
                and self.plain(a, numeric, plain, depth + 1)
                and self.plain(b, numeric, plain, depth + 1)
            )
        if kind == "binary_expression":
            operator = node.child_by_field_name("operator")
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            op = _text(operator) if operator is not None else ""
            if op in _COMPARISON:
                return True
            if op in ("&&", "||", "??") and left is not None and right is not None:
                return self.plain(left, numeric, plain, depth + 1) and self.plain(
                    right, numeric, plain, depth + 1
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
