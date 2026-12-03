#!/usr/bin/env bash
# Container checks for the deployment package. Needs Docker, the built Mini App (webapp/) and
# the /healthz route in the tree being built. Dummy configuration only; offline mode; no real
# credential and no network call to Telegram.
#
#   deploy/verify_container.sh [CONTEXT_DIR]       # default: the repository root
#   PREFIX=plantnurse-t41 deploy/verify_container.sh
#
# Every image, container, network and volume it creates starts with $PREFIX and is removed on exit.
# Checks: image builds; runs as UID 10001; no node, npm or compilers; healthy in offline mode;
# supervisor (fault hook ends the scheduler, non-zero exit, Docker restarts it, healthy again;
# the hook does nothing in production); a second container on the same data exits with the lock
# message while the first keeps running; backup, restore and doctor run inside the image;
# no secret and no .env in the image.
set -euo pipefail

PREFIX="${PREFIX:-plantnurse-check}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CTX="${1:-$(cd "$HERE/.." && pwd)}"
PORT="${CHECK_PORT:-18087}"
IMG="$PREFIX-image:test"
WORK="$(mktemp -d)"
FAILED=0
# A dummy token with the shape of a real one; it exists only in this script and the temp .env.
TOKEN="123456789:$(printf 'AbCdEfGhIj%.0s' 1 2 3)AbCde"  # built at run time: no token-shaped string in the repository
COMPOSE=(docker compose -p "$PREFIX" -f "$CTX/compose.yaml" -f "$WORK/override.yaml")

pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; FAILED=1; }

cleanup() {
  "${COMPOSE[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
  docker rm -f "$PREFIX-second" "$PREFIX-doctor" >/dev/null 2>&1 || true
  # data is owned by UID 10001: remove it the same way it was made
  docker run --rm --user 0 --entrypoint sh -v "$WORK:/work" "$IMG" -c 'rm -rf /work/data' >/dev/null 2>&1 || true
  docker rmi -f "$IMG" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

write_env() {  # $1 = ENV value
  cat > "$WORK/.env" <<EOF
ENV=$1
TELEGRAM_BOT_TOKEN=$TOKEN
TELEGRAM_BOT_USERNAME=check_plant_bot
ADMIN_USER_ID=100001
ANTHROPIC_API_KEY=dummy-anthropic-key-for-checks
TELEGRAM_OFFLINE=1
DATA_DIR=/data
WEB_PORT=8080
LOG_LEVEL=INFO
EOF
}

# Python one-liners run inside the container (the image has no curl).
http_status() {  # $1 = method, $2 = path -> prints the HTTP status
  docker exec "$CID" python -c "
import sys, urllib.request, urllib.error
req = urllib.request.Request('http://127.0.0.1:8080' + sys.argv[2], method=sys.argv[1], data=b'' if sys.argv[1] == 'POST' else None)
try:
    print(urllib.request.urlopen(req, timeout=5).status)
except urllib.error.HTTPError as e:
    print(e.code)
" "$1" "$2" 2>/dev/null || echo "none"
}

wait_for() {  # $1 = seconds, rest = command
  local limit="$1"; shift
  for _ in $(seq 1 "$limit"); do if "$@" >/dev/null 2>&1; then return 0; fi; sleep 1; done
  return 1
}
health_ok() { [ "$(http_status GET /healthz)" = "200" ]; }
docker_healthy() { [ "$(docker inspect -f '{{.State.Health.Status}}' "$CID")" = "healthy" ]; }
restarts() { docker inspect -f '{{.RestartCount}}' "$CID"; }

# ---------------------------------------------------------------- build
echo "== build ($CTX)"
docker build -q -t "$IMG" "$CTX" >/dev/null && pass "the image builds" || { fail "the image does not build"; exit 1; }

UID_OUT="$(docker run --rm --entrypoint id "$IMG")"
case "$UID_OUT" in uid=10001*) pass "runs as UID 10001 ($UID_OUT)";; *) fail "wrong user: $UID_OUT";; esac
MISSING="$(docker run --rm --entrypoint sh "$IMG" -c 'for c in node npm npx gcc cc make uv curl; do command -v $c; done' || true)"
if [ -z "$MISSING" ]; then pass "no node, npm, compiler, uv or curl in the image"; else fail "found in image: $MISSING"; fi
ENVSCAN="$(docker image inspect -f '{{json .Config.Env}}' "$IMG")"
if echo "$ENVSCAN" | grep -qiE 'TOKEN|API_KEY|SECRET'; then fail "secret-like variable baked into the image environment"; else pass "no secret-like variable in the image environment"; fi
if docker run --rm --entrypoint sh "$IMG" -c 'find / -xdev \( -name ".env" -o -name ".env.*" \) ! -name ".env.example" 2>/dev/null | grep .' >/dev/null; then
  fail "a .env file is inside the image"; else pass "no .env file in the image"; fi
