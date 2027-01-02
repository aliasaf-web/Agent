# Agent

A general-purpose AI assistant for conversation, writing, research and tasks that use your computer. This GTK4 and Libadwaita build is packaged for Debian 13 and probes the machine it runs on rather than assuming a distribution. Choose a hosted provider or run a local model. No model or subscription is included.

## Install

Close Agent before upgrading. Download [aliasaf-agent_1.4.0_all.deb](https://github.com/aliasaf-web/agent/raw/refs/heads/main/packages/aliasaf-agent_1.4.0_all.deb) and run these commands from the download folder.

```sh
sudo apt install ./aliasaf-agent_1.4.0_all.deb
aliasaf-agent
```

You can also open **Agent** from the applications menu. See the [release notes](CHANGELOG.md) and [MIT licence](LICENSE).

## Working with Agent

Choose a provider and write in your own language. The selected model gets the request, conversation and available tools. It chooses when to inspect the computer, read a URL, search or act. There are no special routes for particular subjects, programs or distributions. The machine provides its own capabilities. The model can combine them and ask for clarification.

Native tool calls and the JSON fallback share validation and approval. Agent returns a result for each step. A failed lookup can be followed by a different approach or a useful explanation. Repeating an identical operation without progress can pause a turn. There is no total step budget.

A command exiting successfully proves only that it ran. Agent distinguishes inspections, changes and explicit follow-up checks. The model chooses how to check the result and can still misinterpret it. Review the command and evidence before relying on a claim. On an interrupted task the next turn includes completed operation summaries. Check the current state before continuing.

The model can use public search results and exact page URLs. Search uses the model’s terms and ranks results with matching words. A website may require JavaScript or refuse access. Redirects require a separate request. Suggested links can be wrong. Use the source cards to check them.

Use **Copy whole chat** or **Ctrl+Shift+C** to copy messages, code and source links. **Tools and approvals** includes reply preferences shared with the selected provider.

## Provider Settings

1. Open **Provider Settings** at the bottom of the sidebar. Expand a provider and enable it. Enter your API key once. Keep the key field blank to retain a previously saved key.
2. **Test connection** checks access to the model list. **Save** stores the settings and refreshes the list for an enabled provider. Confirm that the provider shows **Key saved**.
3. Click the model name in the writing box. Search across enabled providers, star favourites or pick a recent model. The refresh button reloads lists without sending chat messages. The selected model and cached lists survive restarts.
4. To switch providers mid-chat, choose a model and send your next request. You can share conversation messages and approved action summaries, start fresh or cancel. Direct tool results are excluded from model history.

| Provider | Setup |
| --- | --- |
| Gemini | Google Gemini API key |
| ChatGPT (OpenAI) | OpenAI API key. ChatGPT subscription billing is separate. |
| Claude | Anthropic API key |
| OpenAI Compatible | Versioned base URL such as `https://openrouter.ai/api/v1` and any required key |
| Anthropic Compatible | Versioned base URL for the Messages API and any required key |
| Local LLM (Ollama) | Start Ollama with a model installed. Default base URL is `http://localhost:11434/v1`. Other local OpenAI-compatible servers can use a different URL. |

The app appends the API paths. Keep credentials out of URLs. If discovery is unavailable, enter exact model IDs separated by commas under **Manual model IDs**. These stay alongside discovered models. Some providers include models that do not support chat or are unavailable to your account. The connection test does not run a paid generation.

Agent uses Debian's libsecret-tools and a desktop Secret Service such as GNOME Keyring. If the keyring is missing or locked, the app warns you and uses the entered key for the current session only. Unlock the keyring and save the key again. The app never writes the API key field to the settings or chat files. Use **Forget saved key** to remove a key before changing a custom server address. If an upgrade changes a preset address, Agent disables that connection and shows the old address. Check the new destination before entering a key again. You can remove the old entry in your desktop keyring manager.

On upgrade from 0.3.0, the previous URL, model and saved profiles are imported. Enter keys once because the older version kept them in memory. The original profile files remain on disk. Chat history, the working folder and direct tools are preserved.

## Chat interface

- The rectangular writing box expands as you type. Press **Enter** to send and **Shift+Enter** to insert a line break. Long drafts scroll inside the box. The send button becomes Stop during a request.
- Choose a model inside the writing box or open Provider Settings from there.
- Toggle the sidebar with the top left button. **Tools and approvals** and **Provider Settings** are at the bottom.
- **Recent chats** shows the most recently active conversation first and highlights the open chat. Your first message starts a local save. Each new message updates the same conversation. Opening a chat leaves its order unchanged. Earlier saved chats appear here too.
- **Search chats** checks titles and full message text. Titles come from the first meaningful user message and require no model call. Use the three-dot menu on a chat to **Rename** it or **Delete** it after confirmation.
- The header shows **New chat** or your current chat title. Click the title of a saved chat to rename it.
- Choose the working folder beside the model in the writing box. Hover to see the full path. Changing folders keeps the conversation open. Each chat remembers its workspace. New chats and older chats without a saved workspace use your last explicit choice.
- Your messages appear on the right. Agent replies support basic Markdown headings, bold, lists, web links, inline code and fenced code with a separate copy button. Result cards keep each source link and show timestamps and descriptions when supplied.

## Attachments

Use **+** in the writing box to attach files, folders or images. You can also drop items on the box or paste a screenshot with **Ctrl+V**. Remove an item with **×**. Enter a question and press **Send**, or send the items alone for a description.

Check the provider shown in the composer. Pressing **Send** shares the selected document text, processed images and item names for this request. Ordinary attachments need just one click in every mode. Agent may ask about suspected credentials or sharing history with a different provider. Cancelling keeps the draft.

Sent photos stay visible in the chat. Click a photo to enlarge it and toggle actual size. Documents and folders appear as cards. Image-only messages show the image without an automatic caption. Older chats saved only the filenames, so they show cards.

Agent stores a thumbnail and a larger processed image locally under `~/.local/share/aliasaf-agent/previews/` by default. Deleting the chat also attempts to remove those copies. At startup, Agent checks for orphaned previews. It only removes generated previews older than seven days in old preview folders whose matching chat file is missing. The chat history sent to the model contains names and messages, including anything the model quotes. Agent excludes preview data and the original file contents from subsequent turns. Attach an item again if you need the model to inspect it again.

- Text and source files support UTF-8 and UTF-16 with a byte order mark. Agent extracts text from PDFs, DOCX and ODT on your computer. For scanned pages or graphics, attach images.
- Images require a model with vision support. Still PNG, JPEG, WebP and GIF files are resized to fit 2048 × 2048 pixels.
- Attaching a folder keeps the workspace unchanged. The model initially receives only its name and a temporary identifier. The approval level governs each listing or individual document read. Agent never uploads an entire folder automatically. This tool is read-only. It skips hidden entries and symbolic links.
- Each message accepts any number of items, files of any size and as much extracted text as they hold. Providers may impose smaller limits; when one does, the provider's own error is reported. An image is encoded at 2,048 pixels on its longest side, which is the size providers accept: a larger image is downsampled by the provider anyway, so it would cost more tokens for the same detail.

## Tools and privacy

**Review changes** starts enabled for each chat. It asks before proposed changes regardless of language or wording. You can allow other eligible changes for the same request. You can turn it off for the current chat to allow the automatic changes covered by your selected level. Switching chats or workspaces resets conversation switches.

| Approval level | Automatic actions when available |
| --- | --- |
| Ask always | Review each tool request. Pressing Send shares selected attachments. |
| Balanced | Public research, ordinary workspace reads, system checks and confined read-only commands. With Review changes off, new files, folders and copies can also run automatically. |
| Autonomous | Balanced plus eligible edits, moves and confined write commands with Review changes off. |

External tools, unconfined commands, administrator requests, recycling, log reads and service changes require review. Mixing private results and web requests can require an additional review. Name and credential checks are imperfect. Choose a narrow workspace. A new profile starts at your home folder.

**Web access** controls search and page tools. **Quick web results** enables a search shortcut you define yourself without involving a model. The custom search address accepts a `{q}` placeholder. Click Apply to save it. Changing these settings does not disconnect the provider or control a separate external tool. **Allow terminal and service requests** controls the shell and both service operations.

Shortcuts are optional and initially empty. In Tools and approvals enter your own `alias=tool` mappings separated by commas. For example, `web=search, files=list` enables `/web terms` and `/files .`. Local shortcuts are active when no model is selected. **Other personal folders** allows direct listings of desktop-configured folders outside the workspace. A connected model receives ordinary requests in full. Direct results stay local unless you approve sharing them.

## External tools (MCP)

Agent can offer tools from [Model Context Protocol](https://modelcontextprotocol.io) servers without shipping their code. Create `~/.config/aliasaf-agent/mcp.json` (or point `AGENT_MCP_CONFIG` at a file):

```json
{"servers": {"files": {"command": ["npx", "-y", "@modelcontextprotocol/server-filesystem", "/home/you/Documents"]}}}
```

Each entry needs `command`, a list of arguments run without a shell. Add `"enabled": false` to keep a server configured but off; the default is on. Set `AGENT_MCP_CONFIG=/dev/null` to ignore the file for one session. Servers start on first use, are stopped when Agent exits, and a server that fails to start is skipped without breaking anything else.

Tools appear as `mcp__server__tool`. Discovery runs independently in the background. Each server becomes available for new turns after it connects. Agent validates the advertised schema locally and shows the complete arguments before execution. A server runs as your user. Only configure trusted programs. The model receives text and structured results. Unsupported media are labelled. Subsequent history stores operation summaries.

## Files and system actions

Copies are staged and compared before publication. The file tools reject destination conflicts and check the identity of previously reviewed items. Recycling uses the desktop wastebasket. Cross-device moves require copying first. The edit tool requires a previous read and checks the original again when applying the change.

System details come from this computer. The log tool can filter the accessible journal or a log you select via `AGENT_LOG_FILES`. The model can request an entry count or all accessible entries. Check the scope in the review dialog. Service dialogs name the action, backend and target. A successful manager command can leave the requested state unverified.

When available, Bubblewrap isolates the network and mounts the selected workspace and system paths. The workspace is read-only for inspection commands. A host or network operation needs explicit review. With confinement unavailable or `AGENT_SANDBOX=0`, every shell command requires approval. Administrator commands use the desktop prompt when available. Request separate calls for compound privileged operations. Stop prevents subsequent steps and waits for running privileged work to settle. It cannot undo effects or retract requests.

## Model context

Agent saves the conversation locally. By default it sends the model conversation with compact tool summaries. Switching providers can share this history after confirmation. Choose Start fresh to exclude it. A provider can impose its own context, attachment and response limits. When a provider flags a text reply as cut off by its output limit, Agent requests a continuation. This may incur additional provider charges. The Anthropic Messages API requires a per-call output token setting. Override the default chunk size with `AGENT_ANTHROPIC_MAX_TOKENS`.

## Diagnostics and local data

Run `aliasaf-agent --version` to check your version. Quit Agent and run `aliasaf-agent --verbose` to also print diagnostic events in the terminal. The local event log records timestamps, versions, operation types, decisions and outcomes. Its format excludes prompts, keys, commands, paths and file contents. Review any terminal output before sharing it. See [Security and privacy](SECURITY.md) for reporting guidance.

| Default location | What remains after `sudo apt remove aliasaf-agent` |
| --- | --- |
| `~/.config/aliasaf-agent/` | Settings, provider addresses, model lists and reply preferences |
| `~/.local/share/aliasaf-agent/` | Chats, image previews and any legacy profiles |
| `~/.local/state/aliasaf-agent/` | `events.log` and up to one rotated copy, about 256 KiB each |
| Desktop Secret Service | Saved API keys. Use **Forget saved key** before removing the app if you want to clear them. |

The corresponding XDG config, data and state variables override these defaults. Deleting local data cannot retract requests already shared with a provider. Files you created in your workspace remain there.

## Build and test from the repository

On Debian 13, run the following from the project root.

```sh
sudo apt install python3 python3-jsonschema python3-referencing python3-pil poppler-utils desktop-file-utils xvfb xauth dbus-x11
python3 -m unittest -v
desktop-file-validate agent.desktop
sh build.sh
sh check-package.sh
sudo apt install "./aliasaf-agent_$(cat VERSION)_all.deb"
GTK_A11Y=none GSK_RENDERER=cairo timeout 60s xvfb-run -a dbus-run-session -- python3 smoke.py
```

Run just one test with `python3 -m unittest -v test_attachments.AttachmentTests.test_pdf`. The GTK checks use the installed app with simulated model replies and a temporary chat directory. On public release branches, `python3 check_source.py` also reads the live project page and checks for its installation command and download link using a simulated model. `python3 check_sandbox.py` proves the reviewed shell is confined on a system that supports bubblewrap and reports when it cannot be. Pass `--require` to make an unsupported host an error. GitHub's Debian container installs bubblewrap but cannot create namespaces, so the workflow reports instead of failing. The package comparison checks the rebuilt payload and control files against the release in `packages/`. Run it on a release checkout or after staging an updated package.

### Contributing

- `app.py` coordinates requests, approvals and chat state. See `interface.py`, `attachment_ui.py`, `provider_ui.py` and `presentation.py` for the interface.
- `planning.py` tracks actions and their effects. `engine.py` runs each step. `research.py` selects links and checks results and citations. `toolkit.py` validates model calls, `providers.py` manages connections and keys, and `conversation.py` builds model context.
- `permissions.py` decides which actions need review. `actions.py`, `edits.py`, `attachments.py`, `webpage.py` and `files.py` implement local and network operations.
- `storage.py` manages chats and previews. `runtime.py` owns durable writes, release metadata and diagnostics.

Include a regression test with a fix. Keep sample data synthetic. For releases, update `VERSION`, the top entry in `CHANGELOG.md` and the download link. Rebuild the package, copy it into `packages/` and compare it with a fresh build before publishing.
