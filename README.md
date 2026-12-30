# Agent for Debian 13

A GTK4 and Libadwaita desktop assistant. Choose a hosted provider or run a local model. No model or subscription is included.

## Install

Download [aliasaf-agent_0.4.0_all.deb](https://github.com/aliasaf-web/agent/raw/refs/heads/main/packages/aliasaf-agent_0.4.0_all.deb) and run these commands from the download folder.

```sh
sudo apt install ./aliasaf-agent_0.4.0_all.deb
aliasaf-agent
```

You can also open **Agent** from the applications menu.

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

## Chat interface in 0.4.0

- The rectangular writing box expands as you type. Press **Enter** to send and **Shift+Enter** to insert a line break. Long drafts scroll inside the box. The send button becomes Stop during a request.
- Choose a model inside the writing box or open Provider Settings from there.
- Toggle the sidebar with the top left button. Search checks the full text of saved chats. Use **Chat history** to save or manage them. Saving stays optional.
- Select the folder name in the header to change workspace. Hover for its full path.
- Your messages appear on the right. Agent replies support basic Markdown headings, bold, lists, web links, inline code and fenced code with a separate copy button. News cards keep the source link and show timestamps and descriptions when supplied.

## Tools

Use the same input for everything. Try **Tell me what is in my Downloads folder**, **Find my PDF files**, **Search the web for Debian**, or **Tell me the latest news**. Agent recognises common requests and selects the tool automatically. These direct actions work without a model. They do not enter model history. Copy a result into a prompt if you want to share it with your model.

| Input | What happens |
| --- | --- |
| `/list Downloads` | Show your desktop's configured Downloads location, even from another workspace |
| `/list .` | Show names, sizes and folder labels in the workspace |
| `/find invoice` | Find matching names recursively in the workspace, up to 100 matches or 20,000 entries |
| `/info notes.txt` | Show size and modification date |
| `/read notes.txt` | Preview text locally |
| `/mkdir Reports` | Create a new folder after confirmation |
| `/news` | Fetch BBC News headlines with Google News as fallback |
| `/news space exploration` | Get Google News links for a topic using the UK edition |
| `/web Debian documentation` | Search DuckDuckGo with Bing as fallback |

For direct listing and info, the names Downloads, Documents, Desktop, Pictures, Music and Videos refer to your desktop folders. Use `./Downloads` for a subfolder of the workspace. Other direct file commands stay in the selected workspace. Other requests go to your model, which can also request tools. The shortcuts above still work if your phrasing is missed. News includes source links and publication times when available. Feeds can be delayed or unavailable.

Use **Chat history** in the sidebar to save, reopen or delete chat snapshots. **Save chats only when you want to keep the visible results.** Snapshots are plain text JSON stored with user-only permissions in `~/.local/share/aliasaf-agent` by default. Loading an item replaces the current conversation. Reopening a chat keeps the current workspace.

Open the top right **Tools and approvals** menu to allow repeated direct listings or direct searches for this chat. Both start off. You can disable terminal requests there too. A new chat or workspace resets these options. Model-requested actions still require individual review. Provider errors 502, 503 and 504 trigger at most two retries of the model call. Completed actions are not replayed by the retry.

## Permissions and limits

For model-backed tasks, prompts, recent model conversation and approved action results go to the configured model. File reads send up to 16,000 characters. Directory listings include up to 300 entries. The create tool never overwrites a file. Search queries go to the external services shown in the permission dialog.

**Shell commands have your full user permissions and can affect files outside the chosen folder or access the network.** The folder is a working directory, not a sandbox. Review the entire command before approving. Avoid running this app as root. Commands have a 30 second timeout and limited output. Stop prevents further steps but cannot undo changes or retract network requests. Already running requests may finish in the background.

## Build and test from the repository

```sh
python3 -m unittest -v
sh build.sh
sudo apt install ./aliasaf-agent_0.4.0_all.deb
```

To smoke test the installed app with a simulated provider, install xvfb, xauth and dbus-x11 and run `GTK_A11Y=none timeout 30s xvfb-run -a dbus-run-session -- python3 smoke.py`. Remove the app with `sudo apt remove aliasaf-agent`. Settings remain in `~/.config/aliasaf-agent/` by default.
