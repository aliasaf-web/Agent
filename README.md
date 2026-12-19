# Agent

A general-purpose AI agent for the terminal. It works with any service that speaks the OpenAI or Anthropic format, including your own server. It runs commands, reads, writes and edits files, and fetches web pages, until the task is finished or you stop it.

## Install on Debian 13 (step by step)

1. Download the `.deb` file from the [Releases page](https://github.com/aliasaf-web/Agent/releases) (its name looks like `agent_VERSION_amd64.deb`) to your Downloads folder.
2. Open the **Terminal** program.
3. Type this and press Enter (it asks for your password; nothing shows while you type it):

       sudo apt install ~/Downloads/agent_*_amd64.deb

4. Open **Agent** from your applications menu. A window opens. (If you prefer the terminal, type `agent` instead.)
5. The first time, the window asks you to connect a service: its kind, web address, your key, and the model. Your key is saved in a file only you can read.

## Building from source

You need Rust (https://rustup.rs) and, for the window, the GTK 4 development files and pkg-config. On Debian: `sudo apt install libgtk-4-dev pkg-config build-essential`. Then run `cargo build --release`. To build without the window (terminal and engine only), run `cargo build --release --no-default-features`. `sh run-tests.sh` runs all the tests as a normal user.

## Using it

In the window or the terminal, type what you want done and press Enter. While it works you can type more to add information. Press the **Stop** button (or Esc in the window, Ctrl-C once in the terminal) to stop; everything done so far is saved. In the terminal, type `/help` for all commands.

- `/undo` restores the last file the agent changed.
- `/continue` carries on a paused session.
- `/approval` chooses when the app asks before acting (default: only before things that delete or overwrite).
- `/system` shows exactly what the model is told.

## Administrator tasks

When an approved command needs administrator rights (sudo), Agent asks for your password in a small window (or in the terminal). The password goes directly to sudo, is not stored or logged, and is never shown to the agent.

## Web requests

In the default mode Agent asks before fetching an address on your own computer or network, an address with a login or a lot of data in it, or any address after it has seen suspicious text in the same run.

## Uninstall

    sudo apt remove agent

Your sessions, memory and settings stay in `~/.local/share/agent` and `~/.config/agent`. Delete those two folders to remove them.

## What it never does

It will not run as root. Even if you approve, it refuses to change system folders, your home folder itself, or its own records, and refuses recursive deletion of those places and disk formatting. These checks look at the command text, so they are a safety net and not a guarantee; the approval prompts and the undo snapshots are the real protection.

## Privacy

No telemetry. The only network traffic is to the provider you choose (your messages, files you ask it to read, and command output go there) and to web addresses the agent fetches for you.

## Known gaps in this version

See the changelog in `/usr/share/doc/agent/`.

## The window

The window is a native GTK4 window, the same toolkit Debian's own desktop apps use. Closing it while a task runs stops the task safely; everything is saved. The terminal version is still available by typing `agent` in a terminal.


## Plan mode and confined mode

Plan mode (tick "Plan only", or /plan): the agent investigates and proposes steps; nothing is changed.

Confined mode (Settings, or /confine <folder>): the agent can change files only inside one folder and /tmp, and read only that folder and system folders. The kernel enforces this for commands, so it cannot be bypassed from inside a command. Needs a Linux kernel with Landlock (5.13 or newer, enabled on most current systems). Not available together with administrator commands.


## Sessions, hidden secrets and settings backup

Rename, copy and search sessions from the sidebar. Retry or Edit one of your messages to run it again from that point. Settings can be exported (without keys), imported and reset from Settings. Passwords, tokens and keys in what the agent reads are hidden from it by default; turn that off in Settings if a task needs them.


## Backup service, task list and the check command

Settings, Backup service (or /fallback <name>): a second service the agent switches to when the main one fails. The task list appears above the message box while the agent works on a multi-step job. Run agent --check at any time to test the setup and get a plain list of what to fix.


## Attachments

Click Attach (window) or use /attach <file> (terminal) to send images and text files with your next message. The agent can read other kinds of files by path.

## MCP programs

Settings has a box for MCP programs, one per line: name = command and arguments. The agent can then use their tools. It asks before using a tool unless the program says the tool only reads. Plan mode allows read-only tools only, and confined mode turns MCP off. In the terminal: /mcp, /mcp add, /mcp remove, /mcp env.

## Helper agents

For a side job the agent can start a helper. The helper has its own short conversation and returns only a report. Your plan mode, confined mode and approval settings apply to it, and its file changes can be undone with /undo.

## When something goes wrong

Run `agent --check` first. TROUBLESHOOTING.md (installed with the app in /usr/share/doc/agent) explains each message in plain steps.

## Windows

Download Agent-Setup.exe from the Releases page of https://github.com/aliasaf-web/Agent, run it, and follow the steps. It installs for your account only and needs no administrator rights. Open Agent from the Start menu, then connect an AI service in Settings (service, API key, model).

What differs from the Linux version:
- Commands run through Windows PowerShell. The app never deletes or overwrites the Windows folder, Program Files, other users' folders, a drive root or your whole home folder, and asks before other risky actions.
- Plan mode and confined mode need a Linux feature and are not available. Turning them on stops commands from running.
- When a task needs administrator rights, the agent asks to run that one command as administrator. Windows shows its own permission prompt, and nothing runs unless you accept it.
- The Windows Settings window does not yet have the backup service, MCP programs, context and step limits, keys read from an environment variable, or settings export and import. The terminal version and the settings file can still set them.
- Settings are in %APPDATA%\agent and sessions in %LOCALAPPDATA%\agent.
- For the terminal version, open a Terminal and run: "%LOCALAPPDATA%\Programs\Agent\bin\agent-cli.exe"
