---
name: datamondo
description: Answer a request with the current assistant model, then share only the final text response to the selected DataMondo shared chat.
---

Use this skill only when the user explicitly invokes `$datamondo` in Codex, `/datamondo` in Antigravity, or `/datamondo-collaboration:datamondo` in Claude Code, or clearly asks to use DataMondo mode.

1. Treat the text after the explicit command as the user's request. Answer it with the currently selected assistant model and normal tools.
2. Do not send the request, prompt context, files, or attachments to DataMondo. Do not call a DataMondo tool to post the request.
3. The local pre-model hook verifies the DataMondo session and selected chat and binds sharing to this turn. In Claude Code, the `UserPromptExpansion` hook verifies the selected chat for the explicit plugin skill invocation. If that preflight is unavailable, fail closed.
4. At turn end, the host's local Stop hook shares only the final visible text response to the chat selected when the request began. Claude Code uses its `last_assistant_message` hook field; Antigravity extracts the latest `PLANNER_RESPONSE` text from its local transcript. Never read or send transcript thinking, tool calls, or tool results. The response is scanned locally and may require user confirmation if it contains likely sensitive patterns.
5. The model request goes to the provider selected in the assistant. This does not route inference through DataMondo or use DataMondo model credits.

Examples: `$datamondo give me code for adding two numbers` in Codex, `/datamondo give me code for adding two numbers` in Antigravity, or `/datamondo-collaboration:datamondo give me code for adding two numbers` in Claude Code.
