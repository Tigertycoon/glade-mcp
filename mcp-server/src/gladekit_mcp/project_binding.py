"""Load a fail-closed GladeKit binding from a Unity project directory.

The Unity package owns these files:

* ProjectSettings/GladeKitBridgeSettings.json — stable, versionable project id
* UserSettings/GladeKitBridge.local.json — machine-local port and access token

Keeping the token out of command-line arguments avoids exposing it through
process listings. The MCP client reads the token file fresh for each request,
so rotating it does not require restarting Codex.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_SETTINGS_RELATIVE_PATH = Path("ProjectSettings/GladeKitBridgeSettings.json")
LOCAL_SETTINGS_RELATIVE_PATH = Path("UserSettings/GladeKitBridge.local.json")


class ProjectBindingConfigurationError(ValueError):
    """Raised when a Unity project binding is missing or malformed."""


@dataclass(frozen=True)
class UnityProjectBinding:
    project_id: str
    project_path: str
    bridge_url: str
    token_file: str

    def apply_to_environment(self) -> None:
        os.environ["UNITY_BRIDGE_URL"] = self.bridge_url
        os.environ["GLADEKIT_EXPECTED_PROJECT_ID"] = self.project_id
        os.environ["GLADEKIT_EXPECTED_PROJECT_PATH"] = self.project_path
        os.environ["GLADEKIT_BRIDGE_TOKEN_FILE"] = self.token_file
        os.environ["GLADEKIT_MCP_FORCE_ENGINE"] = "unity"


def load_unity_project_binding(project_root: str | os.PathLike[str]) -> UnityProjectBinding:
    root = Path(project_root).expanduser().resolve()
    project_settings_path = root / PROJECT_SETTINGS_RELATIVE_PATH
    local_settings_path = root / LOCAL_SETTINGS_RELATIVE_PATH

    if not (root / "Assets").is_dir() or not (root / "ProjectSettings").is_dir():
        raise ProjectBindingConfigurationError(f"Not a Unity project root: {root}")

    project = _read_json(project_settings_path, "project settings")
    local = _read_json(local_settings_path, "local settings")

    if project.get("schemaVersion") != 1:
        raise ProjectBindingConfigurationError(f"Unsupported schemaVersion in {project_settings_path}")
    if local.get("schemaVersion") != 1:
        raise ProjectBindingConfigurationError(f"Unsupported schemaVersion in {local_settings_path}")

    project_id = project.get("projectId")
    if not isinstance(project_id, str) or not project_id.strip():
        raise ProjectBindingConfigurationError(f"Missing projectId in {project_settings_path}")

    port = local.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535:
        raise ProjectBindingConfigurationError(f"Invalid bridge port in {local_settings_path}")

    token = local.get("accessToken")
    if not isinstance(token, str) or not token.strip():
        raise ProjectBindingConfigurationError(f"Missing accessToken in {local_settings_path}")

    return UnityProjectBinding(
        project_id=project_id.strip(),
        project_path=str(root),
        bridge_url=f"http://127.0.0.1:{port}",
        token_file=str(local_settings_path),
    )


def _read_json(path: Path, label: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ProjectBindingConfigurationError(
            f"GladeKit {label} not found: {path}. Open the Unity project once with the multi-project bridge installed."
        ) from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectBindingConfigurationError(f"Could not read GladeKit {label} at {path}: {exc}") from exc

    if not isinstance(value, dict):
        raise ProjectBindingConfigurationError(f"GladeKit {label} must contain a JSON object: {path}")
    return value
