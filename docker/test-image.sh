#!/usr/bin/env bash
# Smoke-test the LumTracker image: build, run, health, persistence, non-root, read-only FS.
# Usage: docker/test-image.sh [image-tag]   (set SKIP_BUILD=1 to test an existing image)
set -euo pipefail

cd "$(dirname "$0")/.."
IMAGE="${1:-lumtracker:test}"
NAME="lumtracker-test-$$"
PORT="${PORT:-18000}"
DATA_DIR="$(mktemp -d)"
TIMEOUT="${TIMEOUT:-60}"

cleanup() {
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  rm -rf "$DATA_DIR"
}
trap cleanup EXIT

fail() { echo "FAIL: $*" >&2; docker logs "$NAME" 2>&1 | tail -n 30 >&2 || true; exit 1; }

run_container() {
  docker run -d --name "$NAME" --read-only --tmpfs /tmp \
    --security-opt no-new-privileges:true \
    --user "$(id -u):$(id -g)" \
    -e TZ=UTC -v "$DATA_DIR:/data" -p "127.0.0.1:$PORT:8000" "$IMAGE" >/dev/null
}

wait_healthy() {
  local i
  for ((i = 0; i < TIMEOUT; i++)); do
    if curl -fsS "http://127.0.0.1:$PORT/api/health" 2>/dev/null | grep -q '"ok"'; then
      return 0
    fi
    [ "$(docker inspect -f '{{.State.Running}}' "$NAME")" = "true" ] || fail "container exited"
    sleep 1
  done
  fail "health endpoint not ready after ${TIMEOUT}s"
}

if [ "${SKIP_BUILD:-0}" != "1" ]; then
  echo "==> Building $IMAGE"
  docker build -f docker/Dockerfile -t "$IMAGE" .
fi

echo "==> Starting container (read-only root, host uid)"
run_container
wait_healthy
echo "health OK"

echo "==> Checking non-root"
uid="$(docker exec "$NAME" id -u)"
[ "$uid" != "0" ] || fail "container runs as root"
echo "running as uid $uid"

echo "==> Checking default image user is non-root"
img_user="$(docker inspect -f '{{.Config.User}}' "$IMAGE")"
case "$img_user" in ""|0|root|0:*|root:*) fail "image default user is '$img_user'";; esac

echo "==> Checking persistence across restart"
echo persisted > "$DATA_DIR/.persist-marker"
docker restart "$NAME" >/dev/null
wait_healthy
docker exec "$NAME" cat /data/.persist-marker | grep -q persisted || fail "marker lost after restart"
[ -n "$(ls -A "$DATA_DIR")" ] || fail "data dir empty"
echo "data persisted"

echo "==> Checking root FS is read-only"
if docker exec "$NAME" sh -c 'touch /app/should-fail' 2>/dev/null; then
  fail "root filesystem is writable"
fi

echo "==> Checking Docker healthcheck status"
for ((i = 0; i < 40; i++)); do
  status="$(docker inspect -f '{{.State.Health.Status}}' "$NAME")"
  [ "$status" = "healthy" ] && break
  sleep 2
done
[ "$status" = "healthy" ] || fail "docker health status is '$status'"

echo "All image checks passed."
