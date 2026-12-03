#!/usr/bin/env bash
# Checks the Nginx site file in a throwaway nginx container. Needs Docker; touches nothing else.
#
#   deploy/verify_nginx.sh                # prefix "plantnurse-check" for every container and network
#   PREFIX=plantnurse-t41 deploy/verify_nginx.sh
#
# 1. nginx -t with temporary self-signed certificates in place of the two TLS placeholders.
# 2. A live request through it, with a hostile http-level "add_header X-Frame-Options" in the
#    server's main config and an upstream that also sends X-Frame-Options: neither may reach the
#    client, X-Content-Type-Options appears once, Authorization reaches the upstream, and the
#    access log keeps no query string.
set -euo pipefail

PREFIX="${PREFIX:-plantnurse-check}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SITE="$HERE/nginx/plantnurse.built2spark.com.conf"
NGINX_IMAGE="${NGINX_IMAGE:-nginx:stable}"
PY_IMAGE="${PY_IMAGE:-python:3.13-slim}"
WORK="$(mktemp -d)"
NET="$PREFIX-net"
FAILED=0

cleanup() {
  docker rm -f "$PREFIX-nginx" "$PREFIX-upstream" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; FAILED=1; }
check() { if "${@:2}" >/dev/null 2>&1; then pass "$1"; else fail "$1"; fi; }

mkdir -p "$WORK/certs" "$WORK/conf"
docker run --rm --user "$(id -u):$(id -g)" -v "$WORK/certs:/certs" "$NGINX_IMAGE" openssl req -x509 -newkey rsa:2048 -nodes \
  -keyout /certs/privkey.pem -out /certs/fullchain.pem -days 1 \
  -subj "/CN=plantnurse.built2spark.com" >/dev/null 2>&1
chmod 644 "$WORK"/certs/*

# The two placeholder paths become the temporary certificate.
sed -e 's#/PLACEHOLDER/copy-from-an-existing-site/fullchain.pem#/certs/fullchain.pem#' \
    -e 's#/PLACEHOLDER/copy-from-an-existing-site/privkey.pem#/certs/privkey.pem#' \
    "$SITE" > "$WORK/conf/site.conf"
if grep -q PLACEHOLDER "$WORK/conf/site.conf"; then fail "a TLS placeholder was not substituted"; fi

# 1. Syntax. conf.d is included inside the http block, as sites-enabled is on the server.
if docker run --rm -v "$WORK/conf/site.conf:/etc/nginx/conf.d/plantnurse.conf:ro" \
     -v "$WORK/certs:/certs:ro" "$NGINX_IMAGE" nginx -t 2>&1; then
  pass "nginx -t accepts the site file ($NGINX_IMAGE)"
else
  fail "nginx -t rejects the site file"
fi

# 2. Live behaviour. The upstream stands in for the application: it deliberately sends
#    X-Frame-Options and X-Content-Type-Options, and reports the Authorization header it received.
sed -e "s#proxy_pass http://127.0.0.1:8087;#proxy_pass http://$PREFIX-upstream:8087;#" \
    "$WORK/conf/site.conf" > "$WORK/conf/site-live.conf"
cat > "$WORK/conf/00-leak.conf" <<'EOF'
add_header X-Frame-Options SAMEORIGIN always;
EOF
cat > "$WORK/upstream.py" <<'EOF'
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "frame-ancestors https://web.telegram.org")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Seen-Authorization", self.headers.get("Authorization", "none"))
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")
    def log_message(self, *args):
        pass

HTTPServer(("0.0.0.0", 8087), Handler).serve_forever()
EOF
docker network create "$NET" >/dev/null
docker run -d --name "$PREFIX-upstream" --network "$NET" -v "$WORK/upstream.py:/upstream.py:ro" \
  "$PY_IMAGE" python /upstream.py >/dev/null
docker run -d --name "$PREFIX-nginx" --network "$NET" \
  -v "$WORK/conf/site-live.conf:/etc/nginx/conf.d/plantnurse.conf:ro" \
  -v "$WORK/conf/00-leak.conf:/etc/nginx/conf.d/00-leak.conf:ro" \
  -v "$WORK/certs:/certs:ro" "$NGINX_IMAGE" >/dev/null
sleep 3

HEADERS="$(docker exec "$PREFIX-nginx" curl -sk -D - -o /dev/null \
  --resolve plantnurse.built2spark.com:443:127.0.0.1 \
  -H "Authorization: tma query_id=dummy&hash=dummy" \
  "https://plantnurse.built2spark.com/app/?launch=secretquery")"
OTHER="$(docker exec "$PREFIX-nginx" curl -s -D - -o /dev/null http://127.0.0.1/ || true)"

if echo "$OTHER" | grep -qi '^x-frame-options: SAMEORIGIN'; then
  pass "control: the http-level X-Frame-Options does leak into a server that declares no add_header"
else
  fail "control: the http-level header did not show up on the default server, so the leak test proves nothing"
fi
if echo "$HEADERS" | grep -qi '^x-frame-options'; then
  fail "X-Frame-Options reached the client"; echo "$HEADERS"
else
  pass "no X-Frame-Options reaches the client (inherited and upstream copies both gone)"
fi
COUNT="$(echo "$HEADERS" | grep -ci '^x-content-type-options: nosniff' || true)"
if [ "$COUNT" = "1" ]; then pass "exactly one X-Content-Type-Options: nosniff"; else fail "X-Content-Type-Options count is $COUNT"; fi
if echo "$HEADERS" | grep -qi '^content-security-policy: .*frame-ancestors https://web.telegram.org'; then
  pass "the application's Content-Security-Policy passes through"
else fail "Content-Security-Policy did not pass through"; fi
if echo "$HEADERS" | grep -qi '^cache-control: no-store'; then pass "the application's Cache-Control passes through"; else fail "Cache-Control did not pass through"; fi
if echo "$HEADERS" | grep -qi '^x-seen-authorization: tma query_id=dummy&hash=dummy'; then
  pass "the Authorization header reaches the upstream unchanged"
else fail "Authorization did not reach the upstream unchanged"; fi
LOG="$(docker exec "$PREFIX-nginx" cat /var/log/nginx/plantnurse.access.log)"
if echo "$LOG" | grep -q '/app/' && ! echo "$LOG" | grep -q 'secretquery'; then
  pass "the access log has the path and no query string"
else fail "the access log is missing the path or keeps the query string"; echo "$LOG"; fi

exit "$FAILED"
