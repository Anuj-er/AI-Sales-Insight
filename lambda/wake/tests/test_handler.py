"""Unit tests for lambda/wake/handler.py.

No AWS calls are made: _get_ec2_client is replaced with a fake client.
Run from the repo root:  python -m pytest lambda/wake/tests -v
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import handler  # noqa: E402


class FakeEC2:
    def __init__(self, state, public_ip=None):
        self.state = state
        self.public_ip = public_ip
        self.start_calls = []

    def describe_instances(self, InstanceIds):
        instance = {"State": {"Name": self.state}}
        if self.public_ip:
            instance["PublicIpAddress"] = self.public_ip
        return {"Reservations": [{"Instances": [instance]}]}

    def start_instances(self, InstanceIds):
        self.start_calls.append(list(InstanceIds))
        self.state = "pending"


def _event(secret="test-secret"):
    return {"headers": {"x-wake-secret": secret}}


def test_rejects_wrong_secret(monkeypatch):
    monkeypatch.setenv("WAKE_SECRET", "test-secret")
    monkeypatch.setenv("EC2_INSTANCE_ID", "i-123")
    result = handler.handler(_event("wrong"), None)
    assert result["statusCode"] == 401


def test_starts_only_a_stopped_instance(monkeypatch):
    monkeypatch.setenv("WAKE_SECRET", "test-secret")
    monkeypatch.setenv("EC2_INSTANCE_ID", "i-123")
    fake = FakeEC2("stopped")
    monkeypatch.setattr(handler, "_get_ec2_client", lambda: fake)
    result = handler.handler(_event(), None)
    assert result["statusCode"] == 200
    assert '"starting"' in result["body"]
    assert fake.start_calls == [["i-123"]]


def test_does_not_start_a_running_instance(monkeypatch):
    monkeypatch.setenv("WAKE_SECRET", "test-secret")
    monkeypatch.setenv("EC2_INSTANCE_ID", "i-123")
    fake = FakeEC2("running", public_ip="1.2.3.4")
    monkeypatch.setattr(handler, "_get_ec2_client", lambda: fake)
    result = handler.handler(_event(), None)
    assert result["statusCode"] == 200
    assert '"running"' in result["body"]
    assert "1.2.3.4" in result["body"]
    assert fake.start_calls == []


def test_does_not_start_a_pending_instance(monkeypatch):
    monkeypatch.setenv("WAKE_SECRET", "test-secret")
    monkeypatch.setenv("EC2_INSTANCE_ID", "i-123")
    fake = FakeEC2("pending")
    monkeypatch.setattr(handler, "_get_ec2_client", lambda: fake)
    result = handler.handler(_event(), None)
    assert '"pending"' in result["body"]
    assert fake.start_calls == []


def test_missing_instance_id_is_500(monkeypatch):
    monkeypatch.setenv("WAKE_SECRET", "test-secret")
    monkeypatch.delenv("EC2_INSTANCE_ID", raising=False)
    result = handler.handler(_event(), None)
    assert result["statusCode"] == 500


def test_no_secret_configured_is_unauthorized(monkeypatch):
    monkeypatch.delenv("WAKE_SECRET", raising=False)
    monkeypatch.setenv("EC2_INSTANCE_ID", "i-123")
    result = handler.handler(_event(), None)
    assert result["statusCode"] == 401


def test_provider_error_returns_safe_message(monkeypatch):
    monkeypatch.setenv("WAKE_SECRET", "test-secret")
    monkeypatch.setenv("EC2_INSTANCE_ID", "i-123")
    def fail():
        raise RuntimeError("private provider message")
    monkeypatch.setattr(handler, "_get_ec2_client", fail)
    response = handler.handler(_event(), None)
    assert response["statusCode"] == 500 and "private" not in response["body"]


def test_boot_reuses_services_without_building(tmp_path):
    import subprocess

    project = tmp_path / "project"
    project.mkdir()
    (project / "docker-compose.yml").touch()
    (project / ".env").touch()
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    docker.chmod(0o755)
    script = Path(__file__).resolve().parents[3] / "scripts/start-on-boot.sh"
    run = subprocess.run(["/bin/bash", str(script)], check=True, text=True, capture_output=True,
                         env={"REPO_DIR": str(project), "PATH": str(tmp_path)})
    assert run.stdout.splitlines() == ["compose", "up", "-d", "backend", "caddy"]


def test_deploy_health_fallback_keeps_certificate_verification(tmp_path):
    """Only whitelisted local programs and test doubles are on the child PATH."""
    import shutil
    import subprocess

    scripts = tmp_path / "scripts"
    scripts.mkdir()
    source = Path(__file__).resolve().parents[3] / "scripts/deploy.sh"
    script = scripts / source.name
    shutil.copy(source, script)
    (tmp_path / ".env").write_text("DOMAIN=example.test\n")
    commands = tmp_path / "commands"
    commands.mkdir()
    for name in ("dirname", "seq", "grep", "head", "cut", "tr"):
        (commands / name).symlink_to(shutil.which(name))
    for name in ("ssh", "scp", "sleep"):
        stub = commands / name
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
    curl = commands / "curl"
    curl.write_text('#!/bin/sh\ncase " $* " in *--insecure*|*-fsSk*) exit 1;; *--resolve*) exit 0;; *) exit 1;; esac\n')
    curl.chmod(0o755)
    run = subprocess.run(["/bin/bash", str(script), "192.0.2.1"], capture_output=True, text=True,
                         env={"PATH": str(commands), "HOME": str(tmp_path)})
    assert run.returncode == 0, run.stderr


def test_default_provisioning_skips_idle_scheduler():
    import re
    import subprocess

    root = Path(__file__).resolve().parents[3]
    variables = (root / "terraform/variables.tf").read_text()
    block = variables.split('variable "idle_minutes" {', 1)[1]
    minutes = re.search(r"default\s*=\s*(\d+)", block).group(1)
    assert minutes == "0"
    template = (root / "terraform/user_data.sh").read_text()
    scheduler = template.split("# Manual stop by default.", 1)[1].split("\n", 1)[1]
    rendered = scheduler.replace("${idle_minutes}", minutes)
    result = subprocess.run(["/bin/bash", "-ex", "-c", rendered], env={"PATH": "/nonexistent"},
                            capture_output=True, text=True)
    assert result.returncode == 0 and "crontab" not in result.stderr
