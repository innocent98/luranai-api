"""Builders for the engine tests: corpus bundles written in the model's block format, a scripted run,
an in-memory version store."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID, uuid4

from app.site_builder.bundle.model import Bundle, validate_bundle
from app.site_builder.cost import Usage
from app.site_builder.engine.calls import Run
from app.site_builder.engine.edit import Saved, VersionInfo, render_site
from app.site_builder.engine.events import CollectingEmitter
from app.site_builder.engine.types import Brief, Direction, PagePlan
from app.site_builder.errors import SiteChanged
from app.site_builder.llm import ModelResponse
from tests.site_builder.fake_llm import FakeLLM

CORPUS = Path(__file__).parent / "bundle_corpus" / "valid"
NAMES = ["law-firm", "portfolio-developer", "restaurant", "store-fashion"]


def corpus(name: str, *, clean_js: bool = False, unsafe: bool = False) -> Bundle:
    """A corpus bundle (all four pass the scan now). `clean_js=True` drops the script; `unsafe=True` adds
    a script the scan refuses (`location` is read), the stand-in for a model that wrote unsafe code.
    """
    doc = json.loads((CORPUS / f"{name}.json").read_text())["bundle"]
    if clean_js:
        doc["js"] = ""
    if unsafe:
        doc["js"] = "(function(){ if (location.pathname === '/') { document.title = 'x'; } })();"
    bundle, errors = validate_bundle(doc)
    assert bundle is not None, errors
    return bundle


def answer(bundle: Bundle, reply: str = "I built the site.") -> str:
    """What the model writes for `bundle`: the block format, a reply, `@@end`."""
    return f"{render_site(bundle)}\n@@reply\n{reply}\n@@end\n"


def edit_answer(*blocks: str, reply: str = "Done.") -> str:
    return "\n".join([*blocks, "@@reply", reply, "@@end", ""])


def response(text: str, finish: str = "stop", usage: Usage | None = None) -> ModelResponse:
    return ModelResponse(
        content=text,
        usage=usage or Usage(input_tokens=4000, output_tokens=6000),
        seconds=0.5,
        finish_reason=finish,
    )


def run_with(
    *script, emit: CollectingEmitter | None = None
) -> tuple[Run, FakeLLM, CollectingEmitter]:
    fake = FakeLLM(script=list(script), provider="anthropic")
    sink = emit or CollectingEmitter()
    return Run(emit=sink, client_for=lambda _provider: fake), fake, sink


def brief(prompt: str = "A website for my business", **facts) -> Brief:
    return Brief(prompt=prompt, user_messages=[prompt], **facts)


def direction() -> Direction:
    return Direction(
        palette=["#ffffff", "#1a1a1a", "#b4532a", "#f2e8dc"],
        fonts=["Lora", "Inter"],
        tone="warm",
        pages=[PagePlan("/", "Home")],
    )


class MemoryStore:
    """A `BundleStore` in a list. `moves` lists bundles that sneak in as new heads just before the next
    `save` calls (each raises `SiteChanged` once), to play a concurrent edit."""

    def __init__(self, bundle: Bundle | None = None) -> None:
        self.versions_: list[tuple[UUID, Bundle]] = []
        self.saves: list[Bundle] = []
        self.moves: list[Bundle] = []
        self.restores: list[UUID] = []
        if bundle is not None:
            self._push(bundle)

    def _push(self, bundle: Bundle) -> Saved:
        vid = uuid4()
        self.versions_.append((vid, bundle))
        return Saved(vid, len(self.versions_))

    def head(self):
        if not self.versions_:
            return None, None
        return self.versions_[-1]

    def versions(self):
        last = len(self.versions_) - 1
        return [
            VersionInfo(vid, i + 1, is_head=i == last)
            for i, (vid, _b) in reversed(list(enumerate(self.versions_)))
        ]

    def save(self, bundle, base_version_id, *, note, summary):
        if self.moves:
            self._push(self.moves.pop(0))
        head_id = self.versions_[-1][0] if self.versions_ else None
        if base_version_id != head_id:
            raise SiteChanged(head_id)
        self.saves.append(bundle)
        return self._push(bundle)

    def restore(self, version_id):
        self.restores.append(version_id)
        bundle = next(b for vid, b in self.versions_ if vid == version_id)
        return self._push(bundle)
