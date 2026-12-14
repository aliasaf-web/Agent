# Agent: when something goes wrong

Start with the check. Open a Terminal and type:

    agent --check

It tests your service and key, the backup service, the folders, whether a window can open, and which safety features your computer supports. It says what to fix.

In the window, Settings has a button "Copy details for troubleshooting". It copies the latest requests to your AI service and what came back (never your key). Paste it into a message when you ask for help.

## Messages and what to do

**"The provider rejected the API key"**
The key is missing, wrong, or not allowed to use that model. Open Settings, select your service, and paste the key again. Copy it from the service's website without spaces before or after. In the terminal, type /setup.

**"no credit left" or "quota is used up"**
Your account with the service has run out. Add credit on the service's website. Or choose another service in Settings. A backup service (Settings, Backup service) takes over automatically next time.

**"limiting how fast requests can be sent"**
Wait. The app tries again by itself (up to 6 times, waiting longer each time). If it keeps happening, use a different model or service.

**"could not reach the provider"**
Check the internet connection and the web address in Settings. Local services such as Ollama must be running first.

**"unknown model name" or "an option it does not support"**
The model name in Settings is wrong for that service. Pick one from the list (the Detect or Models button), or type it exactly as the service writes it.

**"requires an output limit"**
Anthropic-style services need a number for the longest answer. Settings, Advanced, Output limit. Use the model's documented maximum. (Terminal: /set output <number>.)

**"The conversation is longer than the model can read"**
The app shortens older parts by itself. If it says it cannot do so safely, start a new session with /new and say what you were doing.

**"Paused: ..."**
Nothing is lost. Press Continue (terminal: /continue) or send a new message.

**"agent will not run as root"**
Start it as your normal user, not with sudo. It asks for administrator rights only when a task needs them.

## The window does not open

- Run `agent --check` and read the "window" line.
- Start it from a Terminal with `agent --gui` and read what it prints.
- On a computer with no screen (a server, or over SSH) use the terminal version: just `agent`.

## Files and folders

**"Refused ... confined mode"**
You limited the agent to one folder (Settings, Confine). It cannot change files outside it. Clear the box to lift the limit.

**"Plan mode is on"**
The agent may only look and plan. Untick "Plan only" (terminal: /plan off) to let it make changes.

**Tools from ~/.cargo or ~/.nvm are not found while confined**
Confined mode cannot read your own program folders. Turn confined mode off for jobs that need them.

## Administrator tasks (sudo)

If a command needs a password, the app opens its own password window. If that does not appear, run `agent --check` and read the "sudo" line. The password is never saved or shown to the AI.

## MCP programs

`agent --check` lists each program and whether it started. Common causes: the command is not installed (for example `npx` needs Node.js), a wrong path, or a missing key in the program's environment (/mcp env NAME KEY=value). MCP is switched off in confined mode.

## Hidden values the agent needs

Passwords and keys are hidden from the agent by default. If a job needs the agent to read such a value, untick "Hide passwords, tokens and keys" in Settings for that job.

## Where things are stored

- Settings: ~/.config/agent/config.json
- Sessions and memory: ~/.local/share/agent

Export your settings first (Settings, Export) before deleting anything. To start completely fresh, close Agent and delete those two folders.

## Still stuck

Run `agent --check`, copy the troubleshooting details, and ask for help with both pasted in.

## Windows

- If Windows says the installer is from an unknown publisher, choose "More info" and then "Run anyway". The installer is not signed.
- If the window does not open, run `"%LOCALAPPDATA%\Programs\Agent\bin\agent-cli.exe" --check` in a Terminal and read what it says.
- Commands are run with PowerShell. If a command fails with "not recognized", the program is not installed or not on your PATH.
