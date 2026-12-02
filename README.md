# DataMondo plugins

Built DataMondo plugins for Claude Code and Codex. This repo is written by the release
script (`integrations/coding-assistants/publish-to-gcs.ps1` in Nu-Pie-AI/DataMondo);
do not edit it by hand.

## First time on a laptop

1. Run `DataMondo-Setup.cmd` once. It installs the Python packages the plugins need,
   registers the Codex privacy hooks, and adds this marketplace to Codex.
2. Make sure git can reach this private repo without asking for a password:
   `gh auth login`, then `gh auth setup-git`. Without a GitHub SSH key, also set the
   user environment variable `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1`.
3. Claude Code:
   ```
   /plugin marketplace add Nu-Pie-AI/datamondo-plugins
   /plugin install datamondo-collaboration@datamondo
   ```
   In `/plugin` > Marketplaces > datamondo, turn on auto-update.
4. Codex (the setup tool already does this):
   ```
   codex plugin marketplace add Nu-Pie-AI/datamondo-plugins
   codex plugin add datamondo-collaboration@datamondo
   ```

## Updating

- Claude Code: automatic with auto-update on, or `/plugin marketplace update datamondo`.
- Codex: `codex plugin marketplace upgrade datamondo`, then restart Codex.
- Python packages or hooks changed: run `DataMondo-Setup.cmd` again.

`release.json` shows the versions and the DataMondo commit they were built from.
