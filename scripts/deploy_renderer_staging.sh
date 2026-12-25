#!/usr/bin/env bash
# Path-independent: it cd's to its own parent directory, so it works wherever the stack lives; it requires COMPOSE_PROJECT_NAME=luran_staging in .env.
# Deploy (or roll back, or stop) the Luran sites renderer on STAGING. Run on the VPS, in the staging stack directory (/opt/luran-staging), as the
# user that runs docker. Nothing here prints a secret: it reports variable NAMES, pass/fail and HTTP status codes only.
#
#   scripts/deploy_renderer_staging.sh ghcr.io/innocent98/luran-sites:sha-<short git sha>     deploy that image
#   scripts/deploy_renderer_staging.sh ghcr.io/innocent98/luran-sites@sha256:<digest>          ...or by digest (what CI prints: the exact tested bytes)
#   Only those two shapes are accepted; anything else, or an argument starting with '-', is refused before anything runs.
#   scripts/deploy_renderer_staging.sh --rollback                                   back to the image that ran before the last deploy
#   scripts/deploy_renderer_staging.sh --stop                                       stop the renderer (visitors then get 502 from nginx; the API is unaffected)
#   scripts/deploy_renderer_staging.sh --status                                     what is running, its health, and the network checks (API <-> renderer, site_worker -> renderer)
#   scripts/deploy_renderer_staging.sh --attach-if-exists                           repair command: put the API, the site_worker (and a running renderer) on the private link if any is off it.
#                                                                                   Normally NOT NEEDED: docker-compose.prod.yml declares the link on the api and the site_worker services,
#                                                                                   so every recreate of either keeps it. Needed once, after the first API deploy that carries that file, to
#                                                                                   move a renderer that was started on the old hand-made network, and to join a site_worker that was created
#                                                                                   before the file put it on the link (CD runs it after each staging deploy once cd.yml reaches main)
#
# What a deploy does, in order (each step stops the script on failure, and a failed start rolls back by itself):
#   1. guards: this is the luran_staging project; the files and the three settings it derives from .env are present and well formed
#   2. writes .env.renderer (mode 600) from .env: RENDERER_KEY = first entry of SITE_RENDERER_KEYS, REVALIDATE_SECRET = SITE_RENDERER_REVALIDATE_SECRET,
#      SITES_DOMAIN = SITES_BASE_DOMAIN. One source of truth: the API and the renderer cannot disagree.
#      Editor preview (optional, all or nothing): SITE_PREVIEW_PUBLIC_KEY -> PREVIEW_PUBLIC_KEY and SITE_PREVIEW_FRAME_ANCESTORS (space separated
#      https origins of the dashboard) -> PREVIEW_FRAME_ANCESTORS. Only one of the two is a refusal; neither is how it ran before. The public key
#      is checked against the private key the running API signs with (a mismatch would fail every preview). No key is ever printed.
#   3. gets the image (already loaded, or `docker pull`), records the image that is running now for --rollback
#   4. checks the private link has only the API, the site_worker and the renderer on it, then `up -d --no-deps renderer`: only the renderer is
#      touched, never the API, workers or databases. The renderer is internet-facing, so it is NOT on the stack's default network (redis and
#      qdrant have no password there): it shares luran_staging_renderer_link with the API and the site_worker (the job that pushes cache
#      purges to http://renderer:3000/api/revalidate) and nothing else. Compose creates and owns that
#      network (docker-compose.prod.yml); this script never creates it by hand, because compose refuses a network it did not create.
#   5. waits for the image's own health check, then proves the wiring from inside the stack: API -> renderer health; site_worker -> renderer
#      health (the purge path; skipped with a note if the site_worker is not running); renderer -> API with
#      its key (a 401 means the key does not match SITE_RENDERER_KEYS); and API -> the renderer's parts runtime manifest, the value a
#      publish of a chat-built site pins (SITE_PARTS_HASH is not needed; if it is set it wins, and the check says so when it differs)
set -euo pipefail

