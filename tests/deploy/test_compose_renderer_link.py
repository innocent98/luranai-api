"""The private link between the sites renderer and the services that talk to it is declared by compose.

A hand-made `docker network connect` is dropped by every recreate of the container (what broke staging on
2026-12-23: the renderer could no longer reach the API). Declared in the compose file it survives any
`up -d`, by CD or by hand. The services on it are exactly the ones that call the renderer: the api (parts
manifest; the renderer calls it back) and the site_worker (its `deliver_site_revalidation` job POSTs cache
purges to `http://renderer:3000/api/revalidate`). It must stay private: never redis, qdrant, the databases or
the main worker.
"""

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def _load(name: str) -> dict:
    return yaml.safe_load((REPO / name).read_text())


def test_only_the_api_the_site_worker_and_the_renderer_are_on_the_link():
    base, renderer = _load("docker-compose.prod.yml"), _load("docker-compose.renderer.yml")
    on_link = {
        name
        for doc in (base, renderer)
        for name, svc in doc["services"].items()
        if "renderer_net" in (svc.get("networks") or {})
        or "renderer_net" in (svc.get("networks") or [])
    }
    assert on_link == {"api", "site_worker", "renderer"}


def test_the_site_worker_keeps_the_default_network_and_joins_the_link():
    """Its db and redis are on `default`; `renderer` only resolves on the link. Both must be listed: an
    explicit `networks:` replaces the implicit default, and without it the worker loses its database.
    """
    worker = _load("docker-compose.prod.yml")["services"]["site_worker"]
    assert set(worker["networks"]) == {"default", "renderer_net"}


def test_every_service_that_calls_the_renderer_is_on_the_link():
    """The renderer URL is taken from the env of the api and of the site_worker (`.env`): the service name
    `renderer` resolves only on the link, so a service that calls it must be on it."""
    base = _load("docker-compose.prod.yml")
    callers = {"api", "site_worker"}  # a new caller must be added here AND to the compose file
    for name in callers:
        assert "renderer_net" in base["services"][name]["networks"], name
    # the services that never call the renderer stay off the link
    for name in set(base["services"]) - callers:
        assert "renderer_net" not in (base["services"][name].get("networks") or {}), name


def test_the_site_worker_runs_the_job_that_calls_the_renderer():
    """Why it is on the link: the purge job is registered on the site_worker's arq command, not the main worker's."""
    worker = _load("docker-compose.prod.yml")["services"]["site_worker"]
    assert worker["command"] == "arq app.workers.site_builder.WorkerSettings"
    src = (REPO / "app" / "workers" / "site_builder.py").read_text()
    assert "deliver_site_revalidation" in src and "revalidate.post_tags" in src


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
