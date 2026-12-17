# DataMondo coding-assistant integration

This local package connects Codex, Claude Code, and Antigravity to DataMondo shared chats. It does not route model inference through DataMondo.

## What it does

- A local prompt hook looks for common sensitive-data patterns before the prompt is sent to the selected assistant provider. If it finds a possible match, a local dialog shows category names and lets the user Continue or Cancel. The prompt and matching text are not sent to DataMondo by the guard.
- `/open-datamondo` opens a separate chat window where the user signs in, selects an authorized workspace/project/chat, creates an organization shared chat, switches chats, and invites active teammates.
- The DataMondo chat window has a light/dark theme toggle and remembers the selected appearance on this device.
- `/switch-to-chat <exact title>` switches chats locally before the Codex model sees the command. Typing `/switch-to-chat` by itself shows accessible chat titles in Codex.
- In Codex, `/dm @handle message` is handled by the trusted local prompt hook: it scans only the text after `/dm`, asks locally before sharing likely sensitive text, posts only that explicit message to the selected DataMondo chat, and blocks the Codex turn so that text is not sent to Codex's model. If a generated collision-safe handle is used, the integration resolves its recipient ID and substitutes the backend-recognized display name in the posted mention text. A failed or unverified send is also blocked from the model. Ordinary messages are not routed based on `@name` alone.
- In Codex, invoke the packaged skill as `$datamondo <request>` to use the currently selected model and, when the turn ends, share only Codex's final text response to the DataMondo chat selected when the request began. The local hook verifies the selected DataMondo session/chat before the model runs, binds the route to that Codex session and turn, and rejects a response if the selected chat changed. It scans the response locally and asks before sharing if it detects likely sensitive data. The response is saved as a human-only chat message: DataMondo inference and credits are not used. Other prompts and model responses are not shared automatically. `/datamondo` is not a registered Codex slash command; the prompt hook recognizes it only as a best-effort alias when that hook is enabled and trusted.
- For other hosts, `/dm @handle message` uses the explicit shared-chat skill/tool flow. Sharing the immediately preceding assistant response remains a separate, explicit skill action; the Codex pre-model hook cannot read or infer that response.
- `$read-datamondo-chat` (or a plain-language request to show recent messages) reads the selected shared chat on demand and renders the result in the assistant conversation. Replies do not appear in Codex automatically while it is idle; fetched chat text is provided to Codex's selected model provider.
- In the DataMondo window, users can choose a saved **Codex conversation** by its title, project folder, and recent activity, then optionally enable **Show new replies in Codex on my next prompt**. The selector reads local thread metadata from Codex app-server `thread/list` using its indexed-metadata-only option; it does not request conversation messages or send anything to DataMondo. If app-server is unavailable, it falls back to conversations observed by the local prompt hook and identifies them by project and short ID. On the selected Codex conversation's next ordinary prompt, the hook syncs new messages from other teammates and assistant replies in the selected DataMondo chat; it does not replay history or import the current user's own messages. Codex does not support a plugin-created incoming message while the conversation is idle, so at least one prompt must be submitted to trigger the hook.

### Claude Code and Antigravity reply sync

The DataMondo window also has separate, opt-in reply-sync selectors for **Claude Code** and **Antigravity**. A conversation appears only after its local hook has observed it. Select the intended conversation and enable its checkbox. The next prompt in that exact conversation fetches only messages newer than its saved cursor and adds them as a distinct **New DataMondo messages** section before the assistant answers. Antigravity's `PreInvocation` hook runs before each model invocation, but the cursor prevents repeat injection during later invocations. Nothing is pushed into an idle assistant window. Antigravity conversation IDs are matched exactly; the integration does not inspect its transcript or internal conversation database. Its picker uses workspace, last-seen time, and a short ID because the app provides no documented external conversation-list API. Hook-observed Antigravity subagent conversations may also appear in that list; selecting a different ID does not receive the parent conversation's replies.