cd "$(dirname "$0")/.."
PROJECT_EXPECTED="luran_staging"
NAME="${PROJECT_EXPECTED}_renderer"
API="${PROJECT_EXPECTED}_api"
SITE_WORKER="${PROJECT_EXPECTED}_site_worker"    # the arq worker whose deliver_site_revalidation job POSTs cache purges to the renderer
NET="${PROJECT_EXPECTED}_renderer_link"          # declared by docker-compose.prod.yml (compose owns it)
LEGACY_NET="${PROJECT_EXPECTED}_renderer_net"    # made by hand by older versions of this script; removed once empty
PREV_FILE=".renderer-previous-image"
ENV_FILE=".env"
RENDERER_ENV=".env.renderer"
DEPLOY_LOG=".renderer-deploys.log"
# -p pins the project: a stray COMPOSE_PROJECT_NAME in the caller's shell can never point these commands at another stack.
DC=(docker compose -p "$PROJECT_EXPECTED" --env-file "$ENV_FILE" -f docker-compose.prod.yml -f docker-compose.renderer.yml)
IMAGE_RE='^ghcr\.io/innocent98/luran-sites(:sha-[0-9a-f]{7,40}|@sha256:[0-9a-f]{64})$'
valid_image() { printf '%s' "$1" | grep -Eq "$IMAGE_RE"; }

