# Agent for Debian 13

A GTK4 and Libadwaita desktop assistant. Use your own Ollama installation or an OpenAI-compatible Chat Completions provider. No model or subscription is included.

## Install

Download [aliasaf-agent_0.3.0_all.deb](https://github.com/aliasaf-web/agent/raw/refs/heads/main/packages/aliasaf-agent_0.3.0_all.deb) and run these commands from the download folder.

```sh
sudo apt install ./aliasaf-agent_0.3.0_all.deb
aliasaf-agent
```

You can also open **Agent** from the applications menu.

## First run

* For local use, start Ollama and enter the name of an installed model. The defaults are `http://localhost:11434/v1` and `llama3.2`. If you have Ollama installed, `ollama pull llama3.2` downloads that model. Leave the key blank.
* For a hosted provider, open settings and enter its HTTPS base URL, exact model ID and API key. For example, use `https://openrouter.ai/api/v1` with an OpenRouter model ID. The app appends `/chat/completions`. Changing the URL clears the key. The app remembers the base URL, model and selected workspace. Keep credentials out of URLs.
* Choose a local folder, preferably an empty test folder. Try **Create a file called hello.txt containing Hello Debian, then read it back**. Review each proposed action. Cancel ends the task.
* A new conversation or a folder change clears chat history. Each request permits up to eight actions. Models must follow the JSON instructions to take actions. Some models may just reply with text.

## Chat interface in 0.3.0

- The rectangular writing box expands as you type. Press **Enter** to send and **Shift+Enter** to insert a line break. Long drafts scroll inside the box. The send button becomes Stop during a request.
- Choose the model name inside the writing box to switch saved profiles, save the current one or open model settings. Changing providers clears the API key and keeps the previous provider’s history out of the next request.
- Toggle the sidebar with the top left button. Search checks the full text of saved chats. Use **Chats and profiles** to save or manage them. Saving stays optional.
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

Use **Chats and profiles** in the sidebar to save, reopen or delete chat snapshots and model profiles. **Save chats only when you want to keep the visible results.** Snapshots are plain text JSON stored with user-only permissions in `~/.local/share/aliasaf-agent` by default. Loading an item replaces the current conversation. Reopening a chat keeps the current workspace. Use the original provider URL to continue its model history. API keys entered in settings remain in memory only.

Open the top right **Tools and approvals** menu to allow repeated direct listings or direct searches for this chat. Both start off. You can disable terminal requests there too. A new chat or workspace resets these options. Model-requested actions still require individual review. Provider errors 502, 503 and 504 trigger at most two retries of the model call. Completed actions are not replayed by the retry.

## Permissions and limits

For model-backed tasks, prompts, recent model conversation and approved action results go to the configured model. File reads send up to 16,000 characters. Directory listings include up to 300 entries. The create tool never overwrites a file. Search queries go to the external services shown in the permission dialog.

**Shell commands have your full user permissions and can affect files outside the chosen folder or access the network.** The folder is a working directory, not a sandbox. Review the entire command before approving. Avoid running this app as root. Commands have a 30 second timeout and limited output. Stop prevents further steps but cannot undo changes or retract network requests. Already running requests may finish in the background.

## Build and test from the repository

```sh
python3 -m unittest -v
sh build.sh
sudo apt install ./aliasaf-agent_0.3.0_all.deb
```

To smoke test the installed app with a simulated provider, install xvfb, xauth and dbus-x11 and run `GTK_A11Y=none timeout 30s xvfb-run -a dbus-run-session -- python3 smoke.py`. Remove the app with `sudo apt remove aliasaf-agent`. Settings remain in `~/.config/aliasaf-agent/` by default.
