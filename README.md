# Agent

A general-purpose AI assistant for conversation, writing, research and tasks that use your computer. This GTK4 and Libadwaita build is packaged for Debian 13 and probes the machine it runs on rather than assuming a distribution. Choose a hosted provider or run a local model. No model or subscription is included.

## Install

Close Agent before upgrading. Download [aliasaf-agent_1.3.0_all.deb](https://github.com/aliasaf-web/agent/raw/refs/heads/main/packages/aliasaf-agent_1.3.0_all.deb) and run these commands from the download folder.

```sh
sudo apt install ./aliasaf-agent_1.3.2_all.deb
aliasaf-agent
```

You can also open **Agent** from the applications menu. See the [release notes](CHANGELOG.md) and [MIT licence](LICENSE).

## Working with Agent

Write naturally and ask follow-up questions in the same chat. With a model selected, Agent can combine research, writing and file operations in one request. For example, ask it to compare two public articles, cite its sources and save the comparison in your workspace. Agent checks supplied sources first for link-based questions. The model can request additional tools. Accuracy and tool use depend on the chosen model.

- **Research** lets the model search the web and request text from individual pages, including plain HTTP and addresses on your own network. Search asks as an ordinary browser would and tries several keyless routes in turn — DuckDuckGo's two no-JavaScript pages, Bing's feed, Mojeek and Marginalia — taking any outbound link or feed entry they return. The first route that answers with usable results is the one used. When all of them refuse, the message names each host and what it answered instead of asking you for a link, and **Tools and approvals → Your own search address** lets you supply a search page or feed that works on your network; it is tried first. The app supplies one search transport and nothing else: no newsfeed, no newspaper, no region. The model writes each query, picks the sources and reads them with `page`, so a request for news and a request for a named website are the same generic path. Name a source in the request and the model can read it. Expand the source rows for original links and available dates. A snippet alone cannot establish the full contents of an article.
- **File changes** follow your approval level. Agent verifies new files after creation. An edit requires a successful read first. When review is needed the dialog shows the proposed changes. Agent replaces one unique passage and checks the result. It rejects a changed preview, hard links and symbolic links. The edit uses a replacement file with the original permission bits. Other metadata may change.
- **Follow-ups** carry recent exchanges and the full record of sources and successful actions. When older turns genuinely cannot fit the provider's context window they are left out whole — a record is never cut in half — and the model is told that they were left out. Direct results stay private unless you approve a preview for a follow-up. You can expand the source rows to inspect the retrieved text.
- **Copy whole chat** is beside **New chat** in the top bar. Press **Ctrl+Shift+C** to copy messages, code and source URLs together. For model research, the copy includes the source URLs and skips the raw page and search snippets. Direct results stay in the copy. Review the text for private information before sharing.
- **Reply preferences** in **Tools and approvals** lets you save optional instructions. This text is included in model requests. Keep secrets out of it.

Agent offers native tools to the selected model. For servers that reject tool definitions, it can retry using text-based JSON requests. The same validation and approvals apply to both. If an operation needs approval, the next one waits. The offered set follows what this machine can do and the switches you set, not the wording of a request.

### Asking about a link

Paste a link with a question such as “How do I install this?” or “Compare these two articles.” Agent checks the linked pages under your approval settings and passes readable text and links to your model. It treats requests for instructions as advice.

For questions focused on the supplied pages, Agent skips general searches. Ask to check other sources as well if you want a wider search. Agent reports failed reads directly. A page that requires a login, a redirect or JavaScript may need to be opened in a browser. You can paste the relevant text instead.

For general research, Agent checks search results for shared terms, tries another search service when needed and lets the model refine its query. This filter can miss synonyms or keep a misleading result. Use the clickable sources to check important details.

### Continuing a task

**There is no limit on how many actions one request may take.** Agent works until the request is complete; you press Stop to end it. The one thing that still pauses a run is exact repetition: if the same step comes back twice, Agent stops and says so rather than looping, because repeating a change it already made cannot help. More steps can use more model credits — a long request is your provider's cost to watch.

When Agent pauses, send **continue** in the same chat. After a provider failure, fix the connection or quota issue and send **try again**. Agent saves the original message and compact records of verified actions as it works. The model can use that context even after reopening the chat. Check unfinished changes before continuing, especially after using Stop. Attach any files or images the model needs again.

## Installing software

Agent does not ship a package-manager table, and it does not refuse because of your distribution. It gives the model the machine: the detected facts, one general command tool, and your approval.

Ask for something that needs software — “install a lightweight video player”, “I need a PDF tool”, “get ripgrep and search this folder” — and the model reads what this system is, finds the tool it needs, installs it with whatever this system actually uses, then uses it. The same request works on Debian, Fedora, Arch, openSUSE or Alpine because nothing in the code names a distribution.

**What you see before anything changes:** the exact command, with the working folder. If the command starts with `sudo`, the dialog says it will run as administrator and your desktop asks for the password — Agent never asks for it in chat.

**Why `sudo` and not a hidden installer:** a windowed app cannot answer sudo's password prompt. Agent hands `sudo` commands to the desktop's own authentication dialog (polkit), which needs no extra privilege from the model. Everything else runs confined when bubblewrap is available.

**The honest limit:** Agent cannot guarantee "this exact version was installed" from an arbitrary command the way it could from a table of parsed output. It reports what the command actually printed and, when a check is cheap, what is now on the machine. Nothing claims success that did not happen. A command that changes the machine is never considered done because the model said so: a recognised action with no successful tool behind it is sent back to the model.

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

Choose **Tools and approvals → Approval level**. This setting applies across conversations and survives restarts. The same dialog shows the system Agent detected for this computer.

| Level | What Agent can do automatically |
| --- | --- |
| Ask always | Send files and images you explicitly attach. Each tool request needs approval. |
| Balanced (default) | Also search the web, read public pages, inspect ordinary workspace and attached files, check system details, create new workspace files and folders, and copy a file to a new name. |
| Autonomous | Also edit ordinary workspace files, move files, and run commands that change files. |

A terminal command is judged by what it can change, not by its name. When the model marks a command as reading only, and this computer can prove a read-only run cannot write (see below), the command runs without a dialog — `ls`, `pacman -Q`, `journalctl`, a tool this build has never heard of, all the same. A command that changes files is reviewed in Balanced and runs directly in Autonomous. A command that asks for administrator rights, or one this computer cannot confine, is always reviewed.

Moving, copying and recycling are reviewed before they touch anything, and the dialog shows the same paths that will be used. Recycling always needs approval, because it removes an item from where it was.

Approval dialogs explain why Agent is asking. Automatic model listings omit hidden and potentially sensitive names. Shell directory listings require review. Every command, every administrator command, every script and sharing a previous private result require review in every mode. Mixing local files and public web requests in a single task can also require review. Agent checks for sensitive names and common credential patterns. These checks can miss private information, especially in images. Check the selected workspace and attachments before sending.

**Quick web results** lets an explicit `/web` shortcut search without a model. **Other personal folders** allows direct local listings outside the workspace in Balanced and Autonomous. Turning off **Allow terminal and service requests** blocks commands and service changes. These switches reset when opening a chat or changing workspace.

For use without a model, the optional shortcuts remain available. Use `/list`, `/find`, `/info`, `/read` and `/mkdir` with a workspace path or filename pattern, `/web` with search terms. Folder names in direct listings can refer to personal folders configured by your desktop. Use a leading `./` to insist on a workspace subfolder.

Chats save automatically as plain text JSON with user-only permissions in `~/.local/share/aliasaf-agent/chats/` by default. They include the workspace path, messages and displayed tool output, which can contain private information. Empty chats and unsent drafts are excluded. If saving fails, Agent keeps the changes in memory and offers a retry. Reopening a chat restores its saved workspace and keeps your approval level. If the folder is unavailable, choose another beside the model before sending.

## External tools (MCP)

Agent can offer tools from [Model Context Protocol](https://modelcontextprotocol.io) servers without shipping their code. Create `~/.config/aliasaf-agent/mcp.json` (or point `AGENT_MCP_CONFIG` at a file):

```json
{"servers": {"files": {"command": ["npx", "-y", "@modelcontextprotocol/server-filesystem", "/home/you/Documents"]}}}
```

Each entry needs `command`, a list of arguments run without a shell. Add `"enabled": false` to keep a server configured but off; the default is on. Set `AGENT_MCP_CONFIG=/dev/null` to ignore the file for one session. Servers start on first use, are stopped when Agent exits, and a server that fails to start is skipped without breaking anything else.

Their tools appear to the model as `mcp__server__tool` with the server's own input schema. Arguments are checked against that schema before anything runs. **Every external tool needs your approval in every mode**, because Agent cannot know what the server does: the dialog names the server, the tool and its arguments, and warns that the code is not part of Agent. Output arrives whole and a call has no time limit: a server that keeps working is allowed to finish, and Stop ends the wait. A server runs as you; treat it like any other program you install.

## Files, logs and services

Three families of tools let Agent work on the machine itself. None of them assumes a distribution: each checks what exists first and says so when something is missing.

**Files.** `move` renames or moves one item, `copy` duplicates it, and `trash` sends it to the desktop wastebasket. All three are relative to the workspace, and the review dialog shows the exact source and destination with size and date, so the paths in the dialog are the paths used. Nothing is ever overwritten: a move onto an existing name is refused, and a second recycle of the same name gets `Report.pdf.2`. Hidden and potentially sensitive names are refused outright, as are links, special files and anything outside the workspace. Copies stop at 2,000 items or 512 MiB and tell you to use the terminal instead. A move or recycle that would cross to another drive is refused rather than half-done.

**Recycling is reversible.** Agent follows the freedesktop trash specification: the item goes to `$XDG_DATA_HOME/Trash` (normally `~/.local/share/Trash`) and a `.trashinfo` record keeps its original path and the date, so your file manager can restore it. It is not shredded, and it does not silently disappear.

**Logs.** `logs` reads the system journal when this computer has one, otherwise the first readable log under `/var/log`, and on a machine with no log file at all the kernel ring buffer through `dmesg`. It returns every entry, filtered by plain words you or the model supply — never a pattern. Reading the log always needs approval, because logs can contain device names, addresses and user names.

**Services.** Only where the probed init really is systemd. `service_status` runs `systemctl status` without elevation and reports what it says. `service_action` offers `start`, `stop` and `restart`, runs through the desktop authentication dialog, and then checks the state again before claiming success. A cancelled or refused authorisation is reported as cancelled, never as a change. Turning off **Allow terminal and service requests** removes the service change tool as well.

## System facts and capabilities

Agent reads the running machine when a request needs it and never from a stored assumption. `system_info` returns the distribution name and family, the package managers actually present, the processor architecture, the session and desktop, the elevation tool and whether the app runs in a container. Anything it cannot read is reported as unknown instead of being guessed.

`system_info` also reports which shell confinement applies, which system log can be read and whether services can be controlled, so the model knows what this machine offers without guessing. Capabilities follow those facts, and nothing else does: there is no per-distribution code path and no allowlist of supported systems. What the machine can do is what the model may use. Every tool this machine can support is offered to the model, minus the switches you turned off and minus package operations when no supported package manager is present. The model chooses a tool; approvals and limits decide whether it runs. A question about this computer is answered by looking at it — a command that only reads needs no approval — and a request for advice or instructions no longer hides tools, though it raises the review bar, so a change proposed during one needs your approval even in Autonomous. **Tools and approvals** shows the detected system at the top. A named service is checked and changed through `systemctl`, `rc-service`, `service` or `sv`, whichever this machine actually answers with.

## Permissions and limits

Read the destination and preview before approving. Model-backed requests share prompts, recent model conversation and approved tool results with the selected provider. Tool outputs are capped at about 16,000 characters each. Workspace listings include up to 300 entries. File searches stop after 100 matches or 20,000 entries. Public page reading accepts text and HTML up to 1.5 MB over HTTPS on port 443. It does not run JavaScript, use logged-in sessions or follow redirects. Some pages require a browser.

**Shell commands run with your user permissions and can reach the network.** When bubblewrap is available, Agent confines each command: the whole system is visible read-only, including your home folder and every folder on your `PATH` (so a distribution that keeps its programs in `/nix` or `/opt` still works), only the workspace is writable, `/tmp` is private and new privileges are dropped. For a command the model says only reads, the workspace is mounted read-only too: the kernel then rules out any change, which is what lets the command skip review. Agent proves that with a test write before trusting it; where the write succeeds, or bubblewrap is missing, read-only commands are reviewed like any other. The dialog states which case applies. Otherwise the command runs directly. `system_info` and the dialog in **Tools and approvals** report which applies, so the model is told the truth either way. Set `AGENT_SANDBOX=0` to run one session unconfined, for example a command that needs a device or a system daemon. The folder sets the working directory. Review the entire command before approving. Avoid running this app as root. Commands have no time limit and no output limit: one runs until it finishes or you press Stop, and everything it prints is passed on whole. Stop prevents further steps but cannot undo changes or retract network requests. Already running requests may finish in the background.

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

Run just one test with `python3 -m unittest -v test_attachments.AttachmentTests.test_pdf`. The GTK checks use the installed app with simulated model replies and a temporary chat directory. On public release branches, `python3 check_source.py` also reads the live project page and checks for its installation command and download link using a simulated model. `python3 check_sandbox.py` proves the reviewed shell is confined on a system that supports bubblewrap and reports when it cannot be. Pass `--require` to make an unsupported host an error. GitHub's Debian container installs bubblewrap but cannot create namespaces, so the workflow reports instead of failing. The package comparison checks the rebuilt payload and control files against the release in `packages/`. Run it on a release checkout or after staging an updated package.

### Contributing

- `app.py` coordinates requests, approvals and chat state. See `interface.py`, `attachment_ui.py`, `provider_ui.py` and `presentation.py` for the interface.
- `planning.py` selects tools and context for the current request. `engine.py` runs each step. `research.py` selects links and checks results and citations. `toolkit.py` validates model calls, `providers.py` manages connections and keys, and `conversation.py` builds the bounded model context.
- `permissions.py` decides which actions need review. `actions.py`, `edits.py`, `attachments.py`, `webpage.py` and `packages.py` implement local and network operations.
- `storage.py` manages chats and previews. `runtime.py` owns durable writes, release metadata and diagnostics.

Include a regression test with a fix. Keep sample data synthetic. For releases, update `VERSION`, the top entry in `CHANGELOG.md` and the download link. Rebuild the package, copy it into `packages/` and compare it with a fresh build before publishing.
