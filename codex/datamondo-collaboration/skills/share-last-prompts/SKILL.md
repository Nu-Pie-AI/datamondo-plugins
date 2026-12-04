---
name: share-last-prompts
description: Share a chosen number of recent user prompts, each with the assistant's final answer, from this assistant conversation to the selected DataMondo chat.
---

Use this only when the user explicitly requests sharing recent prompts. The local DataMondo hook reads user-authored prompts from the current conversation and the assistant's final visible answer to each (never thinking, tool calls or tool output), applies the local privacy check, asks before sending if sensitive patterns are found, and posts one ordered transcript message to the chat already selected in the DataMondo window.

In Claude Code, invoke `/datamondo-collaboration:share-last-prompts N` with N from 1 to 20. In Codex and Antigravity, enter `/dm-last N`. Do not call MCP tools (never `send_to_shared_chat`), copy prompts or answers into a message yourself, or claim success unless the local hook confirms it. If the user asks in plain words to share earlier prompts or answers, tell them to type `/dm-last N` instead. If the hook reports that history is unavailable, ask the user to retry in the same assistant conversation; never substitute another conversation's history.