Claude support here means **Claude Code**, whose `UserPromptSubmit` hook can add context to its conversation. **Claude web and mobile do not run this local hook**, so they cannot receive automatic inbox sync through this package. A remote MCP connector could let those surfaces fetch messages when the model chooses to call a tool, but that is a different, non-deterministic cloud trust/privacy design and is not implemented here. In both supported local hosts, prompt scanning stays local; prompt text is not included in DataMondo session or message requests. Incoming shared messages are also scanned locally before they are added to assistant context. Replies still go to the assistant's selected model provider; DataMondo model routing and credits are not involved.

Ordinary prompts and assistant replies are never copied to DataMondo automatically. Only an explicit `$datamondo <request>` skill invocation shares its final text response; `/dm` and the chat window share only text the user explicitly enters. These messages are stored in DataMondo as human-only messages (`response_mode: "human"`); the backend source saves them without provider inference or credit reservation. The `$datamondo` model request continues to use the provider selected in Codex and does not consume DataMondo credits.

In Codex, type the command directly in the normal composer, for example:

```text
/dm @alex Please review the migration plan.
```

To ask Codex to answer a prompt and then share only its final text answer in the selected DataMondo chat, invoke the `datamondo` skill:

```text
$datamondo give me code for adding two numbers
```

The model request still goes to the provider selected in Codex. The answer is sent to DataMondo after the turn ends, after a local PII scan, and appears as a message from your DataMondo account. If a possible sensitive value is detected, the hook asks before sharing it. A plugin description cannot register `/datamondo` as a native Codex slash command; the supported invocation is `$datamondo`.

To see teammates in the selected shared chat, submit `/dm @` in the composer. Codex calls the explicit participant-list MCP tool and presents display names, emails (when supplied by the authorized participant API), and safe `@handles` as Markdown in the conversation. The selected model provider receives those returned member details. The tool runs only for this explicit picker request, not ordinary prompts. Choose a handle and submit `/dm @handle your message`; that message is handled locally by the hook and is not sent to the Codex model. To narrow the list, submit `/dm @ali`. Likewise, submit `/switch-to-chat` to see accessible chat titles as Markdown, then submit `/switch-to-chat exact chat title` to switch using the MCP tool. The command text reaches Codex's selected provider so it can call the tool; the lists appear after pressing Enter, since Codex plugins do not provide live server-backed typeahead while the user is typing.

The hook posts the text after `/dm` to the already selected shared chat, then stops that prompt before model submission. The hook must be enabled and trusted for this behavior. Codex does not register `/dm` as a built-in slash-menu command: this package relies on the typed prefix reaching the `UserPromptSubmit` hook. If Codex consumes `/dm` as an unsupported command before the hook runs, this direct path will not work on that host version. The same hook handles `/switch-to-chat` before the model. The `dm` skill can be explicitly selected with Codex's skill picker or `$dm`, but that tool-based path includes the request in the selected model's context. To share a previous assistant answer, invoke `$dm share-last`; the direct `/dm` hook cannot read prior assistant messages.

To share recent prompts and their answers from the active assistant conversation, use `/dm-last N` in Codex or Antigravity, or `/datamondo-collaboration:share-last-prompts N` in Claude Code. Choose 1–20. The local hook reads the last N user-authored prompts from that same conversation, each paired with the assistant's final visible answer to it (text after its last tool call; answers over 6,000 characters are shortened). It scans the collected text locally, asks for confirmation when it detects likely sensitive information, and sends the exchanges as one Markdown message to the chat already selected in the DataMondo panel. It never includes thinking, intermediate commentary, tool calls or output, attachments, or another conversation's history.

For `$datamondo` to work, the `datamondo` skill must be available and both the package's `UserPromptSubmit` and `Stop` hooks must be trusted and enabled. Codex's Stop event supplies `last_assistant_message`; the integration uses that field rather than reading the unstable local transcript format. It stores only the Codex session/turn identifiers and selected chat ID locally while the turn runs. If the Stop hook is disabled, untrusted, times out, or cannot confirm the API send, the answer may not reach DataMondo; check the panel before retrying to avoid duplicates. `/datamondo` is only an optional best-effort local hook alias.

## Chat history and token usage sync (on by default)

