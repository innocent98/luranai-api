"""The private link between the API and the sites renderer is declared by compose, on the api only.

A hand-made `docker network connect` is dropped by every recreate of the container (what broke staging on
2026-12-23: the renderer could no longer reach the API). Declared in the compose file it survives any
`up -d`, by CD or by hand. And it must stay private: only the api and the renderer, never redis, qdrant, the
databases or the workers.
"""

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def _load(name: str) -> dict:
    return yaml.safe_load((REPO / name).read_text())


def test_only_the_api_and_the_renderer_are_on_the_link():
    base, renderer = _load("docker-compose.prod.yml"), _load("docker-compose.renderer.yml")
    on_link = {
        name
        for doc in (base, renderer)
        for name, svc in doc["services"].items()
        if "renderer_net" in (svc.get("networks") or {})
        or "renderer_net" in (svc.get("networks") or [])
    }
    assert on_link == {"api", "renderer"}


def test_the_api_keeps_the_default_network_and_answers_to_api_on_the_link():
    api = _load("docker-compose.prod.yml")["services"]["api"]
    assert set(api["networks"]) == {"default", "renderer_net"}
    assert api["networks"]["renderer_net"]["aliases"] == ["api"]


def test_compose_owns_the_network_and_the_renderer_file_does_not_redeclare_it():
    base, renderer = _load("docker-compose.prod.yml"), _load("docker-compose.renderer.yml")
    link = base["networks"]["renderer_net"]
    assert link["name"] == "${COMPOSE_PROJECT_NAME:-luran}_renderer_link"
    assert not link.get("external")  # external would fail `up` wherever nobody made it by hand
    assert "networks" not in renderer  # one declaration; the override only puts the renderer on it
