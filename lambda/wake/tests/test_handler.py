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