say()  { printf '%s\n' "$*"; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

# env_get NAME: the value of NAME in .env without executing the file (values can hold $ and quotes). Empty if absent.
env_get() {
  local line v
  line="$(grep -E "^[[:space:]]*${1}=" "$ENV_FILE" | tail -1 || true)"
  v="${line#*=}"
  v="${v%$'\r'}"
  case "$v" in \"*\") v="${v#\"}"; v="${v%\"}";; \'*\') v="${v#\'}"; v="${v%\'}";; esac
  printf '%s' "$v"
}

guards() {
  [ -f "$ENV_FILE" ] || die "$ENV_FILE not found in $(pwd): run this from the staging stack directory"
  [ -f docker-compose.renderer.yml ] || die "docker-compose.renderer.yml is not in $(pwd) (copy it by hand: scp docker-compose.renderer.yml <user>@<vps>:/opt/luran-staging/)"
  [ "$(env_get COMPOSE_PROJECT_NAME)" = "$PROJECT_EXPECTED" ] || die "COMPOSE_PROJECT_NAME in $ENV_FILE is not $PROJECT_EXPECTED: this script is staging-only"
  docker ps --format '{{.Names}}' | grep -qx "$API" || die "$API is not running: deploy the API stack first"
}

# Run inside the API container (stdin: the public key as it is in .env). Prints one word, never a key.
PREVIEW_KEYCHECK_PY='# PREVIEW_KEYCHECK
import os, sys
from cryptography.hazmat.primitives import serialization as s
raw = os.environ.get("SITE_PREVIEW_PRIVATE_KEY", "").strip().replace("\\n", "\n")
if not raw:
    print("no-private-key"); sys.exit(0)
try:
    pub = sys.stdin.read().strip().replace("\\n", "\n")
    f = lambda k: k.public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)
    mine = s.load_pem_private_key(raw.encode(), password=None).public_key()
    print("match" if f(mine) == f(s.load_pem_public_key(pub.encode())) else "mismatch")
except Exception:
    print("unreadable")'

derive_env() {
  local keys first secret domain url problems=0 pub anc origin n=0 keycheck
  keys="$(env_get SITE_RENDERER_KEYS)"; first="${keys%%,*}"; first="${first// /}"
  secret="$(env_get SITE_RENDERER_REVALIDATE_SECRET)"
  domain="$(env_get SITES_BASE_DOMAIN)"; domain="$(printf '%s' "$domain" | tr 'A-Z' 'a-z')"
  url="$(env_get SITE_RENDERER_REVALIDATE_URL)"
  [ "${#first}" -ge 32 ]  || { say "  MISSING/SHORT in $ENV_FILE: SITE_RENDERER_KEYS (first entry needs 32+ characters: openssl rand -hex 32)"; problems=1; }
  [ "${#secret}" -ge 32 ] || { say "  MISSING/SHORT in $ENV_FILE: SITE_RENDERER_REVALIDATE_SECRET (32+ characters: openssl rand -hex 32)"; problems=1; }
  [ "$first" != "$secret" ] || { say "  SITE_RENDERER_KEYS (first entry) and SITE_RENDERER_REVALIDATE_SECRET must be different values"; problems=1; }
  printf '%s' "$domain" | grep -Eq '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$' \
    || { say "  MISSING/INVALID in $ENV_FILE: SITES_BASE_DOMAIN (a bare hostname, e.g. staging-sites.luranai.com)"; problems=1; }
  case "$domain" in *beyrictech.com) say "  SITES_BASE_DOMAIN must not be beyrictech.com (decision: never used for tenant sites)"; problems=1;; esac
  [ "$url" = "http://renderer:3000/api/revalidate" ] \
    || say "  WARNING: SITE_RENDERER_REVALIDATE_URL is not http://renderer:3000/api/revalidate (the API would purge the renderer another way, or not at all)"
  # Editor preview: both or neither. Anything else is refused before a file is written or a container touched.
  pub="$(env_get SITE_PREVIEW_PUBLIC_KEY)"; anc="$(env_get SITE_PREVIEW_FRAME_ANCESTORS)"
  if [ -n "$pub" ] || [ -n "$anc" ]; then
    [ -n "$pub" ] || { say "  SITE_PREVIEW_FRAME_ANCESTORS is set but SITE_PREVIEW_PUBLIC_KEY is not: previews would be framed but never verified (set both, or neither)"; problems=1; }
    [ -n "$anc" ] || { say "  SITE_PREVIEW_PUBLIC_KEY is set but SITE_PREVIEW_FRAME_ANCESTORS is not: no page could frame a preview (set both, or neither)"; problems=1; }
    if [ -n "$pub" ]; then
      if printf '%s' "$pub" | grep -q 'PRIVATE'; then
        say "  SITE_PREVIEW_PUBLIC_KEY holds a PRIVATE key: it must be the public half (SITE_PREVIEW_PRIVATE_KEY stays in the API only). Rotate that key pair."; problems=1
      elif ! printf '%s' "$pub" | grep -Eq '^-----BEGIN PUBLIC KEY-----(\\n[A-Za-z0-9+/=]+)+\\n-----END PUBLIC KEY-----(\\n)?$'; then
        say "  SITE_PREVIEW_PUBLIC_KEY is not a one-line PEM public key (-----BEGIN PUBLIC KEY-----, newlines written as backslash-n): generate it with scripts/gen_site_preview_keypair.py"; problems=1
      fi
    fi
    if [ -n "$anc" ]; then
      set -f
      for origin in $anc; do
        n=$((n+1))
        printf '%s' "$origin" | grep -Eq '^https://[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:[0-9]{1,5})?$' \
          || { say "  SITE_PREVIEW_FRAME_ANCESTORS: entry $n is not an https origin like https://app.example.com (no wildcard, path, comma or quote; separate entries with spaces)"; problems=1; }
      done
      set +f
      [ "$n" -le 5 ] || { say "  SITE_PREVIEW_FRAME_ANCESTORS: more than 5 origins"; problems=1; }
    fi
  fi
  [ "$problems" = 0 ] || die "fix the names above in the staging env (encrypted .env.staging.enc, through the env PR), redeploy the API, then run this again"
  if [ -n "$pub" ]; then
    keycheck="$(printf '%s' "$pub" | docker exec -i "$API" python -c "$PREVIEW_KEYCHECK_PY" 2>/dev/null || true)"
    case "$keycheck" in
      match) ;;
      mismatch) die "SITE_PREVIEW_PUBLIC_KEY is not the pair of the private key $API signs previews with (every preview would fail verification): put the two lines from one gen_site_preview_keypair.py run in the env, redeploy the API, then run this again";;
      unreadable) die "SITE_PREVIEW_PUBLIC_KEY or the API's SITE_PREVIEW_PRIVATE_KEY is not a readable Ed25519 key";;
      no-private-key) say "  WARNING: $API has no SITE_PREVIEW_PRIVATE_KEY yet (redeploy the API with the env): previews will answer 503 until it does";;
      *) say "  WARNING: could not compare the preview keys inside $API; check them by hand";;
    esac
  fi
  ( umask 077
    printf 'RENDERER_KEY=%s\nREVALIDATE_SECRET=%s\nSITES_DOMAIN=%s\n' "$first" "$secret" "$domain"
    # Single quotes: compose's env_file keeps them literal (no $ expansion, no \n turned into a newline). Both values passed validation above.
    [ -z "$pub" ] || printf "PREVIEW_PUBLIC_KEY='%s'\nPREVIEW_FRAME_ANCESTORS='%s'\n" "$pub" "$anc"
  ) > "$RENDERER_ENV"
  chmod 600 "$RENDERER_ENV"
  say "  wrote $RENDERER_ENV (mode 600): RENDERER_KEY, REVALIDATE_SECRET, SITES_DOMAIN=$domain"
  if [ -n "$pub" ]; then say "  editor preview ON: PREVIEW_PUBLIC_KEY (the API's key pair, verified), PREVIEW_FRAME_ANCESTORS=$anc"
  else say "  editor preview off (no SITE_PREVIEW_PUBLIC_KEY / SITE_PREVIEW_FRAME_ANCESTORS in $ENV_FILE): previews answer \"not authorised\"; published sites are unaffected"; fi
}

