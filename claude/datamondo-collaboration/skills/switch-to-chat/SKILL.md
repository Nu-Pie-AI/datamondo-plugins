---
name: switch-to-chat
description: Switch the active DataMondo shared chat by its exact chat title.
---

In Codex, `/switch-to-chat` is handled through the DataMondo MCP tools so the result appears in the conversation as normal Markdown. When the user submits `/switch-to-chat` without a title, call `list_shared_chats` and show a numbered Markdown list of accessible titles. When the user provides an exact title, call `switch_to_chat(chat_name=...)` and report the result. Never guess a title or switch chats without an explicit user request. The list appears after submit rather than as live typeahead.

Do not send prompt text or conversation history when listing or switching chats.
