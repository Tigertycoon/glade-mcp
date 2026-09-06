"""GladeKit MCP Server — Unity and Godot game development tools for AI clients."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("gladekit-mcp")
except PackageNotFoundError:
    __version__ = "0.0.0-dev"


DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8766
DEFAULT_HTTP_PATH = "/mcp"


def main() -> None:
    """Entry point for the gladekit-mcp / gladekit CLI command."""
    import argparse
    import asyncio
    import os
    import sys

    # Do not import bridge.py before parsing/applying the project binding: its
    # default URL is intentionally captured at import time.
    default_bridge_url = os.environ.get("UNITY_BRIDGE_URL", "http://localhost:8765")

    parser = argparse.ArgumentParser(
        prog="gladekit",
        description="GladeKit — AI tools for Unity and Godot game development",
    )
    parser.add_argument(
        "--bridge-url",
        default=default_bridge_url,
        help=f"Unity bridge URL (default: {default_bridge_url})",
    )
    parser.add_argument(
        "--unity-project",
        help=(
            "Bind this MCP process to one Unity project root. Reads its GladeKit "
            "project id, local bridge port, and token without requiring Unity to be open."
        ),
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="MCP transport (default: stdio). Use 'http' for streamable-HTTP clients like Claude Desktop URL config.",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HTTP_HOST,
        help=f"HTTP bind host (default: {DEFAULT_HTTP_HOST}). Use 0.0.0.0 to expose on LAN — opt-in only.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_HTTP_PORT,
        help=f"HTTP bind port (default: {DEFAULT_HTTP_PORT}).",
    )
    parser.add_argument(
        "--path",
        default=DEFAULT_HTTP_PATH,
        help=f"HTTP MCP endpoint path (default: {DEFAULT_HTTP_PATH}).",
    )
    subparsers = parser.add_subparsers(dest="command")

    # doctor
    doctor_p = subparsers.add_parser("doctor", help="Diagnose the GladeKit stack")
    doctor_p.add_argument("--json", action="store_true", dest="output_json", help="Output results as JSON")

    # init
    init_p = subparsers.add_parser("init", help="Scaffold GLADE.md from the live Unity project")
    init_p.add_argument("--force", action="store_true", help="Overwrite existing GLADE.md")
    init_p.add_argument("--dry-run", action="store_true", dest="dry_run", help="Preview GLADE.md without writing")

    # version
    subparsers.add_parser("version", help="Show version and check for updates")

    args = parser.parse_args()

    if args.unity_project:
        from .project_binding import ProjectBindingConfigurationError, load_unity_project_binding

        try:
            binding = load_unity_project_binding(args.unity_project)
        except ProjectBindingConfigurationError as exc:
            parser.error(str(exc))
        binding.apply_to_environment()
        args.bridge_url = binding.bridge_url
    else:
        # Fixes the historical CLI behavior where --bridge-url was parsed but
        # the MCP server continued using the import-time default.
        os.environ["UNITY_BRIDGE_URL"] = args.bridge_url

    if args.command == "doctor":
        from .cli import run_doctor

        sys.exit(run_doctor(bridge_url=args.bridge_url, output_json=args.output_json))

    elif args.command == "init":
        from .cli import run_init

        sys.exit(run_init(bridge_url=args.bridge_url, force=args.force, dry_run=args.dry_run))

    elif args.command == "version":
        from .cli import run_version

        sys.exit(run_version())

    else:
        # No subcommand → run the MCP server
        if args.transport == "http":
            from .server import run_http_server

            run_http_server(host=args.host, port=args.port, path=args.path)
        else:
            from .server import run_server

            asyncio.run(run_server())