current_image() { docker inspect --format '{{.Config.Image}}' "$NAME" 2>/dev/null || true; }

wait_healthy() {
  local state
  for _ in $(seq 1 40); do
    state="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$NAME" 2>/dev/null || echo missing)"
    [ "$state" = healthy ] && return 0
    [ "$(docker inspect --format '{{.State.Running}}' "$NAME" 2>/dev/null || echo false)" = true ] || return 1
    sleep "${RENDERER_POLL_SECONDS:-3}"   # seconds between health polls (tests set it to 0)
  done
  return 1
}

# Run inside the API and the site_worker containers (same image, so python is there): the renderer's liveness URL by its compose name.
RENDERER_HEALTH_PY="import urllib.request,sys
try:
    print(urllib.request.urlopen(urllib.request.Request('http://renderer:3000/api/health'),timeout=5).status)
except Exception as e:
    print(getattr(e,'code','ERR'))"

# Every direction of the stack's internal wiring, from inside the containers. Prints status codes only.
network_checks() {
  local rc=0 code running
  code="$(docker exec "$API" python -c "$RENDERER_HEALTH_PY" 2>/dev/null || echo ERR)"
  if [ "$code" = 200 ]; then say "  ok    API -> renderer (http://renderer:3000/api/health): 200"; else say "  FAIL  API -> renderer: $code"; rc=1; fi
  # The site_worker is the service that delivers cache purges (POST http://renderer:3000/api/revalidate). Off the link, `renderer` does not
  # resolve there and every purge is retried for about 5 minutes, then dropped: a publish or an unpublish shows only when the 60 s cache lapses.
  running="$(docker ps --format '{{.Names}}' | tr '\n' ' ')"   # no `grep -q` in a pipe: it can SIGPIPE docker and trip pipefail
  if [[ " $running " == *" $SITE_WORKER "* ]]; then
    code="$(docker exec "$SITE_WORKER" python -c "$RENDERER_HEALTH_PY" 2>/dev/null || echo ERR)"
    if [ "$code" = 200 ]; then say "  ok    site_worker -> renderer (http://renderer:3000/api/health): 200"
    else say "  FAIL  site_worker -> renderer: $code (off the link? run: bash scripts/deploy_renderer_staging.sh --attach-if-exists)"; rc=1; fi
  else
    say "  skip  site_worker -> renderer: $SITE_WORKER is not running"
  fi
  # The renderer's own env carries the key; it is read inside the container and never printed. An unmapped host answers 404, a wrong key 401.
  code="$(docker exec "$NAME" node -e "
fetch(process.env.LURAN_API_BASE+'/public/sites/by-host?host=network-check.invalid',{headers:{'X-Renderer-Key':process.env.RENDERER_KEY}})
  .then(r=>console.log(r.status),()=>console.log('ERR'))" 2>/dev/null || echo ERR)"
  case "$code" in
    404|200) say "  ok    renderer -> API with its key (by-host): $code (the key is accepted)";;
    401)     say "  FAIL  renderer -> API: 401, the renderer's key is not in SITE_RENDERER_KEYS on the API (API not redeployed with the new env?)"; rc=1;;
    *)       say "  FAIL  renderer -> API: $code"; rc=1;;
  esac
  parts_check || rc=1
  return "$rc"
}

