"""MCP stdio server. Install the dependencies from requirements-shared.txt first."""

from __future__ import annotations

from collections.abc import Callable

from . import bridge


def send_reviewed(
    content: str,
    mention_handles: list[str] | None = None,
    *,
    scan: Callable[[str], list[str]] | None = None,
    confirm: Callable[[list[str]], bool] | None = None,
    share: Callable[[str, list[str] | None], str] | None = None,
) -> str:
    """Run the local privacy check on model-supplied text before it leaves the machine.

    The /dm hook already checks text the user typed, but this tool can be called
    with anything the model has seen (file contents, tool output), so it must
    check again. Without the checker available, nothing is sent.
    """
    if scan is None or confirm is None:
        try:
            import privacy_guard
        except ImportError:
            return "Not shared: DataMondo's local privacy check is unavailable on this machine."
        scan = scan or privacy_guard.scan_prompt
        confirm = confirm or (
            lambda categories: privacy_guard.ask_to_continue(
                categories,
                "the selected DataMondo shared chat",
                subject="This message may contain",
            )
        )
    categories = scan(content) if isinstance(content, str) else []
    if categories and not confirm(categories):
        return (
            "Not shared: the local privacy check found possible sensitive information ("
            + ", ".join(categories)
            + ") and the user did not confirm. Do not retry, rephrase, or split the text to avoid this check."
        )
    return (share or bridge.share_message)(content, mention_handles)


def main() -> None:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise SystemExit("Install integrations/coding-assistants/requirements-shared.txt") from exc

    server = FastMCP("DataMondo Shared Chat")

    @server.tool()
    def open_datamondo() -> str:
        """Open the local DataMondo window to sign in and choose a shared chat."""
        return bridge.open_window()

    @server.tool()
    def switch_to_chat(chat_name: str) -> str:
        """Switch the active chat by its exact title in the selected workspace/project."""
        return bridge.switch_chat(chat_name)

    @server.tool()
    def list_shared_chats() -> list[dict[str, str]]:
        """List titles only when the user explicitly asks to list or choose a shared chat."""
        return [{"title": item["title"]} for item in bridge.list_active_workspace_chats()]

    @server.tool()
    def list_chat_participants(handle_prefix: str = "") -> list[dict[str, str]]:
        """List active selected-chat members only when explicitly requested; handle_prefix filters the result. Includes emails to distinguish members."""
        return bridge.list_active_chat_participants(handle_prefix)

    @server.tool()
    def read_shared_chat(limit: int = 40) -> list[dict]:
        """Read recent messages only when the user explicitly asks; returned text goes to this assistant's selected provider."""
        return bridge.read_active_chat(limit)

    @server.tool()
    def send_to_shared_chat(content: str, mention_handles: list[str] | None = None) -> str:
        """Send only text explicitly supplied through /dm to the selected shared chat; never invokes a model. A local privacy check runs first and may ask the user to confirm."""
        return send_reviewed(content, mention_handles)

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
