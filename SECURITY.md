# Security and privacy

## Reporting a problem

On the [repository security page](https://github.com/aliasaf-web/agent/security), use **Report a vulnerability** if available. Otherwise, ask the maintainer for a private contact through a public issue without including sensitive details. Share the Agent version, approval level and steps using dummy files privately. Keep API keys, chat data, screenshots and personal paths out of public reports.

## What to trust

- Choose a provider you trust. The selected service receives your request, recent model history, reply preferences, explicit attachments and any tool results permitted by your settings or approval. Using a local model can still involve external requests through web tools. Queries and page requests go to the respective services.
- Treat model responses, files and websites as potentially misleading. Text may try to persuade a model to reveal data or run commands. Check the operation, target and destination before approving. Filename and text filters are heuristics. A seemingly ordinary document or image can contain private data.
- Use a narrow workspace. **Balanced** permits automatic research, ordinary reads and new files. **Autonomous** additionally permits certain edits and terminal commands that change files. A terminal command that only reads needs no approval where Agent can confine it so that nothing is writable; a command that asks for root is always reviewed. **Ask always** requests approval for each tool. Pressing Send shares your message and explicit attachments in all modes. Disable terminal and installation requests when unnecessary.
- Software is installed by running this machine's own package manager command, shown for review before it runs. Agent has no table of supported distributions, so what a command does is decided by the system it runs on: read the command before approving it. A `sudo` command is handed to the desktop authentication dialog and runs with full administrator rights; nothing confines it.
- A model can be wrong about a command, a package name or a distribution. Approval is the control, not the model's confidence. Decline anything you do not understand, and keep backups of data you care about.
- Moving, copying and recycling are reviewed first, and the dialog shows the paths that will be used. Recycling goes to the desktop wastebasket and keeps a record of the original location; it is not shredding. Nothing is overwritten, and hidden or sensitive names are refused.
- The system log can contain device names, addresses and user names, and reading it is always reviewed. A service change runs through the desktop authentication dialog and is verified afterwards. Both tools are offered only when they are actually usable on this machine.
- Commands run as your account unless they start with `sudo`, can reach outside the workspace and may use the network. Commands may have effects even after a failure or cancellation. Never run Agent as root. Enter administrator credentials only in the desktop authentication dialog for an installation you requested.
- Protect your local account. Chats and image previews are stored unencrypted. Other processes running as you may read or change them. Diagnostic files use restricted permissions and contain activity metadata. Clearing them cannot erase another service's records. See the [local data guide](README.md#diagnostics-and-local-data).

## Development checks

Test both approved and denied paths, stopping while a dialog is open, and restoration after provider failure. Use synthetic data and simulated providers. Keep new log events limited to fixed names and never include user-controlled arguments.