# Run inside the API container: what the API itself would pin on a publish. Prints two lines, never a secret.
PARTS_CHECK_PY='# PARTS_CHECK
from app.core.config import settings
from app.site_builder import parts_runtime as p
print("override=" + ((settings.SITE_PARTS_HASH or "").strip() or "-"))
print("seen=" + (p.renderer_hash() or "-"))'

# The parts runtime the API would pin (what a publish of a chat-built site needs), against the one the renderer image really serves.
parts_check() {
  local out override seen own
  own="$(docker exec "$NAME" node -e "console.log(require('/app/public/parts/manifest.json').current)" 2>/dev/null || echo ERR)"
  out="$(docker exec "$API" python -c "$PARTS_CHECK_PY" 2>/dev/null || true)"
  override="$(printf '%s\n' "$out" | sed -n 's/^override=//p')"; seen="$(printf '%s\n' "$out" | sed -n 's/^seen=//p')"
  if [ -z "$override$seen" ]; then
    say "  WARN  could not ask $API which parts runtime it would pin (an API image older than the renderer-manifest lookup?): SITE_PARTS_HASH decides there"
    return 0
  fi
  if [ "$seen" = "-" ]; then
    say "  FAIL  API -> renderer parts manifest: the API cannot read it, so publishing a chat-built site answers 503 parts_runtime_unavailable (unless SITE_PARTS_HASH is set)"
    return 1
  fi
  case "$own" in [0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]) ;; *)
    say "  FAIL  the renderer image has no readable parts manifest ($own)"; return 1;; esac
  if [ "$seen" != "$own" ]; then
    say "  FAIL  API reads parts runtime $seen from the renderer, but the renderer image says $own"
    return 1
  fi
  say "  ok    API -> renderer parts manifest: $seen (the runtime a publish pins; no SITE_PARTS_HASH needed)"
  if [ "$override" != "-" ]; then
    if [ "$override" = "$own" ]; then
      say "  note  SITE_PARTS_HASH=$override is set in the API env: it wins over the renderer. Remove it from the staging env and the API follows the renderer by itself"
    else
      say "  WARN  SITE_PARTS_HASH=$override is set in the API env and wins over the renderer, which serves $own: new publishes pin $override. Remove SITE_PARTS_HASH from the staging env"
    fi
  fi
  return 0
}

