"""MCP Tools — Platform Controls (desktop + CLI).

Publishes the Opensky desktop-control actions and bash/CLI script
execution as MCP tools so AI agents in any client can drive the local
desktop and run shell scripts.

All business logic lives in ``common_lib.modules.platform_controls``;
this module is a thin transport adapter (per ``be-rules-boundary``).
Cross-module access goes through the integration port
(``integration.ports.platform_controls.platform_controls_port``).

Every tool is feature-flag gated inside the service layer (fail-closed:
master flag off ⇒ every tool returns a structured ``{"ok": False}``).
Desktop input tools (click, type, press, open, …) set
``requires_approval`` semantics via the service; the MCP tool itself
returns the structured result so the client can present an approval UI.
"""

from __future__ import annotations

import logging
from typing import Any

from app.mcp.fastmcp_compat import FastMCP

logger = logging.getLogger("mcp.tools.platform_controls")


def register_platform_controls_tools(mcp: FastMCP) -> None:
    """Register Platform Controls MCP tools."""

    # ------------------------------------------------------------------
    # Desktop actions
    # ------------------------------------------------------------------

    @mcp.tool()
    async def desktop_capture_screen() -> dict[str, Any]:
        """Capture a picture of the shared screen.

        Returns an image_ref (temp file path) and the captured size.
        Gated by PLATFORM_CONTROLS_DESKTOP_SCREEN.
        """
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().capture_screen()

    @mcp.tool()
    async def desktop_record_screen(seconds: int = 3) -> dict[str, Any]:
        """Record the screen without sound for 1–15 seconds.

        Returns a recording_ref (manifest of captured frames).
        Gated by PLATFORM_CONTROLS_DESKTOP_SCREEN.
        """
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().record_screen(seconds=seconds)

    @mcp.tool()
    async def desktop_move(x: int, y: int) -> dict[str, Any]:
        """Move the pointer to normalized screen coordinates (x, y 0–1000)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().move_mouse(x=x, y=y)

    @mcp.tool()
    async def desktop_click(x: int, y: int) -> dict[str, Any]:
        """Click at normalized screen coordinates (x, y 0–1000).

        Gated by PLATFORM_CONTROLS_DESKTOP_CLICK. May require user
        approval before acting.
        """
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().click(x=x, y=y)

    @mcp.tool()
    async def desktop_double_click(x: int, y: int) -> dict[str, Any]:
        """Double-click at normalized screen coordinates (x, y 0–1000)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().double_click(x=x, y=y)

    @mcp.tool()
    async def desktop_right_click(x: int, y: int) -> dict[str, Any]:
        """Right-click at normalized screen coordinates (x, y 0–1000)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().right_click(x=x, y=y)

    @mcp.tool()
    async def desktop_scroll(x: int, y: int, dy: int) -> dict[str, Any]:
        """Scroll by ``dy`` (-3000..3000; positive scrolls down) at (x, y)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().scroll(x=x, y=y, dy=dy)

    @mcp.tool()
    async def desktop_press_keys(keys: str) -> dict[str, Any]:
        """Press one key or a chord (e.g. 'primary+c', 'down', 'enter')."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().press_keys(keys=keys)

    @mcp.tool()
    async def desktop_type_text(text: str) -> dict[str, Any]:
        """Type literal text (max 5,000 characters).

        Gated by PLATFORM_CONTROLS_DESKTOP_TYPE. May require user
        approval before acting.
        """
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().type_text(text=text)

    @mcp.tool()
    async def desktop_open_app(name: str) -> dict[str, Any]:
        """Open an app from the fixed allow-list (calculator, browser, …)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().open_app(name=name)

    @mcp.tool()
    async def desktop_open_folder(name: str) -> dict[str, Any]:
        """Open one of the five folders (desktop, downloads, …)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().open_folder(name=name)

    @mcp.tool()
    async def desktop_label(x: int, y: int, text: str) -> dict[str, Any]:
        """Place a text label on the screen (points out, never clicks)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().label(x=x, y=y, text=text)

    @mcp.tool()
    async def desktop_box(x: int, y: int, w: int, h: int) -> dict[str, Any]:
        """Draw a box around (x, y, w, h) (points out, never clicks)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().box(x=x, y=y, w=w, h=h)

    @mcp.tool()
    async def desktop_line(x: int, y: int, w: int, h: int) -> dict[str, Any]:
        """Draw a line from (x, y) to (x+w, y+h) (points out, never clicks)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().line(x=x, y=y, w=w, h=h)

    @mcp.tool()
    async def desktop_copy_region(x: int, y: int, w: int, h: int) -> dict[str, Any]:
        """Copy an image of a screen region to the clipboard (x, y, w, h required)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().copy_region(x=x, y=y, w=w, h=h)

    @mcp.tool()
    async def desktop_wait() -> dict[str, Any]:
        """Wait 400 milliseconds."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().wait()

    @mcp.tool()
    async def desktop_health() -> dict[str, Any]:
        """Return the desktop submodule health snapshot (driver availability, flags)."""
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        return DesktopService().health()

    # ------------------------------------------------------------------
    # CLI / script execution
    # ------------------------------------------------------------------

    @mcp.tool()
    async def cli_execute_script(
        script: str,
        interpreter: str = "bash",
        timeout: int = 30,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Execute a shell script (bash/sh/zsh/python3).

        Runs arbitrary commands on the host with timeout, working
        directory, and environment control. Captures stdout/stderr and
        the exit code. Gated by PLATFORM_CONTROLS_CLI (master) and
        PLATFORM_CONTROLS_CLI_BASH for bash/sh/zsh. Requires user
        approval before running.
        """
        from common_lib.modules.platform_controls.cli.cli_service import CLIService

        return CLIService().execute_script(
            script=script,
            interpreter=interpreter,
            timeout=timeout,
            cwd=cwd,
            env=env,
        )

    @mcp.tool()
    async def cli_list_available_interpreters() -> dict[str, Any]:
        """List shell interpreters present on this host."""
        from common_lib.modules.platform_controls.cli.cli_service import CLIService

        return CLIService().list_available_interpreters()

    @mcp.tool()
    async def cli_health() -> dict[str, Any]:
        """Return the CLI submodule health snapshot (flags, interpreters)."""
        from common_lib.modules.platform_controls.cli.cli_service import CLIService

        return CLIService().health()

    # ------------------------------------------------------------------
    # Command catalog
    # ------------------------------------------------------------------

    @mcp.tool()
    async def platform_controls_list_commands(
        category: str | None = None,
        locale: str | None = None,
        query: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List voice/text-controllable commands from the catalog.

        Optional filters: category, locale, query (substring match on
        id/description/aliases), limit.
        """
        from common_lib.modules.platform_controls.service import (
            PlatformControlService,
        )

        return PlatformControlService().list_commands(
            category=category,
            locale=locale,
            query=query,
            limit=limit,
        )

    @mcp.tool()
    async def platform_controls_execute_command(
        command_id: str,
        args: dict[str, Any] | None = None,
        user_id: str = "",
    ) -> dict[str, Any]:
        """Execute a catalog command by id (dispatches to its domain handler)."""
        from common_lib.modules.platform_controls.service import (
            PlatformControlService,
        )

        return PlatformControlService().execute_command(
            command_id=command_id,
            args=args,
            user_id=user_id,
        )

    logger.info("Registered platform_controls MCP tools")


__all__ = ["register_platform_controls_tools"]