Once you sign in, the plugin sends your Claude Code, Codex and Antigravity chats to your DataMondo organization, starting when this version of the plugin first runs on the computer; older chats and turns stay on the computer, and anything earlier versions sent from it is removed from DataMondo. For each chat it sends each prompt, the final answer, the model, token counts (input, output, cached, thinking), and the names of tools and skills used. A background run after each answer sends what changed. The first prompt of every new chat shows a notice that organization admins can see it.

To keep one chat personal, type `/dm-personal` in it (in Claude Code, `/datamondo-collaboration:dm-personal` also works). That chat is no longer sent, and what was already sent from it is removed from DataMondo. `/dm-personal off` shares it again. It does not send thinking, tool output or file contents the assistant read, and anything the privacy check would flag (keys, passwords, emails, card numbers and similar) is replaced with a label first. Chats go to the organization picked in the plugin, or your first organization. Only organization admins can read them, and they see the token usage on the member usage page, and DataMondo suggests skills that could cut repeated work.

To turn it off, set `"history_sync": false` in `settings.json` in the plugin's DataMondo data folder, or set the environment variable `DATAMONDO_HISTORY_SYNC=0`. Already-sent chats stay in DataMondo.

## Privacy and limits

The detector is best-effort. It can miss sensitive text and can flag ordinary text. On ordinary prompts it scans only the submitted prompt string, not attachments or content the assistant reads later. The explicit `/dm-last N` action separately scans the selected previous prompts and answers locally before sharing them. Choosing Continue sends the checked text to its selected destination. In Claude Code, Codex and Antigravity a prompt is blocked only when the check finds sensitive patterns: if the hook cannot start or hits an internal error, the prompt is sent (with a notice when the hook could run) and nothing is shared to DataMondo. Reinstall with `DataMondo-Setup.cmd` if prompts stop being checked. Blocking in a hook does not guarantee the host app removes the typed prompt from its own local history.

Files and images can be shared to the selected chat, either by asking the assistant (for example "send `auth.py` and the screenshot to Ali", tool `share_files_to_chat`, full paths, up to 10 files of 100 MB each) or with the panel's attach button. Files are sent as they are, without the privacy check; any message text sent with them is still checked. The chat must belong to a project. Teammates can download shared files: when the assistant reads the chat and a message has files, it says who shared which file and asks whether to download it; on yes, tool `download_shared_file` saves the file to `Downloads\DataMondo` (or a folder the user names) without opening it. In the panel, click a file name under a message to save it. Downloading needs the DataMondo API's attachment download route (2026-12).

Reading the chat never posts to it. The send tool refuses text that repeats messages it read from the chat in the last 15 minutes, and earlier prompts and answers are shared only with `/dm-last N` or `/datamondo`.

When `$read-datamondo-chat` is explicitly used, shared-chat text is returned to the assistant and therefore enters that assistant's selected provider context. The user should choose that provider with the workspace's data rules in mind.

Automatic reply sync is off by default and requires an explicit opt-in in the DataMondo window. The user selects both the DataMondo shared chat and the Codex conversation that should receive replies. When enabled, new teammate messages are checked locally for the same best-effort sensitive-data patterns before they are added to that Codex conversation's selected model context; messages that match require local confirmation. If the user declines, those messages are skipped by automatic sync and remain available in DataMondo or through the explicit read skill. The submitted Codex prompt is never included in the DataMondo session or chat-history requests. Only the non-secret enable flag, selected chat ID, selected Codex session ID, and last-seen message ID are stored in the local DataMondo application-support directory; message bodies and bearer credentials are not stored by the sync feature. New replies are collected on the selected Codex conversation's next ordinary prompt, without needing a specific “show new messages” request. The hook displays them in a separate Markdown section before answering that prompt. The latest six new messages are added to one turn, each limited to 1,200 characters. `/dm` and `/switch-to-chat` retain their current explicit behavior. Turning off the checkbox stops future polling immediately.

