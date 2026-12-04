---
name: dm
description: Send a message to the selected DataMondo shared chat when the user asks in plain words (for example "tell Ali the build is fixed" or "mention Sara and send this") or with /dm.
---

In Codex, the trusted local `UserPromptSubmit` hook handles `/dm @handle message`
before the message reaches Codex's model. The hook scans the message locally,
asks before sharing likely sensitive text, posts only the text after `/dm`, and
blocks the Codex turn after the send attempt. Do not call an MCP tool for an
ordinary Codex `/dm @handle message`; the hook owns that path.

In Codex, `$datamondo request` invokes the dedicated DataMondo skill: answer the
request after `$datamondo` with the currently selected Codex model and normal
tools. Do not reinterpret it as `/dm`, do not call a DataMondo tool to send the
request, and do not ask the user to repeat it with `/dm`. The local prompt hook
verifies the selected DataMondo chat before the model runs, and the local Stop
hook shares the final text response to that chat. Do not claim the response was
shared unless the Stop hook confirms it. The request itself is not sent to
DataMondo. `/datamondo` is only a best-effort local hook alias, not a registered
Codex slash command.

For the explicit member picker `/dm @` (or `/dm @prefix`), call
`list_chat_participants` and present the result as a Markdown list of handle,
display name, and email. For a prefix, pass its text without `@` as
`handle_prefix` so only matching members are returned. The user requested
emails to distinguish teammates; the selected model provider receives those
returned details. This list is loaded only for an explicit picker request,
never on ordinary prompts.

Use this skill for explicitly requested shared-chat actions that need the MCP
tools, such as sharing the immediately preceding assistant response. In hosts
without the Codex direct hook, the model receives the explicit command and
calls the tool described below.

When the user asks, in plain words or with `/dm`, for a message to be sent to shared chat:

1. Call `send_to_shared_chat` with the full explicit message text and `mention_handles: ["handle"]`. The local integration resolves the handle to the active participant ID and normalizes generated collision-safe mention text to the display name required by DataMondo's mention validation.
2. Never send the rest of the user's prompt, prior context, file contents, attachments, or an assistant response unless the user explicitly asked for that text to be sent.
3. If multiple `@handles` are explicitly included, pass each handle and preserve the full message exactly.
4. If no active chat is selected, tell the user to run `/open-datamondo` and choose one. Do not create or select a chat implicitly.
5. Report only whether sending succeeded or failed. Do not quote the message back.

When the user explicitly asks this skill to share the last response (for example, `$dm share-last` in Codex), that authorizes sharing only the immediately preceding assistant response. Send that exact response (and any explicit @handle) through `send_to_shared_chat`; never add unrelated conversation context. The Codex pre-model `/dm` hook cannot access the preceding assistant response, so do not type `/dm share-last`.

For `/dm message` with no mention, share the exact text as a regular chat message with no notifications.
