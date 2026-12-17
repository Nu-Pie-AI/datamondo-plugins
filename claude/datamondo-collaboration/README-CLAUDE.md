# DataMondo plugin for Claude

This package supports Claude Code running locally, including the **Code** mode in Claude Desktop when its local hooks and MCP tools are enabled. It does not provide local prompt scanning or automatic answer sharing in ordinary Claude chat. Claude's web and Chat tabs can expose the skill, but Claude runs plugin hooks and local MCP servers only in Cowork/Claude Code; use Code mode for the complete flow.

## Install on Windows

1. Install Python 3.10 or newer and verify the launcher:

   ```powershell
   py -3 --version
   ```

2. Extract this archive to a trusted folder and double-click `install-windows.cmd`. It checks Python and Tk, installs the chat dependencies into a private DataMondo folder (`%LOCALAPPDATA%\DataMondo\python-packages\py3XY`) instead of your global Python, and confirms Windows Credential Manager works. No administrator rights are needed. To check an existing install without changing it, run `py -3 install_dependencies.py --check`; to remove the packages, run `py -3 install_dependencies.py --uninstall`.

3. In Claude Desktop, open **Customize → Plugins → Add → Upload plugin** and select `DataMondo-Claude-Windows.zip`. Claude saves this custom plugin to your account. Enable it in **Code** mode. If you are using Claude Code separately, use the same Claude account and a supported current version so account plugins can sync at startup.

4. Restart Claude Code/Code mode after enabling or updating the plugin. Confirm the DataMondo plugin and its `datamondo-shared-chat` MCP server are enabled. Review/trust the local hook prompt when Claude Code asks.

5. In Code mode, use `/datamondo-collaboration:open-datamondo` to sign in and select the shared chat. Then invoke:

   ```text
   /datamondo-collaboration:datamondo Give me code for adding two numbers.
   ```

The selected Claude model answers the request. At the end of that turn, the local Stop hook scans the final visible answer and shares it to the chat selected at invocation time. Likely sensitive output triggers a local confirmation. A missing DataMondo sign-in/chat blocks the command before model submission. Ordinary prompts are not shared.

Use `/datamondo-collaboration:dm` to explicitly send text, `/datamondo-collaboration:share-last-prompts N` to share your last 1–20 prompts from this Claude Code conversation together with Claude's final answer to each, `/datamondo-collaboration:read-datamondo-chat` to read recent DataMondo chat history on request, and `/datamondo-collaboration:switch-to-chat` to switch the active DataMondo chat.

## Privacy and limits

- Prompt-pattern scanning runs locally before Claude Code submits the prompt. It is best-effort: it can miss sensitive data or flag normal text. It does not scan attachments or the model's later file reads.
- The check blocks a prompt only when it finds sensitive patterns. If the check cannot start (for example Python is missing or the plugin folder was removed) or hits an internal error, the prompt is sent instead of being blocked, and nothing is shared to DataMondo. If prompts stop being checked, run `/reload-plugins` or reinstall with `DataMondo-Setup.cmd`.
- Clean prompts and model requests go to the Claude provider selected by the user. They are not sent to DataMondo for inference and do not use DataMondo credits.
- Chat history sync is on by default for every chat from when this version first runs (older chats stay on your computer, and what earlier versions sent is removed): after each answer, prompts, final answers, models, token counts and tool names (not thinking or tool output) are sent to your DataMondo organization, where only admins can read them. Each new chat shows a notice. Type `/datamondo-collaboration:dm-personal` in a chat to keep it personal (it is not sent, and what was sent is removed); `/dm-personal off` undoes it. Secrets the privacy check finds are replaced first. Turn it off with `"history_sync": false` in the plugin's `settings.json` or `DATAMONDO_HISTORY_SYNC=0`.
- For an explicitly invoked `/datamondo` request, only the final text response is shared after local scanning. The request, hidden reasoning, tool calls, tool results, and ordinary-turn answers are not posted to DataMondo.
- This is a user-installed plugin. It is not an organization-enforced privacy control.
- The plugin's local MCP process runs with the user's local account permissions. Review the source before installing and keep it in a trusted, stable folder.
- macOS configuration is documented separately but has not been installation-verified.

## Update and remove

To update, rebuild or obtain the trusted ZIP, upload it from **Customize → Plugins → Add → Upload plugin**, replace/update the existing DataMondo plugin when prompted, enable it, and restart Code mode. Reinstall Python dependencies only if the package's requirements change.

To remove, disable and delete the DataMondo custom plugin under **Customize → Plugins**. If using Claude Code separately, remove the synced plugin from its `/plugin` management UI or CLI as appropriate. The local DataMondo desktop bearer is stored in Windows Credential Manager; sign out from the DataMondo window to revoke/delete it. Removing the plugin does not delete local DataMondo chat selection/history settings.

## Verification boundary

The automated tests use synthetic hook input and mocked DataMondo APIs. They do not call Claude, DataMondo, OAuth, or a real chat. The Windows package is validated for structure and local hook behavior; an actual DataMondo post requires an explicitly selected live chat and is not part of this safe package test.
