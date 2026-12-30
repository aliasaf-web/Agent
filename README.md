# Agent for Debian 13

A GTK4 and Libadwaita desktop assistant. Choose a hosted provider or run a local model. No model or subscription is included.

## Install

Download [aliasaf-agent_0.5.1_all.deb](https://github.com/aliasaf-web/agent/raw/refs/heads/main/packages/aliasaf-agent_0.5.1_all.deb) and run these commands from the download folder.

```sh
sudo apt install ./aliasaf-agent_0.5.1_all.deb
aliasaf-agent
```

You can also open **Agent** from the applications menu.

## Changes in 0.5.1

- Use **Copy whole chat** beside **New chat** in the top bar, or press **Ctrl+Shift+C**. This copies all messages, including tool results, code and source URLs. Review the text for private information before sharing. The individual copy buttons still work.
- Ask **Install Chromium**, then **What version?** and **Is it the latest?** Agent keeps the package name locally, including when you reopen a saved chat. Other packages work too. Changing the subject or starting a new chat clears the package name.
- Version checks use Debian’s installed package database. Update checks compare with the candidate in your local APT lists. These lists can be stale. Agent does not refresh them, check the upstream release or install updates during this check.
- When a model proposes a vague follow-up search such as “current” or “latest”, Agent asks it for a specific subject before searching. Explicit searches and news requests still show linked results.

## Package installation and replies

The chat shows plain text and the words after bold text, links and inline code. Replies default to a short answer. In **Tools and approvals**, use **Reply preferences** and the apply button to save optional instructions such as a preferred language. The text is stored locally and included in model requests. Keep secrets out of it.

- **Tell me how to install Chromium** displays instructions only.
- **Install Chromium browser in my PC** checks Debian's package database and previews the proposed APT changes. You can also use **Install it** immediately after asking for instructions.
- **Is Chromium installed?** checks the locally installed package version.

Installation works with one exact Debian repository package name at a time. The app uses your configured APT sources and current package lists. It requests approval in Agent, then invokes the system authentication service for that specific package and version. Use only the desktop authentication dialog for an administrator password. The app does not ask for it in chat. A desktop polkit agent is required when authentication is needed. If the package cannot be found, check its name and refresh stale package lists in your package manager.

The installer rejects removal plans and checks the installed version after APT completes. Dependency changes are estimates from an APT simulation. After clicking **Install**, cancel at the system prompt or let Debian finish. Agent disables Stop and window closing during the transaction to avoid interrupting package configuration. This installation path is local and unavailable to model-generated tool calls. It does not install downloaded files.

For multi-step requests the model can use up to eight approved operations. The app checks file and folder creation, reports non-zero command exits and gives the model a limited opportunity to correct missing or invalid actions. A successful command exit alone cannot establish every effect of a command. Reliability depends on the model and the task.

## Provider Settings

1. Open **Provider Settings** from the sidebar or the gear. Expand a provider and enable it. Enter your API key once. Keep the key field blank to retain a previously saved key.
2. **Test connection** checks access to the model list. **Save** stores the settings and refreshes the list for an enabled provider. Confirm that the provider shows **Key saved**.
3. Click the model name in the writing box. Search across enabled providers, star favourites or pick a recent model. The refresh button reloads lists without sending chat messages. The selected model and cached lists survive restarts.
4. To switch providers mid-chat, choose a model and send your next request. You can share recent model messages, start fresh or cancel. Direct tool results are excluded from model history.

| Provider | Setup |
| --- | --- |
| Gemini | Google Gemini API key |
| ChatGPT (OpenAI) | OpenAI API key. ChatGPT subscription billing is separate. |
| Claude | Anthropic API key |
| OpenAI Compatible | Versioned base URL such as `https://openrouter.ai/api/v1` and any required key |
| Anthropic Compatible | Versioned base URL for the Messages API and any required key |
| Local LLM (Ollama) | Start Ollama with a model installed. Default base URL is `http://localhost:11434/v1`. Other local OpenAI-compatible servers can use a different URL. |

The app appends the API paths. Keep credentials out of URLs. If discovery is unavailable, enter exact model IDs separated by commas under **Manual model IDs**. These stay alongside discovered models. Some providers include models that do not support chat or are unavailable to your account. The connection test does not run a paid generation.

Agent uses Debian's libsecret-tools and a desktop Secret Service such as GNOME Keyring. If the keyring is missing or locked, the app warns you and uses the entered key for the current session only. Unlock the keyring and save the key again. The app never writes the API key field to the settings or chat files. Use **Forget saved key** to remove a key before changing a custom server address.

On upgrade from 0.3.0, the previous URL, model and saved profiles are imported. Enter keys once because the older version kept them in memory. The original profile files remain on disk. Chat history, the working folder and direct tools are preserved.

* Choose a local folder, preferably an empty test folder. Try **Create a file called hello.txt containing Hello Debian, then read it back**. Review each proposed action. Cancel ends the task.
* A new conversation or a folder change clears chat history. Each request permits up to eight actions. Models must follow the JSON instructions to take actions. Some models may just reply with text.

## Chat interface in 0.5.1

- The rectangular writing box expands as you type. Press **Enter** to send and **Shift+Enter** to insert a line break. Long drafts scroll inside the box. The send button becomes Stop during a request.
- Choose a model inside the writing box or open Provider Settings from there.
- Toggle the sidebar with the top left button. Search checks the full text of saved chats. Use **Chat history** to save or manage them. Saving stays optional.
- Select the folder name in the header to change workspace. Hover for its full path.
- Your messages appear on the right. Agent replies support basic Markdown headings, bold, lists, web links, inline code and fenced code with a separate copy button. News cards keep the source link and show timestamps and descriptions when supplied.

## Tools

Use the same input for everything. Try **Tell me what is in my Downloads folder**, **Find my PDF files**, **Search the web for Debian**, or **Tell me the latest news**. Agent recognises common requests and selects the tool automatically. These direct actions work without a model. They stay local to the chat by default. For a follow-up such as **Summarise these headlines**, Agent may offer to include the previous result. Review the preview before sharing. The model’s reply may quote this data and becomes part of the conversation.

| Input | What happens |
| --- | --- |
| `/list Downloads` | Show your desktop's configured Downloads location, even from another workspace |
| `/list .` | Show names, sizes and folder labels in the workspace |
| `/find invoice` | Find matching names recursively in the workspace, up to 100 matches or 20,000 entries |
| `/info notes.txt` | Show size and modification date |
| `/read notes.txt` | Preview text locally |
| `/mkdir Reports` | Create a new folder after confirmation |
| `/install chromium` | Preview a package installation for approval |
| `/news` | Fetch BBC News headlines with Google News as fallback |
| `/news space exploration` | Get Google News links for a topic using the UK edition |
| `/web Debian documentation` | Search DuckDuckGo with Bing as fallback |

For direct listing and info, the names Downloads, Documents, Desktop, Pictures, Music and Videos refer to your desktop folders. Use `./Downloads` for a subfolder of the workspace. Other direct file commands stay in the selected workspace. Other requests go to your model, which can also request tools. The shortcuts above still work if your phrasing is missed. News includes source links and publication times when available. Feeds can be delayed or unavailable.

Use **Chat history** in the sidebar to save, reopen or delete chat snapshots. **Save chats only when you want to keep the visible results.** Snapshots are plain text JSON stored with user-only permissions in `~/.local/share/aliasaf-agent` by default. Loading an item replaces the current conversation. Reopening a chat keeps the current workspace.

Open the top right **Tools and approvals** menu to allow repeated direct listings or direct searches for this chat. Both start off. You can disable terminal requests there too. A new chat or workspace resets these options. Model-requested actions still require individual review. Provider errors 502, 503 and 504 trigger at most two retries of the model call. Completed actions are not replayed by the retry.

## Permissions and limits

For model-backed tasks, prompts, recent model conversation and approved action results go to the configured model. File reads send up to 16,000 characters. Directory listings include up to 300 entries. The create tool never overwrites a file. Search queries go to the external services shown in the permission dialog.

**Shell commands have your full user permissions and can affect files outside the chosen folder or access the network.** The folder is a working directory, not a sandbox. Review the entire command before approving. Avoid running this app as root. Shell commands have a 30 second timeout and limited output. Stop prevents further steps but cannot undo changes or retract network requests. Already running requests may finish in the background.

## Build and test from the repository

```sh
python3 -m unittest -v
sh build.sh
sudo apt install ./aliasaf-agent_0.5.1_all.deb
```

To smoke test the installed app with a simulated provider, install xvfb, xauth and dbus-x11 and run `GTK_A11Y=none timeout 30s xvfb-run -a dbus-run-session -- python3 smoke.py`. Remove the app with `sudo apt remove aliasaf-agent`. Settings remain in `~/.config/aliasaf-agent/` by default.
