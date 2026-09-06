"""Tests for loading one MCP host's binding from a Unity project."""

import json
import os

import pytest

from gladekit_mcp.project_binding import ProjectBindingConfigurationError, load_unity_project_binding


def _write_binding(root, *, project_id="project-rpg", port=8771, token="secret-token"):
    (root / "Assets").mkdir(parents=True)
    (root / "ProjectSettings").mkdir()
    (root / "UserSettings").mkdir()
    (root / "ProjectSettings" / "GladeKitBridgeSettings.json").write_text(
        json.dumps({"schemaVersion": 1, "projectId": project_id}), encoding="utf-8"
    )
    (root / "UserSettings" / "GladeKitBridge.local.json").write_text(
        json.dumps({"schemaVersion": 1, "port": port, "accessToken": token}), encoding="utf-8"
    )


def test_load_binding_reads_project_and_local_settings(tmp_path):
    project = tmp_path / "RPG"
    _write_binding(project)

    binding = load_unity_project_binding(project)

    assert binding.project_id == "project-rpg"
    assert binding.project_path == str(project.resolve())
    assert binding.bridge_url == "http://127.0.0.1:8771"
    assert binding.token_file.endswith("GladeKitBridge.local.json")


def test_apply_binding_keeps_secret_out_of_direct_environment(tmp_path, monkeypatch):
    project = tmp_path / "RPG"
    _write_binding(project)
    monkeypatch.delenv("GLADEKIT_BRIDGE_TOKEN", raising=False)

    binding = load_unity_project_binding(project)
    binding.apply_to_environment()

    assert binding.project_id == "project-rpg"
    assert "GLADEKIT_BRIDGE_TOKEN" not in os.environ
    assert os.environ["GLADEKIT_BRIDGE_TOKEN_FILE"] == binding.token_file


@pytest.mark.parametrize("port", [0, 1023, 65536, "8771", True])
def test_load_binding_rejects_invalid_port(tmp_path, port):
    project = tmp_path / "RPG"
    _write_binding(project, port=port)

    with pytest.raises(ProjectBindingConfigurationError, match="Invalid bridge port"):
        load_unity_project_binding(project)


def test_load_binding_reports_first_open_requirement(tmp_path):
    project = tmp_path / "RPG"
    (project / "Assets").mkdir(parents=True)
    (project / "ProjectSettings").mkdir()

    with pytest.raises(ProjectBindingConfigurationError, match="Open the Unity project once"):
        load_unity_project_binding(project)
