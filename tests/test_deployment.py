"""Static checks for the Docker path. These do not need a Docker daemon."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_api_image_installs_readme_and_licence():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY requirements.txt pyproject.toml README.md LICENSE ./" in dockerfile
    assert "HEALTHCHECK" in dockerfile


def test_compose_uses_a_socket_proxy_and_host_paths():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    api = compose["services"]["api"]
    proxy = compose["services"]["dockerproxy"]

    assert "127.0.0.1:8080:8080" in api["ports"]
    assert api["environment"]["DOCKER_HOST"] == "tcp://dockerproxy:2375"
    assert "ATLAS_SANDBOX_HOST_RUNS_DIR" in api["environment"]
    assert any("ATLAS_HOST_DATA_DIR" in str(v) for v in api["volumes"])
    assert not any("/var/run/docker.sock" in str(v) for v in api["volumes"])
    assert any("/var/run/docker.sock" in str(v) for v in proxy["volumes"])
    assert proxy["environment"]["EXEC"] == "0"
    assert proxy["environment"]["POST"] == "1"
    assert proxy["environment"]["ALLOW_START"] == "1"
    assert proxy["environment"]["ALLOW_STOP"] == "1"


def test_docker_backend_isolates_and_cleans_up():
    source = (ROOT / "atlas/sandbox/docker_backend.py").read_text(encoding="utf-8")
    for flag in ('"--network", "none"', '"--read-only"', '"--cap-drop", "ALL"',
                 '"--security-opt", "no-new-privileges"', '"--pids-limit", "128"'):
        assert flag in source
    assert 'f"{self.host_workdir}:/work:rw"' in source
    assert '"docker", "rm", "-f", name' in source


def test_sandbox_image_has_no_project_code_or_secrets():
    dockerfile = (ROOT / "deploy/Dockerfile.sandbox").read_text(encoding="utf-8")
    assert "COPY" not in dockerfile
    assert "ATLAS_OPENAI_API_KEY" not in dockerfile