The bearer credential is stored in Windows Credential Manager or macOS Keychain through `keyring`; unsupported backends are rejected. A non-secret API origin and the active workspace/chat IDs are stored in the user's DataMondo application-support directory. Prompt text and bearer credentials are not written there. The API origin is supplied by the package/deployment configuration and is not shown in the chat window; existing saved settings remain supported. The target must serve first-party OAuth and the chat routes; this repository's source definition alone does not prove a live deployment has those routes.

Workspace, project, chat, participant, mention, and role authorization remain enforced by DataMondo on every API request. The plugin does not create credentials, memberships, or access rights.

## Windows setup

### One-click install and update (recommended for teammates)

Teammates download `DataMondo-Setup.cmd` once from `https://storage.googleapis.com/datamondo-desktop-releases-us-central1/assistant-plugins/setup/DataMondo-Setup.cmd` and double-click it whenever they want to install or update. Each run fetches the current `datamondo-setup.ps1` from the same folder, finds Claude Desktop, Codex and Antigravity on the PC (or takes `-Plugin claude-code,codex`), downloads `latest.zip` only when a newer version is published (checked against the published SHA-256), and installs the Python packages only when they are missing or `requirements-shared.txt` changed. If Python is missing or older than 3.10, it first installs Python 3.13 for the current Windows account (winget, else the Authenticode-checked python.org installer; no administrator rights) and continues; the standalone Antigravity installer does the same. `-Force` reinstalls. Downloads and state live in `%LOCALAPPDATA%\DataMondo\setup`.