# The renderer's private link ($NET). docker-compose.prod.yml declares it on the `api` and `site_worker` services and
# docker-compose.renderer.yml puts the renderer on it, so COMPOSE creates it, owns it, and re-joins the API and the site_worker to it on
# every recreate: there is nothing to re-attach. It is a plain bridge shared with the API (alias `api`), the site_worker (the purge
# sender) and the renderer, and this function FAILS if any other container is on it, because a
# hand-run `docker network connect` of redis or qdrant would undo the isolation without any DNS name changing.
# This function never creates the network (compose refuses one it did not create, which would break every CD deploy) and never
# disconnects anything. What it repairs, each by `docker network connect` (no restart):
#   - the API or the site_worker is off the link: the running container was created before docker-compose.prod.yml declared the link;
#     a stopped site_worker is joined too (`docker network connect` works on a stopped container); one that does not exist is skipped;
#   - a renderer is running, but only on the old hand-made network $LEGACY_NET: it is added to the link (the next renderer deploy
#     recreates it on the link alone). That old network is removed only once nothing is on it.
ensure_network() {
  local members name
  if ! docker network inspect "$NET" >/dev/null 2>&1; then
    say "  network $NET: does not exist yet (compose creates it with the API stack or the renderer); nothing to attach"
    return 0
  fi
  members="$(docker network inspect --format '{{range .Containers}}{{.Name}} {{end}}' "$NET" 2>/dev/null || true)"
  for name in $members; do
    case "$name" in
      "$API"|"$SITE_WORKER"|"$NAME") ;;
      *) die "container $name is on $NET but must not be (docker network disconnect $NET $name): the renderer is internet-facing and may share a network with the API and the site_worker only";;
    esac
  done
  case " $members " in
    *" $API "*) say "  network $NET: $API attached";;
    *) docker network connect --alias api "$NET" "$API" >/dev/null; say "  network $NET: attached $API (alias api; compose does this itself whenever it creates the API)";;
  esac
  if docker inspect "$SITE_WORKER" >/dev/null 2>&1; then
    case " $members " in
      *" $SITE_WORKER "*) say "  network $NET: $SITE_WORKER attached";;
      *) docker network connect "$NET" "$SITE_WORKER" >/dev/null; say "  network $NET: attached $SITE_WORKER (compose does this itself whenever it creates the site_worker)";;
    esac
  else
    say "  network $NET: $SITE_WORKER does not exist; nothing to attach"
  fi
  if docker inspect "$NAME" >/dev/null 2>&1; then
    case " $members " in
      *" $NAME "*) say "  network $NET: $NAME attached";;
      *) docker network connect --alias renderer "$NET" "$NAME" >/dev/null; say "  network $NET: attached $NAME (alias renderer; the next renderer deploy puts it on the link alone)";;
    esac
  fi
  if docker network inspect "$LEGACY_NET" >/dev/null 2>&1; then
    if [ -z "$(docker network inspect --format '{{range .Containers}}{{.Name}} {{end}}' "$LEGACY_NET" 2>/dev/null || true)" ]; then
      docker network rm "$LEGACY_NET" >/dev/null 2>&1 && say "  network $LEGACY_NET (old, hand-made, empty): removed" || true
    else
      say "  network $LEGACY_NET (old, hand-made) still has the renderer on it: it goes when the renderer is next deployed with this script"
    fi
  fi
}

start_image() { # start_image <image>
  export RENDERER_IMAGE="$1"
  "${DC[@]}" up -d --no-deps renderer
}

case "${1:-}" in
  --status)
    say "image:  $(current_image)"
    say "health: $(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$NAME" 2>/dev/null || echo 'not running')"
    network_checks || true
    exit 0;;
  --attach-if-exists)
    guards; ensure_network; exit 0;;
  --stop)
    guards; export RENDERER_IMAGE="${RENDERER_IMAGE:-$(current_image)}"; [ -n "$RENDERER_IMAGE" ] || die "no renderer container to stop"
    "${DC[@]}" stop renderer; say "renderer stopped (docker start $NAME to bring it back)"; exit 0;;
  --rollback)
    guards; [ -s "$PREV_FILE" ] || die "no previous image recorded ($PREV_FILE): nothing to roll back to"
    PREV="$(cat "$PREV_FILE")"; valid_image "$PREV" || die "$PREV_FILE holds something that is not a luran-sites sha tag or digest: refusing"
    say "rolling back to $PREV"
    derive_env; ensure_network; docker image inspect "$PREV" >/dev/null 2>&1 || docker pull "$PREV"
    start_image "$PREV"; wait_healthy || { "${DC[@]}" logs --tail=40 renderer >&2 || true; die "the previous image did not become healthy either"; }
    ensure_network; network_checks; say "rolled back to $PREV"; exit 0;;
  ""|-h|--help) sed -n '2,/^set -euo pipefail/{/^set -euo pipefail/!p;}' "$0"; exit 2;;
