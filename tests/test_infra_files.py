"""P13 - static contract of the deployment files (no Docker daemon needed).

Docker is not available in every environment (including the one this step was
written in), so these tests pin the security- and budget-relevant properties of
the Dockerfiles, the compose file and the nginx config. The CI ``infra`` job
builds and runs them for real.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from asso.arena.config import ArenaConfig

ROOT = Path(__file__).resolve().parents[1]
INFRA = ROOT / "infra"
DOCKERFILES = sorted((INFRA / "docker").glob("*.Dockerfile"))
COMPOSE_PATH = INFRA / "compose.yml"


def _compose() -> dict[str, Any]:
    document = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def test_the_three_images_exist() -> None:
    assert [p.name for p in DOCKERFILES] == [
        "arena.Dockerfile",
        "lab.Dockerfile",
        "web.Dockerfile",
    ]


@pytest.mark.parametrize("dockerfile", DOCKERFILES, ids=lambda p: p.name)
def test_dockerfile_hygiene(dockerfile: Path) -> None:
    text = dockerfile.read_text(encoding="utf-8")
    instructions = [
        line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")
    ]
    for line in instructions:
        if line.startswith("FROM "):
            image = line.split()[1]
            assert ":" in image and not image.endswith(":latest"), f"unpinned base image: {line}"
        assert not re.match(r"(ADD\s+https?://)", line), "remote ADD is not allowed"
    assert not re.search(r"(PASSWORD|TOKEN|SECRET|KEY)\s*=\s*\S", text), "secret baked in an image"
    users = [line for line in instructions if line.startswith("USER ")]
    assert users, "the final stage must drop root"
    assert users[-1].split()[1] != "root"
    assert "COPY . " not in text, "copy explicit paths, never the whole context"
    assert not re.search(r"COPY\s+.*\.env", text)


def test_arena_image_matches_the_database_major() -> None:
    """Regression: a pg_dump older than the server refuses to dump."""
    text = (INFRA / "docker" / "arena.Dockerfile").read_text(encoding="utf-8")
    image = _compose()["services"]["db"]["image"]
    major = re.search(r":(\d+)", image)
    assert major is not None
    assert f"postgresql-client-{major.group(1)}" in text


def test_lab_image_is_cpu_only() -> None:
    text = (INFRA / "docker" / "lab.Dockerfile").read_text(encoding="utf-8")
    assert "whl/cpu" in text
    assert "cuda" not in text.lower()


def test_compose_services_are_hardened() -> None:
    services = _compose()["services"]
    for name in ("db", "api", "runner", "web"):
        service = services[name]
        assert service["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in service["security_opt"], name
        assert service["restart"] == "unless-stopped", name
    for name in ("api", "runner", "web"):
        assert services[name]["read_only"] is True, name


def test_compose_never_grants_host_access() -> None:
    text = "\n".join(
        line
        for line in COMPOSE_PATH.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    assert "privileged" not in text
    assert "docker.sock" not in text
    assert "network_mode: host" not in text
    assert "seccomp=unconfined" not in text, "strict isolation needs its own seccomp filter"


def test_secrets_are_required_and_not_in_the_file() -> None:
    text = COMPOSE_PATH.read_text(encoding="utf-8")
    assert "${POSTGRES_PASSWORD:?" in text
    assert "${ARENA_ADMIN_BOOTSTRAP_TOKEN:?" in text
    example = (INFRA / ".env.example").read_text(encoding="utf-8")
    assert "change-me" in example
    assert (ROOT / ".gitignore").read_text(encoding="utf-8").count(".env") >= 1


def test_only_the_web_front_is_published_and_on_loopback_by_default() -> None:
    services = _compose()["services"]
    published = {name for name, service in services.items() if service.get("ports")}
    assert published == {"web"}
    assert str(services["web"]["ports"][0]).startswith("${WEB_BIND:-127.0.0.1}:")


def test_database_and_runner_have_no_route_out() -> None:
    document = _compose()
    assert document["networks"]["backend"]["internal"] is True
    services = document["services"]
    for name in ("db", "runner", "migrate", "backup"):
        assert services[name]["networks"] == ["backend"], name
    assert "frontend" in services["web"]["networks"]
    assert "frontend" not in services["db"]["networks"]


def test_state_lives_on_named_volumes() -> None:
    document = _compose()
    assert set(document["volumes"]) == {"pgdata", "arena-storage"}
    mounts = document["services"]["db"]["volumes"] + document["services"]["api"]["volumes"]
    assert any(m.startswith("pgdata:") for m in mounts)
    assert any(m.startswith("arena-storage:") for m in mounts)


def test_runner_and_api_share_the_same_storage_and_config() -> None:
    services = _compose()["services"]
    assert (
        services["api"]["environment"]["ARENA_STORAGE_DIR"]
        == (services["runner"]["environment"]["ARENA_STORAGE_DIR"])
    )
    assert services["runner"]["environment"]["ARENA_RUNNER_CONCURRENCY"] == "1"


def test_database_url_uses_the_async_driver() -> None:
    url = _compose()["services"]["api"]["environment"]["ARENA_DATABASE_URL"]
    assert url.startswith("postgresql+asyncpg://")


def test_nginx_accepts_a_full_archive_and_keeps_security_headers() -> None:
    text = (INFRA / "nginx" / "default.conf").read_text(encoding="utf-8")
    limit = re.search(r"client_max_body_size\s+(\d+)m;", text)
    assert limit is not None
    assert int(limit.group(1)) * 1024 * 1024 >= ArenaConfig().max_body_bytes
    assert "proxy_pass http://api:8080;" in text
    assert "server_tokens off;" in text
    for header in ("X-Content-Type-Options", "Content-Security-Policy", "X-Frame-Options"):
        assert header in text


def test_nginx_locations_do_not_reset_security_headers() -> None:
    """Regression: add_header inside a location drops every server-level header."""
    text = (INFRA / "nginx" / "default.conf").read_text(encoding="utf-8")
    server = text[text.index("server {") :]
    for block in re.findall(r"location[^{]*\{([^}]*)\}", server):
        assert "add_header" not in block


def test_ci_has_an_infra_job_that_builds_the_images() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["infra"]
    commands = "\n".join(str(step.get("run", "")) for step in job["steps"])
    assert "compose" in commands and "build" in commands
    assert "backup" in commands and "drill" in commands


def test_dockerignore_keeps_private_operational_data_out_of_the_build_context() -> None:
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for private in ("infra/backups", "infra/workspaces", "infra/.env", "tokens.json"):
        assert private in lines


def test_guide_builds_before_locking_backups_and_uses_one_twelve_learner_roster() -> None:
    guide = (ROOT / "docs" / "install-cpu.md").read_text(encoding="utf-8")
    assert guide.index("seq -w 1 12") < guide.index("infra.tools.onboard")
    assert guide.index("compose.yml --env-file infra/.env build") < guide.index(
        "chmod 700 infra/backups"
    )
    assert "ada-lovelace alan-turing" not in guide
    assert "docker stop $LABS" in guide


def test_ci_infra_job_exercises_the_review_acceptance_paths() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["infra"]["steps"]
    commands = chr(10).join(str(s.get("run", "")) for s in steps)
    required = {
        "asso_ bootstrap token": "ARENA_ADMIN_BOOTSTRAP_TOKEN=asso_",
        "guide onboarding": "infra.tools.onboard",
        "12 distinct packages": "infra.tools.demo_packages",
        "12-student load": "infra.tools.loadtest",
        "lab ownership gate": "workspaces verify",
        "lab persistence": "--force-recreate",
        "lab stress": "infra.tools.labstress",
        "quiesced backup": "stop runner",
        "labs stopped for backup": "docker stop $labs",
        "restore recovers workspace files": "--workspaces-dir /tmp/restored-ws",
        "populated restore refused": "overwrote a populated database",
    }
    missing = [name for name, needle in required.items() if needle not in commands]
    assert not missing, missing


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker not installed")
def test_compose_file_validates_with_docker() -> None:
    env = {"POSTGRES_PASSWORD": "x", "ARENA_ADMIN_BOOTSTRAP_TOKEN": "y"}
    result = subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE_PATH), "config", "-q"],
        capture_output=True,
        text=True,
        env={**__import__("os").environ, **env},
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_infra_placeholder_is_replaced_by_real_content() -> None:
    assert "intentionally empty" not in (INFRA / "README.md").read_text(encoding="utf-8")
