# Agent

A general-purpose AI assistant for conversation, writing, research and tasks that use your computer. This GTK4 and Libadwaita build is packaged for Debian 13 and probes the machine it runs on rather than assuming a distribution. Choose a hosted provider or run a local model. No model or subscription is included.

## Install

Close Agent before upgrading. Download [aliasaf-agent_1.3.0_all.deb](https://github.com/aliasaf-web/agent/raw/refs/heads/main/packages/aliasaf-agent_1.3.0_all.deb) and run these commands from the download folder.

```sh
sudo apt install ./aliasaf-agent_1.3.0_all.deb
aliasaf-agent
```

You can also open **Agent** from the applications menu. See the [release notes](CHANGELOG.md) and [MIT licence](LICENSE).

## Working with Agent

Write naturally and ask follow-up questions in the same chat. With a model selected, Agent can combine research, writing and file operations in one request. For example, ask it to compare two public articles, cite its sources and save the comparison in your workspace. Agent checks supplied sources first for link-based questions. The model can request additional tools. Accuracy and tool use depend on the chosen model.

- **Research** lets the model search, check headlines and request text from individual public HTTPS pages. Expand the source rows for original links and available dates. A snippet alone cannot establish the full contents of an article.
- **File changes** follow your approval level. Agent verifies new files after creation. An edit requires a successful read first. When review is needed the dialog shows the proposed changes. Agent replaces one unique passage and checks the result. It rejects a changed preview, hard links, symbolic links and files over 1 MB. The edit uses a replacement file with the original permission bits. Other metadata may change.
- **Follow-ups** can use up to 16 recent model exchanges subject to a character budget. Agent retains compact records of sources and successful actions. Direct results stay private unless you approve a preview for a follow-up. You can expand the source rows to inspect the retrieved text.
- **Copy whole chat** is beside **New chat** in the top bar. Press **Ctrl+Shift+C** to copy messages, code and source URLs together. For model research, the copy includes the source URLs and skips the raw page and search snippets. Direct results stay in the copy. Review the text for private information before sharing.
- **Reply preferences** in **Tools and approvals** lets you save optional instructions. This text is included in model requests. Keep secrets out of it.

Agent offers native tools to the selected model. For servers that reject tool definitions, it can retry using text-based JSON requests. The same validation and approvals apply to both. If an operation needs approval, the next one waits. The offered set follows what this machine can do and the switches you set, not the wording of a request.

### Asking about a link

Paste a public HTTPS link with a question such as “How do I install this?” or “Compare these two articles.” Agent checks the linked pages under your approval settings and passes readable text and links to your model. It treats requests for instructions as advice. The pages count towards the action limit.

For questions focused on the supplied pages, Agent skips general searches. Ask to check other sources as well if you want a wider search. Agent reports failed reads directly. A page that requires a login, a redirect or JavaScript may need to be opened in a browser. You can paste the relevant text instead.

For general research, Agent checks search results for shared terms, tries another search service when needed and lets the model refine its query. This filter can miss synonyms or keep a misleading result. Use the clickable sources to check important details.

### Continuing a task

Choose **Tools and approvals → Actions per request** to set a limit of 8, 24 (default) or 48 actions. More steps can use more model credits. A batch that would exceed the remaining limit pauses before any of its actions run. Agent also pauses if a step keeps repeating.

When Agent pauses, send **continue** in the same chat. After a provider failure, fix the connection or quota issue and send **try again**. Agent saves the original message and compact records of verified actions as it works. The model can use that context even after reopening the chat. A new turn gives it a fresh action limit. Check unfinished changes before continuing, especially after using Stop. Attach any files or images the model needs again.

## Local package management

You can name a package or describe the job you need an app to do. For example, try “find and install a lightweight text editor”. With a model selected, Agent checks the system it detected, compares matching descriptions from your local package lists and lets the model propose one package. The review shows the model’s reason, the package version and planned dependency changes. Choose **Install** or **Cancel**. If the package is already installed, Agent reports its version.

An exact request such as `install chromium` still works locally without a model. Requests for recommendations or instructions do not enable installation. After a recommendation, “install it” starts a separate request for review. If the choice is unclear, name the package.

A follow-up about the version or updates stays local, including after reopening a saved conversation. Agent checks the installed version and compares it with the candidate in your local package lists. The lists may be stale. This check does not update them or determine the latest upstream release.

Installation works with one exact repository package name at a time. Agent supports APT today: on a system without it, installation and package lookup are unavailable and Agent says so instead of guessing. The app uses your configured APT sources and current package lists. It requests approval in Agent, then invokes the system authentication service for that specific package and version. Use only the desktop authentication dialog for an administrator password. The app does not ask for it in chat. A desktop polkit agent is required when authentication is needed. If the package cannot be found, check its name and refresh stale package lists in your package manager.

The installer rejects removal plans and checks the installed version after APT completes. Dependency changes are estimates from an APT simulation. After clicking **Install**, cancel at the system prompt or let Debian finish. Agent disables Stop and window closing during the transaction to avoid interrupting package configuration. The model can only propose a package. The local installer checks its name, simulates the changes, and requires your explicit approval in every mode. It accepts no downloaded files or model-supplied command arguments. Verification checks the installed package version. Agent does not launch the application to test it.

When relevant, your model receives the detected distribution, version, processor architecture, package manager, session type and matching package names and descriptions. Agent reads these facts from the running machine when the request needs them and never stores a distribution name in its own instructions. **Ask always** lets you review these checks first. Package transaction output stays local. **Allow terminal and install requests** controls whether Agent can propose or perform an installation.

## Provider Settings

1. Open **Provider Settings** at the bottom of the sidebar. Expand a provider and enable it. Enter your API key once. Keep the key field blank to retain a previously saved key.
2. **Test connection** checks access to the model list. **Save** stores the settings and refreshes the list for an enabled provider. Confirm that the provider shows **Key saved**.
3. Click the model name in the writing box. Search across enabled providers, star favourites or pick a recent model. The refresh button reloads lists without sending chat messages. The selected model and cached lists survive restarts.
4. To switch providers mid-chat, choose a model and send your next request. You can share recent model messages and approved action summaries, start fresh or cancel. Direct tool results are excluded from model history.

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
- Your messages appear on the right. Agent replies support basic Markdown headings, bold, lists, web links, inline code and fenced code with a separate copy button. News cards keep the source link and show timestamps and descriptions when supplied.

## Attachments

Use **+** in the writing box to attach files, folders or images. You can also drop items on the box or paste a screenshot with **Ctrl+V**. Remove an item with **×**. Enter a question and press **Send**, or send the items alone for a description.

Check the provider shown in the composer. Pressing **Send** shares the selected document text, processed images and item names for this request. Ordinary attachments need just one click in every mode. Agent may ask about suspected credentials or sharing history with a different provider. Cancelling keeps the draft.

Sent photos stay visible in the chat. Click a photo to enlarge it and toggle actual size. Documents and folders appear as cards. Image-only messages show the image without an automatic caption. Older chats saved only the filenames, so they show cards.

Agent stores a thumbnail and a larger processed image locally under `~/.local/share/aliasaf-agent/previews/` by default. Deleting the chat also attempts to remove those copies. At startup, Agent checks for orphaned previews. It only removes generated previews older than seven days in old preview folders whose matching chat file is missing. The chat history sent to the model contains names and messages, including anything the model quotes. Agent excludes preview data and the original file contents from subsequent turns. Attach an item again if you need the model to inspect it again.

- Text and source files support UTF-8 and UTF-16 with a byte order mark. Agent extracts text from PDFs, DOCX and ODT on your computer. For scanned pages or graphics, attach images.
- Images require a model with vision support. Still PNG, JPEG, WebP and GIF files are resized to fit 2048 × 2048 pixels.
- Attaching a folder keeps the workspace unchanged. The model initially receives only its name and a temporary identifier. The approval level governs each listing or individual document read. Agent never uploads an entire folder automatically. This tool is read-only. It skips hidden entries and symbolic links, and lists up to 200 entries at a time.
- Each message accepts up to 12 items, 16 MB per file, 64,000 extracted characters in total and 12 MB of processed images. Providers may impose smaller limits.

## Tools and privacy

Choose **Tools and approvals → Approval level**. This setting applies across conversations and survives restarts. The same dialog shows the system Agent detected and warns when local installation is unavailable.

| Level | What Agent can do automatically |
| --- | --- |
| Ask always | Send files and images you explicitly attach. Each tool request needs approval. |
| Balanced (default) | Also search the web, check news, read public pages, inspect ordinary workspace and attached files, check system and package details, create new workspace files and folders, and copy a file to a new name. |
| Autonomous | Also edit ordinary workspace files, move files, and run a limited set of routine commands such as `pwd`, `uname -m`, `nproc` and `free -h`. |

Moving, copying and recycling are reviewed before they touch anything, and the dialog shows the same paths that will be used. Recycling always needs approval, because it removes an item from where it was.

Approval dialogs explain why Agent is asking. Automatic model listings omit hidden and potentially sensitive names. Shell directory listings require review. Installations, destructive commands, scripts, other unrestricted commands and sharing a previous private result still require review. Mixing local files and public web requests in a single task can also require review. Agent checks for sensitive names and common credential patterns. These checks can miss private information, especially in images. Check the selected workspace and attachments before sending.

**Quick web results** shows direct results for explicit web requests. **Other personal folders** allows direct local listings outside the workspace in Balanced and Autonomous. Turning off **Allow terminal and install requests** blocks both. These switches reset when opening a chat or changing workspace.

For use without a model, the optional shortcuts remain available. Use `/list`, `/find`, `/info`, `/read` and `/mkdir` with a workspace path or filename pattern, `/install` with a package, `/web` with search terms, or `/news` with an optional topic. Folder names in direct listings can refer to personal folders configured by your desktop. Use a leading `./` to insist on a workspace subfolder.

Chats save automatically as plain text JSON with user-only permissions in `~/.local/share/aliasaf-agent/chats/` by default. They include the workspace path, messages and displayed tool output, which can contain private information. Empty chats and unsent drafts are excluded. If saving fails, Agent keeps the changes in memory and offers a retry. Reopening a chat restores its saved workspace and keeps your approval level. If the folder is unavailable, choose another beside the model before sending.

## External tools (MCP)

Agent can offer tools from [Model Context Protocol](https://modelcontextprotocol.io) servers without shipping their code. Create `~/.config/aliasaf-agent/mcp.json` (or point `AGENT_MCP_CONFIG` at a file):

```json
{"servers": {"files": {"command": ["npx", "-y", "@modelcontextprotocol/server-filesystem", "/home/you/Documents"]}}}
```

Each entry needs `command`, a list of arguments run without a shell. Add `"enabled": false` to keep a server configured but off; the default is on. Set `AGENT_MCP_CONFIG=/dev/null` to ignore the file for one session. Servers start on first use, are stopped when Agent exits, and a server that fails to start is skipped without breaking anything else.

Their tools appear to the model as `mcp__server__tool` with the server's own input schema. Arguments are checked against that schema before anything runs. **Every external tool needs your approval in every mode**, because Agent cannot know what the server does: the dialog names the server, the tool and its arguments, and warns that the code is not part of Agent. Output is capped at 100,000 characters and each call has a 20 second limit. A server runs as you; treat it like any other program you install.

## Files, logs and services

Three families of tools let Agent work on the machine itself. None of them assumes a distribution: each checks what exists first and says so when something is missing.

**Files.** `move` renames or moves one item, `copy` duplicates it, and `trash` sends it to the desktop wastebasket. All three are relative to the workspace, and the review dialog shows the exact source and destination with size and date, so the paths in the dialog are the paths used. Nothing is ever overwritten: a move onto an existing name is refused, and a second recycle of the same name gets `Report.pdf.2`. Hidden and potentially sensitive names are refused outright, as are links, special files and anything outside the workspace. Copies stop at 2,000 items or 512 MiB and tell you to use the terminal instead. A move or recycle that would cross to another drive is refused rather than half-done.

**Recycling is reversible.** Agent follows the freedesktop trash specification: the item goes to `$XDG_DATA_HOME/Trash` (normally `~/.local/share/Trash`) and a `.trashinfo` record keeps its original path and the date, so your file manager can restore it. It is not shredded, and it does not silently disappear.

**Logs.** `logs` reads the system journal when this computer has one, otherwise `/var/log/syslog`, `/var/log/messages`, `/var/log/daemon.log` or `/var/log/kern.log`, whichever is readable. It returns the last 200 entries, filtered by plain words you or the model supply — never a pattern. Reading the log always needs approval, because logs can contain device names, addresses and user names.

**Services.** Only where the probed init really is systemd. `service_status` runs `systemctl status` without elevation and reports what it says. `service_action` offers `start`, `stop` and `restart`, runs through the desktop authentication dialog, and then checks the state again before claiming success. A cancelled or refused authorisation is reported as cancelled, never as a change. Turning off **Allow terminal, install and service requests** removes the service change tool as well.

## System facts and capabilities

Agent reads the running machine when a request needs it and never from a stored assumption. `system_info` returns the distribution name and family, the package managers actually present, the processor architecture, the session and desktop, the elevation tool and whether the app runs in a container. Anything it cannot read is reported as unknown instead of being guessed.

`system_info` also reports which shell confinement applies, which system log can be read and whether services can be controlled, so the model knows what this machine offers without guessing. Capabilities follow those facts. Every tool this machine can support is offered to the model, minus the switches you turned off and minus package operations when no supported package manager is present. The model chooses a tool; approvals and limits decide whether it runs. A request for advice or instructions no longer hides tools, but it raises the review bar, so a change needs your approval even in Autonomous. **Tools and approvals** shows the detected system at the top.

## Permissions and limits

Read the destination and preview before approving. Model-backed requests share prompts, recent model conversation and approved tool results with the selected provider. Tool outputs are capped at about 16,000 characters each. Workspace listings include up to 300 entries. File searches stop after 100 matches or 20,000 entries. Public page reading accepts text and HTML up to 1.5 MB over HTTPS on port 443. It does not run JavaScript, use logged-in sessions or follow redirects. Some pages require a browser.

**Shell commands run with your user permissions and can reach the network.** When bubblewrap is available, Agent confines each command: the system is mounted read-only, only the workspace is writable, `/tmp` is private and new privileges are dropped. Otherwise the command runs directly. `system_info` and the dialog in **Tools and approvals** report which applies, so the model is told the truth either way. Set `AGENT_SANDBOX=0` to run one session unconfined, for example a command that needs a device or a system daemon. The folder sets the working directory. Review the entire command before approving. Avoid running this app as root. Shell commands have a 30 second timeout and limited output. Stop prevents further steps but cannot undo changes or retract network requests. Already running requests may finish in the background.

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
sudo apt install python3 python3-pil poppler-utils desktop-file-utils xvfb xauth dbus-x11
python3 -m unittest -v
desktop-file-validate agent.desktop
sh build.sh
sh check-package.sh
sudo apt install "./aliasaf-agent_$(cat VERSION)_all.deb"
GTK_A11Y=none GSK_RENDERER=cairo timeout 60s xvfb-run -a dbus-run-session -- python3 smoke.py
```

Run just one test with `python3 -m unittest -v test_attachments.AttachmentTests.test_pdf`. The GTK checks use the installed app with simulated model replies and a temporary chat directory. On public release branches, `python3 check_source.py` also reads the live project page and checks for its installation command and download link using a simulated model. `python3 check_sandbox.py` proves the reviewed shell is confined on a system that supports bubblewrap and reports when it cannot be. Pass `--require` to make an unsupported host an error. GitHub's Debian container installs bubblewrap but cannot create namespaces, so the workflow reports instead of failing. `python3 check_plans.py` exercises local package discovery and simulation on a fresh Debian 13 test system. It declines the example installations. The package comparison checks the rebuilt payload and control files against the release in `packages/`. Run it on a release checkout or after staging an updated package.

### Contributing

- `app.py` coordinates requests, approvals and chat state. See `interface.py`, `attachment_ui.py`, `provider_ui.py` and `presentation.py` for the interface.
- `planning.py` selects tools and context for the current request. `engine.py` runs each step. `research.py` selects links and checks results and citations. `toolkit.py` validates model calls, `providers.py` manages connections and keys, and `conversation.py` builds the bounded model context.
- `permissions.py` decides which actions need review. `actions.py`, `edits.py`, `attachments.py`, `webpage.py` and `packages.py` implement local and network operations.
- `storage.py` manages chats and previews. `runtime.py` owns durable writes, release metadata and diagnostics.

Include a regression test with a fix. Keep sample data synthetic. For releases, update `VERSION`, the top entry in `CHANGELOG.md` and the download link. Rebuild the package, copy it into `packages/` and compare it with a fresh build before publishing.
