"""Static checks on the deployment files: no Docker, no network."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from .conftest import ROOT

NGINX = ROOT / "deploy" / "nginx" / "plantnurse.built2spark.com.conf"
OWNED = [
    "Dockerfile",
    ".dockerignore",
    "compose.yaml",
    "deploy/nginx/plantnurse.built2spark.com.conf",
    "docs/RUNBOOK.md",
    "deploy/verify_nginx.sh",
    "deploy/verify_container.sh",
    "scripts/backup.py",
    "scripts/restore.py",
    "scripts/doctor.py",
]
# Shapes of real credentials: a Telegram token, an Anthropic key, a private key block.
SECRET_SHAPES = [
    re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b"),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


def text(name: str) -> str:
    return (ROOT / name).read_text()


def nginx_lines() -> list[str]:
    stripped = (re.sub(r"\s+#.*$", "", ln).strip() for ln in NGINX.read_text().splitlines())
    return [ln for ln in stripped if ln and not ln.startswith("#")]


def test_compose_has_the_agreed_shape() -> None:
    compose = text("compose.yaml")
    for needle in (
        "restart: unless-stopped",
        "init: true",
        "env_file: .env",
        '"127.0.0.1:${APP_PORT:-8087}:8080"',
        "./data:/data",
        "stop_grace_period: 30s",
        "interval: 30s",
        "timeout: 5s",
        "retries: 3",
        "start_period: 60s",
        "driver: json-file",
        'max-size: "10m"',
        'max-file: "3"',
        "image: plantnurse:${PLANTNURSE_TAG:-latest}",
        "http://127.0.0.1:8080/healthz",
    ):
        assert needle in compose, needle
    assert compose.count("services:") == 1 and len(re.findall(r"^  \w+:$", compose, re.M)) == 1
    assert "0.0.0.0" not in compose


def test_the_dockerfile_runs_unprivileged_with_no_secrets_and_no_node() -> None:
    dockerfile = text("Dockerfile")
    final = dockerfile.split("AS runtime", 1)[1]
    assert "USER 10001:10001" in final
    # every base image is pinned by digest, so a rebuild cannot pick up a different image unnoticed
    assert re.search(r"^FROM python:3\.13-slim@sha256:[0-9a-f]{64} AS runtime$", dockerfile, re.M)
    for line in dockerfile.splitlines():
        if line.startswith("FROM ") or line.startswith("COPY --from=ghcr.io/"):
            assert "@sha256:" in line, line
    assert "uv sync --frozen --no-dev" in dockerfile
    assert "npm ci --ignore-scripts" in dockerfile.split("AS venv", 1)[0]
    # the runtime stage only takes security updates of what the base image already has, and drops pip
    assert "apt-get -y upgrade --no-install-recommends" in final
    assert "pip uninstall --yes --no-input pip" in final
    for forbidden in (
        "npm",
        "node",
        "apt-get install",
        "apt-get dist-upgrade",
        "apt-get full-upgrade",
        "gcc",
        "curl",
        "ARG TELEGRAM",
        "ENV TELEGRAM",
        "API_KEY",
    ):
        assert forbidden not in final.replace("COPY --from=web", ""), forbidden
    assert "COPY .env" not in dockerfile


def test_dockerignore_keeps_secrets_and_data_out_of_the_image() -> None:
    lines = text(".dockerignore").splitlines()
    for entry in (
        "**/.env",
        "**/.env.*",
        "!**/.env.example",
        "data/",
        ".git/",
        "**/node_modules/",
        "webapp/dist/",
    ):
        assert entry in lines, entry
    assert lines.index("!**/.env.example") > lines.index("**/.env.*")


def dockerignored(path: str) -> bool:
    """The last matching .dockerignore line wins; "!" re-includes. Enough of Docker's matcher for
    the patterns this file uses: "**/" is any depth (or none), "*" and "?" stay inside one name."""
    ignored = False
    for line in text(".dockerignore").splitlines():
        pattern = line.strip()
        if not pattern or pattern.startswith("#"):
            continue
        negate = pattern.startswith("!")
        pattern = pattern.removeprefix("!").rstrip("/")
        regex = "".join(
            "(?:.*/)?"
            if part == "**/"
            else ".*"
            if part == "**"
            else "[^/]*"
            if part == "*"
            else "[^/]"
            if part == "?"
            else re.escape(part)
            for part in re.findall(r"\*\*/|\*\*|\*|\?|[^*?]+", pattern)
        )
        if re.fullmatch(regex + "(?:/.*)?", path):
            ignored = not negate
    return ignored


def test_dockerignore_excludes_env_files_at_any_depth_and_keeps_the_examples() -> None:
    for secret in (
        ".env",
        ".env.local",
        "webapp/.env",
        "webapp/.env.production",
        "webapp/.env.production.local",
        "a/b/c/.env.local",
    ):
        assert dockerignored(secret), secret
    for kept in (".env.example", "webapp/.env.example", "src/plantnurse/app.py"):
        assert not dockerignored(kept), kept


def test_the_image_copies_only_the_scripts_the_container_runs() -> None:
    final = text("Dockerfile").split("AS runtime", 1)[1]
    copied = {
        Path(src).name
        for line in final.splitlines()
        if line.startswith("COPY ") and "--from" not in line
        for src in line.split()[1:-1]
        if src.startswith("scripts")
    }
    assert copied == {"backup.py", "restore.py", "doctor.py", "set_bot_profile.py"}
    assert "COPY scripts " not in final and "scripts/ " not in final
    # whatever the runbook and the verify script run inside the container must be in the image
    used = set(re.findall(r"python scripts/(\w+\.py)", text("docs/RUNBOOK.md")))
    used |= set(re.findall(r"python scripts/(\w+\.py)", text("deploy/verify_container.sh")))
    assert used <= copied, used - copied


def test_env_is_ignored_by_git() -> None:
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    result = subprocess.run(
        ["git", "check-ignore", "-q", ".env"], cwd=ROOT, capture_output=True, check=False
    )
    if result.returncode == 128:
        pytest.skip("not a git checkout")
    assert result.returncode == 0, ".env must be ignored by git"
    example = subprocess.run(
        ["git", "check-ignore", "-q", ".env.example"], cwd=ROOT, capture_output=True, check=False
    )
    assert example.returncode == 1, ".env.example must not be ignored"


def test_env_example_defaults_to_production() -> None:
    assert re.search(r"^ENV=production$", text(".env.example"), re.M)


def test_nginx_site_file_sets_its_own_headers_and_includes_nothing() -> None:
    lines = nginx_lines()
    assert not [ln for ln in lines if ln.startswith("include")], "no shared snippets"
    assert "proxy_hide_header X-Frame-Options;" in lines
    assert "add_header X-Content-Type-Options nosniff always;" in lines
    adds = [ln for ln in lines if ln.startswith("add_header")]
    assert adds == ["add_header X-Content-Type-Options nosniff always;"]
    assert not [ln for ln in adds if "X-Frame-Options" in ln]
    body = "\n".join(lines)
    assert "server_name plantnurse.built2spark.com;" in lines
    assert "client_max_body_size 20m;" in lines
    assert "proxy_set_header Authorization     $http_authorization;" in lines
    assert not re.search(r"\blocation\b.*\b(api|app|healthz)\b", body)  # no special treatment
    assert "rewrite" not in body and "proxy_cache_path" not in body and "expires" not in body
    assert "$query_string" not in body and "$request " not in body and "$args" not in body


def test_nginx_proxy_port_matches_the_default_app_port() -> None:
    port = re.search(r"^APP_PORT=(\d+)$", text(".env.example"), re.M)
    assert port is not None
    assert any(
        ln.startswith(f"proxy_pass http://127.0.0.1:{port.group(1)};") for ln in nginx_lines()
    )
    assert "${APP_PORT:-" + port.group(1) + "}" in text("compose.yaml")


def test_nginx_tls_lines_are_marked_as_placeholders() -> None:
    content = NGINX.read_text()
    assert "copy from an existing site on this server" in content
    assert content.count("/PLACEHOLDER/") == 2


def test_runbook_has_every_required_section() -> None:
    runbook = text("docs/RUNBOOK.md")
    for heading in (
        "BotFather",
        "First deploy",
        "Nginx",
        "Cloudflare",
        "Doctor",
        "Health and restarts",
        "Upgrades",
        "Rollback",
        "Backups",
        "Off-site copy",
        "Logs",
        "Rotating",
        "second copy",
    ):
        assert re.search(rf"^#+ .*{heading}", runbook, re.M | re.I), heading
    for needle in (
        "/setjoingroups",
        "Disable",
        "Allow groups",
        "https://plantnurse.built2spark.com/app/",
        "does not restart",
        "unhealthy",
        "restore.py",
        "pre-migrate",
        "previous",
        "age -r",
        "rsync",
        "nginx -t",
        "ENV=production",
        "10001",
        "14 days",
    ):
        assert needle in runbook, needle


def test_runbook_commands_name_files_that_exist() -> None:
    runbook = text("docs/RUNBOOK.md")
    for path in set(re.findall(r"\b((?:scripts|deploy)/[\w./-]+\.(?:py|conf|sh))", runbook)):
        assert (ROOT / path).is_file(), path


def test_no_secret_shaped_values_in_the_deployment_files() -> None:
    for name in OWNED:
        content = text(name)
        for shape in SECRET_SHAPES:
            assert not shape.search(content), f"{name} looks like it holds a credential"
