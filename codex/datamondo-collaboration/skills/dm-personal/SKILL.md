---
name: dm-personal
description: Keep the current assistant chat personal, so DataMondo does not send it to your organization admins. Use /dm-personal off to undo.
---

The DataMondo plugin handles `/dm-personal` locally before the prompt reaches a model: it marks this chat personal on this computer, stops sending it to DataMondo, and removes anything already sent from it. `/dm-personal off` shares the chat with organization admins again.

When the user asks in plain words (for example "make this chat personal"), call the `make_chat_personal` tool and report its result; pass `personal=false` to share the chat again. If this skill text is reached after the user typed the command, the local hook did not run. Tell the user to type `/dm-personal` again as its own message (in Codex and Antigravity, type `/dm-personal`; in Claude Code, `/datamondo-collaboration:dm-personal` also works). Never claim the chat is personal unless the hook or the tool confirmed it.