if docker history --no-trunc "$IMG" | grep -qE "$TOKEN|dummy-anthropic-key"; then fail "a dummy secret appears in the image history"; else pass "no secret in the image history"; fi

# ---------------------------------------------------------------- start (ENV=dev, offline)
echo "== start"
mkdir -p "$WORK/data"
write_env dev
cat > "$WORK/override.yaml" <<EOF
services:
  plantnurse:
    image: $IMG
    pull_policy: never
    build: !reset null
    env_file: !override
      - $WORK/.env
    volumes: !override
      - $WORK/data:/data
    ports: !override
      - "127.0.0.1:$PORT:8080"
EOF
docker run --rm --user 0 --entrypoint chown -v "$WORK/data:/data" "$IMG" 10001:10001 /data
"${COMPOSE[@]}" config -q && pass "docker compose config accepts compose.yaml"
"${COMPOSE[@]}" up -d >/dev/null
CID="$("${COMPOSE[@]}" ps -q plantnurse)"
if wait_for 90 health_ok; then pass "/healthz is 200 inside the container (offline mode)"; else fail "/healthz never became green"; docker logs "$CID" | tail -20; fi
if wait_for 120 docker_healthy; then pass "Docker reports the container healthy"; else fail "container not healthy: $(docker inspect -f '{{json .State.Health}}' "$CID")"; fi
PUBLISHED="$(docker port "$CID" 8080/tcp)"
case "$PUBLISHED" in "127.0.0.1:$PORT") pass "the port is published on 127.0.0.1 only ($PUBLISHED)";; *) fail "port published as: $PUBLISHED";; esac
RP="$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}} init={{.HostConfig.Init}}' "$CID")"
[ "$RP" = "unless-stopped init=true" ] && pass "restart policy and init: $RP" || fail "restart policy: $RP"
LOCK_OWNER="$(docker exec "$CID" ls -ln /data/plantnurse.lock | awk '{print $3}')"
[ "$LOCK_OWNER" = "10001" ] && pass "the lock file exists on /data, owned by 10001" || fail "lock file owner: $LOCK_OWNER"

# ---------------------------------------------------------------- the Mini App inside the image
# The image must carry the built frontend where WEBAPP_DIST_DIR points, and the web package, once
# listed in PACKAGES, must serve it with the CSP and without X-Frame-Options. Checked in-process
# (ASGI) in a scratch DATA_DIR so the running container's data is not touched.
echo "== Mini App in the image"
set +e
WEB_OUT="$(docker exec -i -e DATA_DIR=/tmp/webcheck "$CID" python - 2>&1 <<'PYEOF'
import asyncio, httpx
from plantnurse.app import build_app
from plantnurse.clock import SystemClock
from plantnurse.config import Settings

async def main() -> None:
    app = build_app(Settings(_env_file=None), SystemClock(), None, None, packages=["plantnurse.web"])
    transport = httpx.ASGITransport(app=app.asgi, client=("127.0.0.1", 1))
    async with httpx.AsyncClient(transport=transport, base_url="http://app") as client:
        page = await client.get("/app/")
        health = await client.get("/healthz")
    for name, r in (("app", page), ("healthz", health)):
        h = r.headers
        print(name, r.status_code, "csp-frame-ancestors" if "frame-ancestors https://web.telegram.org" in h.get("content-security-policy", "") else "no-csp",
              "xfo" if "x-frame-options" in h else "no-xfo", h.get("cache-control", ""))
    await app.container.db.close()

asyncio.run(main())
PYEOF
)"
set -e
echo "$WEB_OUT" | sed 's/^/      /'
echo "$WEB_OUT" | grep -q '^app 200 csp-frame-ancestors no-xfo no-store' && pass "/app/ serves the built index.html with the CSP, no X-Frame-Options, no-store" || fail "/app/ check failed"
echo "$WEB_OUT" | grep -q '^healthz [0-9]* csp-frame-ancestors no-xfo no-store' && pass "/healthz carries the same headers" || fail "/healthz headers check failed"
docker exec "$CID" sh -c 'ls /srv/plantnurse/webapp/dist/index.html' >/dev/null 2>&1 && pass "webapp/dist/index.html is in the image" || fail "no built frontend in the image"

