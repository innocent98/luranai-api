"""Fixture tests for scripts/deploy_renderer_staging.sh, with a stub `docker` on PATH.

Every secret below is a dummy built in the test. The assertions include "no value ever appears in the output".
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "deploy_renderer_staging.sh"

KEY1 = "k" * 40
KEY2 = "j" * 40
SECRET = "s" * 40
IMAGE = "ghcr.io/innocent98/luran-sites:sha-abc1234"
PREV = "ghcr.io/innocent98/luran-sites:sha-0000001"

STUB = r"""#!/usr/bin/env bash
# Records every call; answers like a healthy staging host. STUB_* variables steer the failures.
echo "docker $*" >> "$STUB_LOG"
case "$1" in
  ps) if [ "${STUB_SITE_WORKER_ABSENT:-0}" = 1 ]; then printf 'luran_staging_api\n'; else printf 'luran_staging_api\nluran_staging_site_worker\n'; fi; exit 0;;
  image) exit 0;;
  pull) exit "${STUB_PULL_EXIT:-0}";;
  images) [ -n "${STUB_IMAGES:-}" ] && printf '%b' "$STUB_IMAGES"; exit 0;;
  rmi) exit 0;;
  network)
    case "$2" in
      inspect)
        case "$*" in
          *renderer_net*)  # the old, hand-made network
            case "$*" in
              *Containers*) echo "${STUB_LEGACY_MEMBERS:-}"; exit 0;;
              *) [ "${STUB_LEGACY_EXISTS:-0}" = 1 ] && exit 0 || exit 1;;
            esac;;
          *Containers*) echo "${STUB_NET_MEMBERS:-}"; exit 0;;
          *) [ "${STUB_NET_EXISTS:-1}" = 1 ] && exit 0 || exit 1;;
        esac;;
      *) exit 0;;
    esac;;
  inspect)
    case "$*" in
      *Config.Image*) [ -n "${STUB_RUNNING_IMAGE:-}" ] && echo "$STUB_RUNNING_IMAGE" || exit 1;;
      *Health.Status*) echo "${STUB_HEALTH:-healthy}";;
      *State.Running*) echo true;;
      *luran_staging_site_worker*) [ "${STUB_SITE_WORKER_ABSENT:-0}" = 1 ] && exit 1;;
      *) [ "${STUB_RENDERER_ABSENT:-0}" = 1 ] && exit 1;;
    esac; exit 0;;
  exec)
    case "$*" in
      *PREVIEW_KEYCHECK*) cat > /dev/null; echo "${STUB_KEYCHECK:-match}";;
      *PARTS_CHECK*) [ "${STUB_PARTS_OLD_API:-0}" = 1 ] && exit 1; printf 'override=%s\nseen=%s\n' "${STUB_PARTS_OVERRIDE:--}" "${STUB_PARTS_SEEN:-74966c6664c9}";;
      *parts/manifest.json*) echo "${STUB_PARTS_OWN:-74966c6664c9}";;
      *luran_staging_site_worker*python*) echo "${STUB_WORKER_TO_RENDERER:-200}";;
      *python*) echo "${STUB_API_TO_RENDERER:-200}";;
      *node*) echo "${STUB_RENDERER_TO_API:-404}";;
    esac; exit 0;;
  compose)
    echo "RENDERER_IMAGE=${RENDERER_IMAGE:-unset}" >> "$STUB_LOG"
    case "$*" in *" up "*) [ "${STUB_HEALTH:-healthy}" = unhealthy ] && [ "${RENDERER_IMAGE:-}" = "$STUB_BAD_IMAGE" ] && echo bad >> "$STUB_LOG"; esac
    exit 0;;