esac

IMAGE="$1"
case "$IMAGE" in -*) die "unknown option $IMAGE (see --help)";; esac
valid_image "$IMAGE" || die "refusing '$IMAGE': give ghcr.io/innocent98/luran-sites:sha-<7 to 40 hex chars of the git commit> or ghcr.io/innocent98/luran-sites@sha256:<64 hex> (no moving tags, no other repositories)"

say "1. guards"; guards; say "  ok: project $PROJECT_EXPECTED, $API running"
say "2. renderer settings (derived from the API's, no new secret names)"; derive_env
say "3. image $IMAGE"
if docker image inspect "$IMAGE" >/dev/null 2>&1; then say "  already on this host (loaded or pulled earlier)"
else
  docker pull "$IMAGE" >/dev/null 2>&1 || die "cannot pull $IMAGE. Either log in once (docker login ghcr.io -u <github user> with a read:packages token) or load it from a tarball: docker load < luran-sites.tar.gz"
  say "  pulled"
fi
PREV="$(current_image)"; if [ -n "$PREV" ] && [ "$PREV" != "$IMAGE" ]; then printf '%s\n' "$PREV" > "$PREV_FILE"; say "  previous image recorded for --rollback: $PREV"; fi

say "4. private link, then up -d --no-deps renderer"
ensure_network
start_image "$IMAGE"
ensure_network
say "5. waiting for health (up to 2 minutes)"
if ! wait_healthy; then
  "${DC[@]}" logs --tail=40 renderer >&2 || true
  if [ -n "${PREV:-}" ] && [ "$PREV" != "$IMAGE" ]; then
    say "NOT healthy: rolling back to $PREV"; start_image "$PREV"; wait_healthy && say "rolled back; the renderer is running $PREV" || say "the previous image is not healthy either"
  else
    "${DC[@]}" stop renderer || true; say "NOT healthy and nothing to roll back to: stopped the renderer so it does not restart-loop"
  fi
  die "deploy failed (the lines above are the renderer's own log: a refusal names the settings it did not like)"
fi
say "  healthy"
DIGEST="$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$IMAGE" 2>/dev/null | head -1 || true)"
printf '%s\t%s\t%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$IMAGE" "${DIGEST:-no-registry-digest}" >> "$DEPLOY_LOG"
say "  recorded in $DEPLOY_LOG: ${DIGEST:-no registry digest (image was loaded from a tarball)}"
say "6. internal wiring"
network_checks || die "the renderer is healthy but the internal wiring is not (see above); run --rollback or fix the env"

# Keep disk bounded: the running image, the image --rollback needs, and the three newest renderer images are kept; the rest go.
# Never touches an image a container uses or the one named in $PREV_FILE (a digest-pulled image has no tag, so it is named repo@digest).
KEEP="$(docker ps -a --format '{{.Image}}' 2>/dev/null || true)
$(cat "$PREV_FILE" 2>/dev/null || true)
$IMAGE"
{ docker images --digests --format '{{.CreatedAt}}\t{{.Repository}}\t{{.Tag}}\t{{.Digest}}' 2>/dev/null | awk -F'\t' '$2=="ghcr.io/innocent98/luran-sites" || $2=="luran-sites"' | sort -r | tail -n +4 \
    | awk -F'\t' '{ if ($3=="<none>") print $2"@"$4; else print $2":"$3 }' || true; } | while read -r old; do
  printf '%s\n' "$KEEP" | grep -qxF "$old" || docker rmi "$old" >/dev/null 2>&1 || true
done
say "DONE: $NAME is running $IMAGE"
say "Next: smoke test from your laptop (luran-sites repo): SMOKE_SITES_DOMAIN=$(env_get SITES_BASE_DOMAIN) deploy/smoke-staging.sh"