# ---------------------------------------------------------------- supervisor, from outside
echo "== supervisor (ENV=dev)"
BEFORE="$(restarts)"; SINCE="$(date +%s)"
STATUS="$(http_status POST /__dev/fault/scheduler)"
[ "$STATUS" = "202" ] && pass "fault hook answered 202" || fail "fault hook answered $STATUS"
if wait_for 60 bash -c "[ \"\$(docker inspect -f '{{.RestartCount}}' $CID)\" -gt $BEFORE ]"; then
  pass "Docker restarted the container (restart count $BEFORE -> $(restarts))"
else fail "restart count did not increase"; fi
EXITCODE="$(docker events --since "$SINCE" --until "$(( $(date +%s) + 1 ))" --filter "container=$CID" --filter event=die --format '{{.Actor.Attributes.exitCode}}' | head -1)"
[ -n "$EXITCODE" ] && [ "$EXITCODE" != "0" ] && pass "the process exited non-zero (exit code $EXITCODE)" || fail "exit code was '$EXITCODE'"
if wait_for 90 health_ok; then pass "/healthz is green again after the restart"; else fail "/healthz not green after restart"; fi
docker logs "$CID" 2>&1 | grep -q "a loop ended" && pass "the log says a loop ended" || fail "no 'a loop ended' line in the log"

echo "== production: the hook does nothing"
write_env production
"${COMPOSE[@]}" up -d --force-recreate >/dev/null
CID="$("${COMPOSE[@]}" ps -q plantnurse)"
wait_for 90 health_ok || fail "production container not green"
BEFORE="$(restarts)"
STATUS="$(http_status POST /__dev/fault/scheduler)"
[ "$STATUS" = "404" ] && pass "ENV=production: the fault hook answers 404" || fail "ENV=production: the fault hook answered $STATUS"
sleep 8
[ "$(restarts)" = "$BEFORE" ] && health_ok && pass "ENV=production: nothing ended, still healthy" || fail "ENV=production: the container was disturbed"

# ---------------------------------------------------------------- single instance
echo "== single instance"
set +e
SECOND_OUT="$(docker run --rm --name "$PREFIX-second" --env-file "$WORK/.env" -v "$WORK/data:/data" "$IMG" 2>&1)"
SECOND_CODE=$?
set -e
[ "$SECOND_CODE" != "0" ] && pass "the second container exited non-zero (exit code $SECOND_CODE)" || fail "the second container exited 0"
echo "$SECOND_OUT" | grep -q "another PlantNurse instance holds" && pass "and logged the lock message" || { fail "no lock message"; echo "$SECOND_OUT" | tail -5; }
health_ok && [ "$(docker inspect -f '{{.State.Running}}' "$CID")" = "true" ] && pass "the first container kept running and stayed green" || fail "the first container was disturbed"

# ---------------------------------------------------------------- scripts inside the image
echo "== backup, restore and doctor inside the image"
BACKUP_OUT="$(docker exec "$CID" python scripts/backup.py)" && pass "backup.py: $BACKUP_OUT" || fail "backup.py failed"
BACKUP_DIR="$(echo "$BACKUP_OUT" | sed -n 's/^backup ok: \([^ ]*\) .*/\1/p')"
if docker exec "$CID" python scripts/restore.py "$BACKUP_DIR" /tmp/restored-check | tail -1 | grep -q "^restore ok"; then
  pass "restore.py restored the backup into an empty directory"
else fail "restore.py failed"; fi
if docker exec "$CID" python scripts/restore.py "$BACKUP_DIR" /tmp/restored-check >/dev/null 2>&1; then
  fail "restore.py accepted a non-empty target"; else pass "restore.py refuses a non-empty target"; fi
set +e
DOCTOR_OUT="$(docker run --rm --name "$PREFIX-doctor" --network none --env-file "$WORK/.env" -v "$WORK/data:/data" "$IMG" python scripts/doctor.py --timeout 2 2>&1)"
DOCTOR_CODE=$?
set -e
echo "$DOCTOR_OUT" | sed 's/^/      /'
[ "$DOCTOR_CODE" = "1" ] && pass "doctor.py exits 1 with no network (as it must)" || fail "doctor.py exit code $DOCTOR_CODE"
echo "$DOCTOR_OUT" | grep -q "^PASS  config" && echo "$DOCTOR_OUT" | grep -q "^PASS  database" && pass "doctor.py: configuration and database pass in the image" || fail "doctor.py: config or database did not pass"
echo "$DOCTOR_OUT" | grep -qE "$TOKEN|dummy-anthropic-key" && fail "doctor.py printed a secret" || pass "doctor.py printed no secret"
docker logs "$CID" 2>&1 | grep -qE "$TOKEN|dummy-anthropic-key" && fail "the container log holds a secret" || pass "the container log holds no secret"

exit "$FAILED"
