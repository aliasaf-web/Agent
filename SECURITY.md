# Security and privacy

## Reporting a problem

On the [repository security page](https://github.com/aliasaf-web/agent/security), use **Report a vulnerability** if available. Otherwise, ask the maintainer for a private contact through a public issue without including sensitive details. Share the Agent version, approval level and steps using dummy files privately. Keep API keys, chat data, screenshots and personal paths out of public reports.

## What to trust

- Choose a provider you trust. The selected service receives your request, model conversation history, reply preferences, explicit attachments and any tool results permitted by your settings or approval. Using a local model can still involve external requests through web tools. Queries and page requests go to the respective services.
- Treat model responses, files and websites as potentially misleading. Text may try to persuade a model to reveal data or run commands. Check the operation, target and destination before approving. Filename and text filters are heuristics. A seemingly ordinary document or image can contain private data.
- Choose a narrow workspace. Review changes starts on. Turning it off allows the operations listed in the [approval levels](README.md#tools-and-privacy). Ask always requests review for each tool. Send shares attachments directly with the chosen provider.
- Check the exact command, target and privilege level. Automatic shell operations require a working network-isolated sandbox. Host commands and external tools can reach beyond the workspace and may use the network. Only configure trusted MCP servers. They start as your user during discovery.
- Administrator requests, service changes, logs, recycling and unconfined commands require review. Commands can have lasting effects even after failure or cancellation. Use the desktop authentication prompt for administrator access. Never run Agent as root.
- File operations recheck reviewed inputs and refuse destination conflicts. Preserve backups. Output from tools and models may contain private information. Review the destination before sharing, particularly when switching providers or sending a web request after a local lookup.
- Protect your local account. Chats and image previews are stored unencrypted. Other processes running as you may read or change them. Diagnostic files use restricted permissions and contain activity metadata. Clearing them cannot erase another service's records. See the [local data guide](README.md#diagnostics-and-local-data).

## Development checks

Test both approved and denied paths, stopping while a dialog is open, and restoration after provider failure. Use synthetic data and simulated providers. Keep new log events limited to fixed names and never include user-controlled arguments.