**From GitHub (preferred).** When git can read the private marketplace repo [Nu-Pie-AI/datamondo-plugins](https://github.com/Nu-Pie-AI/datamondo-plugins) without a prompt (after `gh auth login` and `gh auth setup-git`), the setup installs from it:

- Claude Code, including the Claude Desktop Code tab (its bundled `claude.exe` is used when `claude` is not on PATH): `plugin marketplace add Nu-Pie-AI/datamondo-plugins`, `plugin install datamondo-collaboration@datamondo`, then `plugin update`. It sets the user variable `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1`, because in-session installs and updates do not fall back from SSH to HTTPS. It notes an uploaded Desktop copy so the teammate can remove it and avoid a double privacy check.
- Codex: `codex plugin marketplace add Nu-Pie-AI/datamondo-plugins --ref main --sparse .agents/plugins --sparse codex` (later `marketplace upgrade`), then `codex plugin add datamondo-collaboration@datamondo`. An earlier local copy (`~/.codex/plugins/datamondo-collaboration` and its `~/.agents/plugins/marketplace.json` entry) is removed and backed up.
- Codex hooks point at `%LOCALAPPDATA%\DataMondo\codex-hooks\privacy_guard.py`, a copy of `codex_hook_launcher.py` that runs the newest installed plugin's guard. The hook command therefore never changes on plugin updates, and Codex asks for approval only once.

Teammates can then update without the setup tool: `/plugin marketplace update datamondo` (or turn on auto-update in `/plugin`) and `codex plugin marketplace upgrade datamondo`. Run the setup again when the Python packages change.

**Without GitHub access** the setup falls back to the zip. Codex is copied to `~/.codex/plugins/datamondo-collaboration` and added from a local marketplace. Claude Desktop gets the zip in Downloads plus the three upload steps. The setup prints how to get GitHub access. Antigravity always runs its own installer.

`publish-to-gcs.ps1` uploads the setup files on every release (`-SetupOnly` uploads only them). With `-MarketplaceRepo <checkout of datamondo-plugins>` it then rebuilds that repo from the published Claude Code and Codex `latest.zip` with `build_marketplace.py` and commits; `-PushMarketplace` pushes. `-MarketplaceOnly` does only that step.

### Manual setup


Use a trusted private Git checkout that contains this package. Install Python 3.10 or newer with the `py` launcher and Tcl/Tk. From this directory, run `install-windows.cmd` (or `py -3 install_dependencies.py`). It installs `requirements-shared.txt` into a private per-user folder, `%LOCALAPPDATA%\DataMondo\python-packages\py3XY`, which the hooks, MCP server and chat window load ahead of global site-packages. Packages already installed with `pip install --user` keep working when that folder is absent.

A source checkout has no packaged API origin. Set `DATAMONDO_API_URL` to the DataMondo API origin before starting the assistant. Release ZIPs carry the origin in `dm_shared/build_config.json`, written by the packer from its required `--api-url` argument.

Load this directory as a local plugin in the assistant, using its supported plugin installer or local plugin path. The package provides these host files:

- Codex: root `plugin.json`, `mcp.json`, and `hooks/hooks.json`.
- Claude Code: `.claude-plugin/plugin.json`, `.mcp.json`, and `hooks/claude-hooks.json`.
- Antigravity: `.antigravity-plugin/plugin.json`, `mcp_config.json`, and root `hooks.json`.

The Windows MCP configs use `py -3` and assume the dependencies were installed into the same Python launcher environment. Review the source, then explicitly trust/enable the privacy hook in each host. Codex displays a hook trust review; Antigravity has its hook customization controls; Claude Code applies plugin hooks when the plugin is enabled. A hook can run local code with the prompt text, so only trust a reviewed copy.

### Codex hooks

Current Codex releases do not run hooks bundled inside a plugin, so in the Codex package `hooks/hooks.json` is only a template. When Codex is installed (`%USERPROFILE%\.codex`, or `CODEX_HOME`), `install-windows.cmd` also writes the DataMondo `UserPromptSubmit` and `Stop` hooks into the user's Codex hooks file, `~/.codex/hooks.json`, pointing at the folder the installer runs from. Extract the package to a permanent folder before running it; if you move the folder, run the installer again. Other hooks in that file are kept, earlier DataMondo entries are replaced rather than duplicated, and the previous file is saved next to it as `hooks.json.datamondo-backup-<time>`. Restart Codex and approve the DataMondo hooks when Codex asks you to review them. `--check` reports whether they are registered, `--uninstall` removes them along with the packages, and `--no-codex-hooks` leaves the Codex hooks file alone.

### Claude Desktop and Claude Code

Build the Claude upload package with `py -3 integrations/coding-assistants/package_claude_plugin.py --api-url https://<api-origin>`. The ZIP contains the Claude manifest, local MCP server, hooks, shared-chat skills, and setup notes; it excludes Codex and Antigravity host configuration. In Claude Desktop, use **Customize → Plugins → Add → Upload plugin** and select the generated ZIP. The plugin is saved to the signed-in Claude account. Enable it, then use **Code** mode for local hooks and MCP. In ordinary Claude chat, the skill may be visible but the local prompt guard, local MCP server, and automatic Stop-hook answer sharing do not run.

In Code mode, `/datamondo-collaboration:datamondo <request>` first validates the locally selected DataMondo chat for that Claude Code session. At turn completion, a one-shot local Stop hook scans and shares only Claude Code's final visible response. Ordinary prompts are not shared. See `README-CLAUDE.md` for Windows install/update/removal commands and limits. The feature is local-plugin tested; macOS is documented but has not been installation-verified.

### Antigravity desktop: standalone Windows package

The ZIP includes `install-antigravity-windows.cmd`, `setup-antigravity-windows.ps1`, `INSTALL-ANTIGRAVITY-WINDOWS.md`, and a nested `datamondo-collaboration` plugin directory. Extract the ZIP with Windows **Extract All**, then double-click the `.cmd` installer. It installs the Python dependencies for `py -3`, checks Python Tk support and the Windows Credential Manager backend, and stages the plugin under `%USERPROFILE%\.gemini\config\plugins`. It does not require the `agy` CLI or administrator access. On update, the previous plugin directory is preserved under `%USERPROFILE%\.gemini\config\plugin-backups`, outside Antigravity's plugin discovery folder. The Antigravity package includes its own `/datamondo` skill and local `PreInvocation` + `Stop` hooks to share only the final visible answer from an explicitly routed turn.

To build this ZIP from the checked-out source, run `py -3 integrations/coding-assistants/package_antigravity_windows.py --api-url https://<api-origin>`. It writes a timestamped ZIP under the current user's Downloads folder and excludes caches, test data, and other assistant-host configuration files.

Restart Antigravity after installation. Open **Customizations → Installed → DataMondo → Hooks** to review the `datamondo-privacy-check` `PreInvocation` hook. In its **MCP** tab, confirm the server is **Ready** and shows seven tools enabled. The package's `enabledTools` allowlist exposes all seven DataMondo actions; crossed-out tool labels are status indicators, not switches. Antigravity may still prompt you to approve individual calls. Then sign in and select a chat and Antigravity conversation in the DataMondo shared-chat window. Reply sync is per-user and off until explicitly enabled there. No credentials, account state, selected chat, or reply cursor are packaged.

The installer path has been exercised in a disposable Windows profile. This computer's Antigravity app lists the currently installed DataMondo plugin, its skills, a Ready MCP server, and the privacy hook in the plugin Hooks tab. The Windows Antigravity package exposes four supported skills and omits the Codex-only mode. A teammate installation and live OAuth on another computer still require verification on that computer.

Open the DataMondo window from the assistant's command or skill picker (`open-datamondo`; a host may add a plugin namespace). Choose Google or Microsoft to sign in. Sign-out revokes the DataMondo desktop credential and deletes it from the OS store. The API origin is configured by the integration package rather than entered in the window.

Do not configure an API origin from an untrusted source. No bearer is entered in a config field, shell, file, or environment variable.

## macOS notes

macOS is documented but not installation-verified. Use Python 3, PySide6-Essentials, and the system Keychain backend. Install dependencies with:

```sh
python3 -m pip install --user -r requirements-shared.txt
```

For each host, copy the `.macos` configuration over the corresponding default file before installing the plugin: `mcp.macos.json` to `mcp.json`, `.mcp.macos.json` to `.mcp.json`, and `mcp_config.macos.json` to `mcp_config.json`. For Claude, point `.claude-plugin/plugin.json` at `./hooks/claude-hooks.macos.json`; for Antigravity, copy `hooks.macos.json` to `hooks.json`. Codex's hook file already has a Windows override and a `python3` command for macOS. Review and enable hooks in each assistant. The configuration and OAuth callback have not been exercised in macOS desktop apps.

Antigravity's hook runner does not expose a block-on-launch-failure setting in its current hook contract. If its local command cannot start, the host may continue without applying the guard. Confirm the hook is active and test it before sending real prompts.

## Commands and host limits

Plugin skills may appear with a host-specific namespace. Use the assistant's command or skill picker to confirm installed names. In Antigravity, consult `INSTALL-ANTIGRAVITY-WINDOWS.md` for the command-to-tool map and confirm the DataMondo MCP server shows seven tools enabled. `/datamondo` runs through Antigravity's local PreInvocation and Stop hooks; a detached local watcher waits for Antigravity to flush the final visible answer before applying the local privacy check and sharing it. The package does not claim live OAuth on another computer.

## Checks

From the repository root:

```powershell
$env:PYTHONPATH = (Resolve-Path 'integrations/coding-assistants').Path
py -3 -m pytest integrations/coding-assistants/tests -q
```

The mocked suite uses synthetic identities and API responses. It does not contact Google, Microsoft, DataMondo, or a model provider.

## Releasing

Each plugin's version is stored only in its manifest (`plugin.json`, `.claude-plugin/plugin.json`, `.antigravity-plugin/plugin.json`). Raise it with `py -3 bump_version.py all` (or name one plugin; `--part minor`, `--set X.Y.Z`).

`publish-to-gcs.ps1 -ApiUrl https://<api-origin>` builds and uploads all three plugins to `gs://datamondo-desktop-releases-us-central1/assistant-plugins`, the bucket the web app's download menu links to (`-Bucket` overrides it). It refuses to publish when the plugin folder has uncommitted changes, when the commit is not on a remote branch, when tests fail, or when a version already exists in the bucket. For each plugin it uploads the versioned ZIP and its `.sha256`, then replaces `latest.zip` and `latest.json` (version, SHA-256, URL, API origin and commit). Add `-DryRun` to run every check and build without uploading.