esac
exit 0
"""


def stack(
    tmp_path: Path,
    env_lines: list[str] | None = None,
    *,
    previous: str | None = None,
    running: str | None = None,
):
    root = tmp_path / "stack"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "scripts" / "deploy_renderer_staging.sh")
    lines = (
        env_lines
        if env_lines is not None
        else [
            "COMPOSE_PROJECT_NAME=luran_staging",
            f"SITE_RENDERER_KEYS={KEY1},{KEY2}",
            f"SITE_RENDERER_REVALIDATE_SECRET={SECRET}",
            "SITE_RENDERER_REVALIDATE_URL=http://renderer:3000/api/revalidate",
            "SITES_BASE_DOMAIN=Staging-Sites.LuranAI.com",
        ]
    )
    (root / ".env").write_text("\n".join(lines) + "\n")
    (root / "docker-compose.renderer.yml").write_text("services: {}\n")
    if previous:
        (root / ".renderer-previous-image").write_text(previous + "\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    docker = bindir / "docker"
    docker.write_text(STUB)
    docker.chmod(docker.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "calls.log"
    log.write_text("")
    env = {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "STUB_LOG": str(log),
        "RENDERER_POLL_SECONDS": "0",
    }
    if running:
        env["STUB_RUNNING_IMAGE"] = running
    return root, env, log


def run(root: Path, env: dict, *args: str):
    p = subprocess.run(
        ["bash", str(root / "scripts" / "deploy_renderer_staging.sh"), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return p.returncode, p.stdout + p.stderr


def assert_no_secrets(out: str):
    for v in (KEY1, KEY2, SECRET):
        assert v not in out


def test_a_deploy_derives_the_renderer_env_starts_only_the_renderer_and_checks_the_wiring(tmp_path):
    root, env, log = stack(tmp_path, running=PREV)
    code, out = run(root, env, IMAGE)
    assert code == 0, out
    renderer_env = root / ".env.renderer"
    assert renderer_env.read_text().splitlines() == [
        f"RENDERER_KEY={KEY1}",
        f"REVALIDATE_SECRET={SECRET}",
        "SITES_DOMAIN=staging-sites.luranai.com",
    ]
    assert stat.S_IMODE(renderer_env.stat().st_mode) == 0o600
    calls = log.read_text()
    assert "up -d --no-deps renderer" in calls and f"RENDERER_IMAGE={IMAGE}" in calls
    assert " up -d\n" not in calls and "--remove-orphans" not in calls  # never the whole stack
    assert (root / ".renderer-previous-image").read_text().strip() == PREV
    assert "API -> renderer" in out and "renderer -> API" in out
    assert_no_secrets(out)


def test_a_wrong_project_is_refused_before_anything_runs(tmp_path):
    root, env, log = stack(
        tmp_path,
        [
            ln.replace("luran_staging", "luran")
            for ln in [
                "COMPOSE_PROJECT_NAME=luran_staging",
                f"SITE_RENDERER_KEYS={KEY1}",
                f"SITE_RENDERER_REVALIDATE_SECRET={SECRET}",
                "SITES_BASE_DOMAIN=staging-sites.luranai.com",
            ]
        ],
    )
    code, out = run(root, env, IMAGE)
    assert code != 0 and "staging-only" in out
    assert "up -d" not in log.read_text() and not (root / ".env.renderer").exists()


@pytest.mark.parametrize(
    "lines,needle",
    [
        (
            [
                "COMPOSE_PROJECT_NAME=luran_staging",
                "SITE_RENDERER_KEYS=short",
                f"SITE_RENDERER_REVALIDATE_SECRET={SECRET}",
                "SITES_BASE_DOMAIN=staging-sites.luranai.com",
            ],
            "SITE_RENDERER_KEYS",
        ),
        (
            [
                "COMPOSE_PROJECT_NAME=luran_staging",
                f"SITE_RENDERER_KEYS={KEY1}",
                "SITE_RENDERER_REVALIDATE_SECRET=",
                "SITES_BASE_DOMAIN=staging-sites.luranai.com",
            ],
            "SITE_RENDERER_REVALIDATE_SECRET",
        ),
        (
            [
                "COMPOSE_PROJECT_NAME=luran_staging",
                f"SITE_RENDERER_KEYS={KEY1}",
                f"SITE_RENDERER_REVALIDATE_SECRET={SECRET}",
                "SITES_BASE_DOMAIN=",
            ],
            "SITES_BASE_DOMAIN",
        ),
        (
            [
                "COMPOSE_PROJECT_NAME=luran_staging",
                f"SITE_RENDERER_KEYS={KEY1}",
                f"SITE_RENDERER_REVALIDATE_SECRET={SECRET}",
                "SITES_BASE_DOMAIN=https://staging-sites.luranai.com",
            ],
            "SITES_BASE_DOMAIN",
        ),
        (
            [
                "COMPOSE_PROJECT_NAME=luran_staging",
                f"SITE_RENDERER_KEYS={KEY1}",
                f"SITE_RENDERER_REVALIDATE_SECRET={SECRET}",
                "SITES_BASE_DOMAIN=sites.beyrictech.com",
            ],
            "beyrictech",
        ),
        (
            [
                "COMPOSE_PROJECT_NAME=luran_staging",
                f"SITE_RENDERER_KEYS={KEY1}",
                f"SITE_RENDERER_REVALIDATE_SECRET={KEY1}",
                "SITES_BASE_DOMAIN=staging-sites.luranai.com",
            ],
            "must be different",
        ),
    ],
)
def test_missing_or_malformed_settings_are_named_and_nothing_is_started(tmp_path, lines, needle):
    root, env, log = stack(tmp_path, lines)
    code, out = run(root, env, IMAGE)
    assert code != 0 and needle in out
    assert "up -d" not in log.read_text() and not (root / ".env.renderer").exists()
    assert_no_secrets(out)


def test_moving_tags_and_untagged_images_are_refused(tmp_path):
    root, env, log = stack(tmp_path)
    for bad in (
        "ghcr.io/innocent98/luran-sites:latest",
        "ghcr.io/innocent98/luran-sites:main",
        "ghcr.io/innocent98/luran-sites",
    ):
        code, out = run(root, env, bad)
        assert code != 0, bad
    assert "up -d" not in log.read_text()


def test_an_unhealthy_start_rolls_back_to_the_previous_image(tmp_path):
    root, env, log = stack(tmp_path, running=PREV)
    env["STUB_HEALTH"] = "unhealthy"
    code, out = run(root, env, IMAGE)
    assert code != 0 and "NOT healthy: rolling back" in out
    ups = [ln for ln in log.read_text().splitlines() if ln.startswith("RENDERER_IMAGE=")]
    assert ups[0] == f"RENDERER_IMAGE={IMAGE}" and f"RENDERER_IMAGE={PREV}" in ups[1:]


def test_an_unhealthy_first_deploy_stops_the_renderer_instead_of_restart_looping(tmp_path):
    root, env, log = stack(tmp_path)  # nothing was running before
    env["STUB_HEALTH"] = "unhealthy"
    code, out = run(root, env, IMAGE)
    assert code != 0 and "stopped the renderer" in out
    assert " stop renderer" in log.read_text()


def test_a_401_from_the_api_means_the_key_is_not_known_to_the_api(tmp_path):
    root, env, _ = stack(tmp_path)
    env["STUB_RENDERER_TO_API"] = "401"
    code, out = run(root, env, IMAGE)
    assert code != 0 and "not in SITE_RENDERER_KEYS" in out
    assert_no_secrets(out)


def test_rollback_redeploys_the_recorded_image_and_nothing_else(tmp_path):
    root, env, log = stack(tmp_path, previous=PREV, running=IMAGE)
    code, out = run(root, env, "--rollback")
    assert code == 0, out
    assert (
        f"RENDERER_IMAGE={PREV}" in log.read_text()
        and "up -d --no-deps renderer" in log.read_text()
    )
    root2, env2, _ = stack(tmp_path / "second")
    code, out = run(root2, env2, "--rollback")
    assert code != 0 and "nothing to roll back" in out


LINK = "luran_staging_renderer_link"
OLD = "luran_staging_renderer_net"
API_ = "luran_staging_api"
WORKER_ = "luran_staging_site_worker"
RENDERER_ = "luran_staging_renderer"


def test_a_deploy_never_creates_the_network_by_hand_compose_does(tmp_path):
    """Compose refuses a network it did not create, so a hand-made one would break every CD deploy."""
    root, env, log = stack(tmp_path)
    env["STUB_NET_EXISTS"] = "0"
    code, out = run(root, env, IMAGE)
    assert code == 0, out
    calls = log.read_text()
    assert "network create" not in calls and "network disconnect" not in calls
    assert "up -d --no-deps renderer" in calls
    assert f"network {LINK}: does not exist yet" in out


def test_a_deploy_attaches_the_api_only_when_it_is_not_already_on_the_link(tmp_path):
    root, env, log = stack(tmp_path)
    env["STUB_NET_MEMBERS"] = f"{API_} {WORKER_} {RENDERER_}"  # compose put all three there
    code, out = run(root, env, IMAGE)
    assert code == 0, out
    assert "network connect" not in log.read_text()
    root2, env2, log2 = stack(tmp_path / "second")
    env2["STUB_NET_MEMBERS"] = RENDERER_  # an API created before the compose file declared the link
    code, out = run(root2, env2, IMAGE)
    assert code == 0, out
    connects = [c for c in log2.read_text().splitlines() if c.startswith("docker network connect")]
    assert f"docker network connect --alias api {LINK} {API_}" in connects
    assert "docker network connect --alias renderer" not in " ".join(
        connects
    )  # it was already there


def test_another_container_on_the_renderer_link_stops_the_deploy(tmp_path):
    root, env, log = stack(tmp_path)
    env["STUB_NET_MEMBERS"] = f"{API_} luran_staging_redis"
    code, out = run(root, env, IMAGE)
    assert code != 0 and f"luran_staging_redis is on {LINK} but must not be" in out
    assert "up -d --no-deps renderer" not in log.read_text()


def test_attach_if_exists_is_a_noop_before_the_link_exists_and_repairs_afterwards(tmp_path):
    root, env, log = stack(tmp_path)
    env["STUB_NET_EXISTS"] = "0"
    code, out = run(root, env, "--attach-if-exists")
    assert code == 0 and "does not exist yet" in out
    assert "network connect" not in log.read_text() and "network create" not in log.read_text()
    env["STUB_NET_EXISTS"] = "1"  # the link is there; the API and the renderer are not on it
    code, out = run(root, env, "--attach-if-exists")
    assert code == 0, out
    calls = log.read_text()
    assert f"docker network connect --alias api {LINK} {API_}" in calls
    assert f"docker network connect --alias renderer {LINK} {RENDERER_}" in calls
    assert f"docker network connect {LINK} {WORKER_}" in calls  # the purge sender, no alias
    assert (
        "up -d" not in calls and "network disconnect" not in calls
    )  # never starts or detaches anything


def test_the_site_worker_is_attached_to_the_link_when_it_is_off_it(tmp_path):
    """The container compose created before the file put it on the link, or that someone detached."""
    root, env, log = stack(tmp_path)
    env["STUB_NET_MEMBERS"] = f"{API_} {RENDERER_}"
    code, out = run(root, env, "--attach-if-exists")
    assert code == 0, out
    connects = [c for c in log.read_text().splitlines() if c.startswith("docker network connect")]
    assert connects == [
        f"docker network connect {LINK} {WORKER_}"
    ]  # no alias; nothing else touched
    assert f"attached {WORKER_}" in out and "network disconnect" not in log.read_text()


def test_a_site_worker_already_on_the_link_is_left_alone(tmp_path):
    root, env, log = stack(tmp_path)
    env["STUB_NET_MEMBERS"] = f"{API_} {WORKER_} {RENDERER_}"
    code, out = run(root, env, "--attach-if-exists")
    assert code == 0, out
    assert "network connect" not in log.read_text()
    assert f"network {LINK}: {WORKER_} attached" in out


def test_a_site_worker_that_does_not_exist_is_skipped_not_created(tmp_path):
    root, env, log = stack(tmp_path)
    env["STUB_SITE_WORKER_ABSENT"] = "1"
    env["STUB_NET_MEMBERS"] = f"{API_} {RENDERER_}"
    code, out = run(root, env, "--attach-if-exists")
    assert code == 0, out
    assert WORKER_ not in " ".join(c for c in log.read_text().splitlines() if "connect" in c)
    assert "up -d" not in log.read_text() and f"{WORKER_} does not exist; nothing to attach" in out


def test_status_proves_the_site_worker_can_reach_the_renderer(tmp_path):
    root, env, log = stack(tmp_path)
    code, out = run(root, env, "--status")
    assert code == 0, out
    assert "ok    site_worker -> renderer (http://renderer:3000/api/health): 200" in out
    assert f"docker exec {WORKER_} python" in log.read_text()


def test_status_flags_a_site_worker_that_cannot_reach_the_renderer(tmp_path):
    root, env, _ = stack(tmp_path)
    env["STUB_WORKER_TO_RENDERER"] = "ERR"
    code, out = run(root, env, "--status")
    assert code == 0  # --status only reports
    assert "FAIL  site_worker -> renderer: ERR" in out and "--attach-if-exists" in out
    assert "ok    API -> renderer" in out  # the API line is independent


def test_a_deploy_fails_the_wiring_check_when_the_site_worker_cannot_reach_the_renderer(tmp_path):
    root, env, _ = stack(tmp_path)
    env["STUB_WORKER_TO_RENDERER"] = "ERR"
    code, out = run(root, env, IMAGE)
    assert code != 0 and "FAIL  site_worker -> renderer" in out


def test_a_stopped_site_worker_is_skipped_by_the_wiring_check_not_failed(tmp_path):
    root, env, _ = stack(tmp_path)
    env["STUB_SITE_WORKER_ABSENT"] = "1"
    code, out = run(root, env, IMAGE)
    assert code == 0, out
    assert f"skip  site_worker -> renderer: {WORKER_} is not running" in out


def test_a_renderer_that_is_not_deployed_is_not_attached(tmp_path):
    root, env, log = stack(tmp_path)
    env["STUB_RENDERER_ABSENT"] = "1"
    code, out = run(root, env, "--attach-if-exists")
    assert code == 0, out
    assert "--alias renderer" not in log.read_text()


def test_the_old_hand_made_network_goes_only_when_nothing_is_on_it(tmp_path):
    root, env, log = stack(tmp_path)
    env["STUB_LEGACY_EXISTS"] = "1"
    env["STUB_LEGACY_MEMBERS"] = RENDERER_
    code, out = run(root, env, "--attach-if-exists")
    assert code == 0, out
    assert (
        f"network rm {OLD}" not in log.read_text() and "network disconnect" not in log.read_text()
    )
    assert f"{OLD} (old, hand-made) still has the renderer on it" in out
    env["STUB_LEGACY_MEMBERS"] = ""
    code, out = run(root, env, "--attach-if-exists")
    assert code == 0, out
    assert f"docker network rm {OLD}" in log.read_text()
    assert "network disconnect" not in log.read_text()  # nothing is ever pulled off a network


# --- the parts runtime check ----------------------------------------------------------------------


def test_a_deploy_proves_the_api_can_read_the_renderers_parts_runtime(tmp_path):
    root, env, log = stack(tmp_path)
    code, out = run(root, env, IMAGE)
    assert code == 0, out
    assert "ok    API -> renderer parts manifest: 74966c6664c9" in out
    assert "SITE_PARTS_HASH" not in out.replace(
        "no SITE_PARTS_HASH needed", ""
    )  # no override: silent


def test_a_hand_set_override_is_reported_and_a_stale_one_is_a_warning(tmp_path):
    root, env, _ = stack(tmp_path)
    env["STUB_PARTS_OVERRIDE"] = "74966c6664c9"
    code, out = run(root, env, IMAGE)
    assert code == 0 and "note  SITE_PARTS_HASH=74966c6664c9 is set" in out, out
    root2, env2, _ = stack(tmp_path / "second")
    env2["STUB_PARTS_OVERRIDE"] = (
        "0123456789ab"  # the value set by hand for an older renderer image
    )
    code, out = run(root2, env2, IMAGE)
    assert code == 0 and "WARN  SITE_PARTS_HASH=0123456789ab is set" in out, out
    assert "which serves 74966c6664c9: new publishes pin 0123456789ab" in out


def test_an_api_that_cannot_read_the_manifest_fails_the_wiring_check(tmp_path):
    root, env, _ = stack(tmp_path)
    env["STUB_PARTS_SEEN"] = "-"
    code, out = run(root, env, IMAGE)
    assert code != 0 and "FAIL  API -> renderer parts manifest" in out
    assert "503 parts_runtime_unavailable" in out


def test_an_api_and_a_renderer_that_disagree_about_the_runtime_fail_the_check(tmp_path):
    root, env, _ = stack(tmp_path)
    env["STUB_PARTS_SEEN"] = "0123456789ab"
    code, out = run(root, env, IMAGE)
    assert code != 0 and "API reads parts runtime 0123456789ab" in out and "74966c6664c9" in out


def test_a_renderer_image_without_a_readable_manifest_fails_the_check(tmp_path):
    root, env, _ = stack(tmp_path)
    env["STUB_PARTS_OWN"] = "ERR"
    code, out = run(root, env, IMAGE)
    assert code != 0 and "no readable parts manifest" in out


def test_an_api_image_that_predates_the_lookup_is_a_warning_not_a_failure(tmp_path):
    root, env, _ = stack(tmp_path)
    env["STUB_PARTS_OLD_API"] = "1"
    code, out = run(root, env, IMAGE)
    assert code == 0 and "WARN  could not ask luran_staging_api which parts runtime" in out, out


def test_status_shows_the_parts_runtime_line(tmp_path):
    root, env, _ = stack(tmp_path)
    code, out = run(root, env, "--status")
    assert code == 0 and "API -> renderer parts manifest: 74966c6664c9" in out


@pytest.mark.parametrize(
    "bad",
    [
        "ghcr.io/innocent98/luran-sites:latest",
        "ghcr.io/innocent98/luran-sites:main",
        "ghcr.io/innocent98/luran-sites",
        "ghcr.io/innocent98/luran-sites:sha-abc12",  # fewer than 7 hex
        "ghcr.io/innocent98/luran-sites:sha-ABCDEF1",  # not lowercase hex
        "ghcr.io/innocent98/luran-sites@sha256:abc",  # short digest
        "ghcr.io/someone-else/luran-sites:sha-abc1234",
        "evil.example/innocent98/luran-sites:sha-abc1234",
        "ghcr.io/innocent98/luran-sites:sha-abc1234 --privileged",
        "--rm",
        "-v",
    ],
)
def test_only_a_sha_tag_or_a_digest_of_our_repository_is_accepted(tmp_path, bad):
    root, env, log = stack(tmp_path)
    code, out = run(root, env, bad)
    assert code != 0 and ("refusing" in out or "unknown option" in out), out
    calls = log.read_text()
    assert (
        "up -d" not in calls and "docker pull" not in calls and "docker image inspect" not in calls
    )


def test_a_digest_reference_deploys_and_is_recorded(tmp_path):
    root, env, log = stack(tmp_path)
    ref = "ghcr.io/innocent98/luran-sites@sha256:" + "a" * 64
    code, out = run(root, env, ref)
    assert code == 0, out
    assert f"RENDERER_IMAGE={ref}" in log.read_text()
    assert ref in (root / ".renderer-deploys.log").read_text()


def test_every_compose_call_pins_the_project(tmp_path):
    root, env, log = stack(tmp_path, running=PREV)
    code, out = run(root, env, IMAGE)
    assert code == 0, out
    compose_calls = [c for c in log.read_text().splitlines() if c.startswith("docker compose")]
    assert compose_calls and all(
        c.startswith("docker compose -p luran_staging ") for c in compose_calls
    )


def test_cleanup_never_removes_the_rollback_image(tmp_path):
    # The renderer that runs now was pulled by digest and is the OLDEST image on the host: it has no tag, and it is what --rollback needs.
    keep = "ghcr.io/innocent98/luran-sites@sha256:" + "b" * 64
    root, env, log = stack(tmp_path, running=keep)
    rows = [
        f"2026-12-{20 - i:02d} 10:00:00 +0000 UTC\tghcr.io/innocent98/luran-sites\tsha-{i:07d}\tsha256:{'0' * 64}"
        for i in range(1, 8)
    ]
    rows.append(
        "2026-01-01 10:00:00 +0000 UTC\tghcr.io/innocent98/luran-sites\t<none>\tsha256:" + "b" * 64
    )
    env["STUB_IMAGES"] = "\n".join(rows) + "\n"
    code, out = run(root, env, IMAGE)
    assert code == 0, out
    assert (root / ".renderer-previous-image").read_text().strip() == keep
    removed = [
        c.split(" ", 2)[2] for c in log.read_text().splitlines() if c.startswith("docker rmi ")
    ]
    assert keep not in removed and IMAGE not in removed
    assert "ghcr.io/innocent98/luran-sites:sha-0000007" in removed  # an old unused one still goes


def test_a_garbage_previous_image_file_is_refused_on_rollback(tmp_path):
    root, env, log = stack(tmp_path, previous="evil.example/x:latest --privileged")
    code, out = run(root, env, "--rollback")
    assert code != 0 and "not a luran-sites sha tag or digest" in out
    assert "up -d" not in log.read_text()


# --- editor preview (SITE_PREVIEW_PUBLIC_KEY / SITE_PREVIEW_FRAME_ANCESTORS -> the renderer) ---
# A format-valid DUMMY public key (the stub never parses it; the real comparison runs inside the API container).
PUB_BODY = "MCowBQYDK2VwAyEA" + "Q" * 43 + "="
PUB = f"-----BEGIN PUBLIC KEY-----\\n{PUB_BODY}\\n-----END PUBLIC KEY-----\\n"
ANC = "https://app-staging.luranai.com"
BASE_LINES = [
    "COMPOSE_PROJECT_NAME=luran_staging",
    f"SITE_RENDERER_KEYS={KEY1},{KEY2}",
    f"SITE_RENDERER_REVALIDATE_SECRET={SECRET}",
    "SITE_RENDERER_REVALIDATE_URL=http://renderer:3000/api/revalidate",
    "SITES_BASE_DOMAIN=staging-sites.luranai.com",
]


def with_preview(tmp_path, *extra: str, **kw):
    return stack(tmp_path, BASE_LINES + list(extra), **kw)


def test_without_preview_settings_the_renderer_env_is_unchanged_and_no_key_check_runs(tmp_path):
    root, env, log = with_preview(tmp_path)
    code, out = run(root, env, IMAGE)
    assert code == 0, out
    assert len((root / ".env.renderer").read_text().splitlines()) == 3
    assert "PREVIEW" not in (root / ".env.renderer").read_text()
    assert "editor preview off" in out and "PREVIEW_KEYCHECK" not in log.read_text()


def test_both_preview_settings_reach_the_renderer_env_after_the_key_pair_is_checked(tmp_path):
    root, env, log = with_preview(
        tmp_path,
        f"SITE_PREVIEW_PUBLIC_KEY={PUB}",
        f"SITE_PREVIEW_FRAME_ANCESTORS={ANC} https://other.luranai.com",
    )
    code, out = run(root, env, IMAGE)
    assert code == 0, out
    renderer_env = root / ".env.renderer"
    assert renderer_env.read_text().splitlines()[3:] == [
        f"PREVIEW_PUBLIC_KEY='{PUB}'",
        f"PREVIEW_FRAME_ANCESTORS='{ANC} https://other.luranai.com'",
    ]
    assert stat.S_IMODE(renderer_env.stat().st_mode) == 0o600
    assert "PREVIEW_KEYCHECK" in log.read_text() and "editor preview ON" in out
    assert (
        PUB_BODY not in out and PUB_BODY not in log.read_text()
    )  # the key goes in on stdin, never an argument or a line of output
    assert_no_secrets(out)


@pytest.mark.parametrize(
    "extra, needle",
    [
        (
            [f"SITE_PREVIEW_PUBLIC_KEY={PUB}"],
            "SITE_PREVIEW_PUBLIC_KEY is set but SITE_PREVIEW_FRAME_ANCESTORS is not",
        ),
        (
            [f"SITE_PREVIEW_FRAME_ANCESTORS={ANC}"],
            "SITE_PREVIEW_FRAME_ANCESTORS is set but SITE_PREVIEW_PUBLIC_KEY is not",
        ),
        (
            [
                "SITE_PREVIEW_PUBLIC_KEY=-----BEGIN PRIVATE KEY-----\\nMC4CAQAwBQYDK2VwBCIEI"
                + "Z" * 30
                + "\\n-----END PRIVATE KEY-----\\n",
                f"SITE_PREVIEW_FRAME_ANCESTORS={ANC}",
            ],
            "holds a PRIVATE key",
        ),
        (
            ["SITE_PREVIEW_PUBLIC_KEY=not-a-pem", f"SITE_PREVIEW_FRAME_ANCESTORS={ANC}"],
            "not a one-line PEM public key",
        ),
    ],
)
def test_partial_or_malformed_preview_settings_are_refused_before_anything_starts(
    tmp_path, extra, needle
):
    root, env, log = with_preview(tmp_path, *extra)
    code, out = run(root, env, IMAGE)
    assert code != 0 and needle in out, out
    assert not (root / ".env.renderer").exists()
    assert "up -d" not in log.read_text()
    assert "MC4CAQAw" not in out and "Z" * 30 not in out and "not-a-pem" not in out


@pytest.mark.parametrize(
    "ancestors",
    [
        "*",
        "https://*.luranai.com",
        "http://app-staging.luranai.com",
        "https://app-staging.luranai.com/editor",
        "https://a.luranai.com,https://b.luranai.com",
        "https://app.luranai.com;frame-src",
        "https://localhost",
        "'none'",
        "https://a.luranai.com " + " ".join(f"https://h{i}.luranai.com" for i in range(5)),
    ],
)
def test_frame_ancestors_must_be_a_few_plain_https_origins(tmp_path, ancestors):
    root, env, log = with_preview(
        tmp_path, f"SITE_PREVIEW_PUBLIC_KEY={PUB}", f"SITE_PREVIEW_FRAME_ANCESTORS={ancestors}"
    )
    code, out = run(root, env, IMAGE)
    assert code != 0 and "SITE_PREVIEW_FRAME_ANCESTORS" in out, out
    assert not (root / ".env.renderer").exists() and "up -d" not in log.read_text()


def test_a_public_key_that_is_not_the_apis_pair_stops_the_deploy(tmp_path):
    root, env, log = with_preview(
        tmp_path, f"SITE_PREVIEW_PUBLIC_KEY={PUB}", f"SITE_PREVIEW_FRAME_ANCESTORS={ANC}"
    )
    code, out = run(root, env | {"STUB_KEYCHECK": "mismatch"}, IMAGE)
    assert code != 0 and "not the pair of the private key" in out
    assert not (root / ".env.renderer").exists() and "up -d" not in log.read_text()


def test_an_api_without_the_private_key_yet_warns_but_deploys(tmp_path):
    root, env, log = with_preview(
        tmp_path, f"SITE_PREVIEW_PUBLIC_KEY={PUB}", f"SITE_PREVIEW_FRAME_ANCESTORS={ANC}"
    )
    code, out = run(root, env | {"STUB_KEYCHECK": "no-private-key"}, IMAGE)
    assert code == 0 and "has no SITE_PREVIEW_PRIVATE_KEY yet" in out
    assert "PREVIEW_PUBLIC_KEY=" in (root / ".env.renderer").read_text()


def test_rollback_derives_the_preview_settings_too(tmp_path):
    root, env, log = with_preview(
        tmp_path,
        f"SITE_PREVIEW_PUBLIC_KEY={PUB}",
        f"SITE_PREVIEW_FRAME_ANCESTORS={ANC}",
        previous=PREV,
    )
    code, out = run(root, env, "--rollback")
    assert code == 0, out
    assert f"PREVIEW_FRAME_ANCESTORS='{ANC}'" in (root / ".env.renderer").read_text()
