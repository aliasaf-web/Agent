# Agent for Debian 13

A GTK4 and Libadwaita desktop assistant. Use your own Ollama installation or an OpenAI-compatible Chat Completions provider. No model or subscription is included.

## Install

Download [aliasaf-agent_0.1.0_all.deb](https://github.com/aliasaf-web/agent/raw/refs/heads/main/packages/aliasaf-agent_0.1.0_all.deb) and run these commands from the download folder.

```sh
sudo apt install ./aliasaf-agent_0.1.0_all.deb
aliasaf-agent
```

You can also open **Agent** from the applications menu.

## First run

* For local use, start Ollama and enter the name of an installed model. The defaults are `http://localhost:11434/v1` and `llama3.2`. If you have Ollama installed, `ollama pull llama3.2` downloads that model. Leave the key blank.
* For a hosted provider, open settings and enter its HTTPS base URL, exact model ID and API key. For example, use `https://openrouter.ai/api/v1` with an OpenRouter model ID. The app appends `/chat/completions`. Changing the URL clears the key. Only the base URL and model are saved. Keep credentials out of URLs.
* Choose a local folder, preferably an empty test folder. Try **Create a file called hello.txt containing Hello Debian, then read it back**. Review each proposed action. Cancel ends the task.
* A new conversation or a folder change clears chat history. Each request permits up to eight actions. Models must follow the JSON instructions to take actions. Some models may just reply with text.

## Permissions and limits

Prompts, recent conversation and approved action results go to the configured model. File reads send up to 16,000 characters. Directory listings include up to 300 entries. The create tool never overwrites a file. Search sends your query to DuckDuckGo and returns titles and links when available. Its HTML interface may block automated requests.

**Shell commands have your full user permissions and can affect files outside the chosen folder or access the network.** The folder is a working directory, not a sandbox. Review the entire command before approving. Avoid running this app as root. Commands have a 30 second timeout and limited output. Stop prevents further steps but cannot undo changes or retract network requests. Already running requests may finish in the background.

## Build and test from the repository

```sh
python3 -m unittest -v
sh build.sh
sudo apt install ./aliasaf-agent_0.1.0_all.deb
```

To smoke test the installed app with a simulated provider, install xvfb, xauth and dbus-x11 and run `GTK_A11Y=none timeout 30s xvfb-run -a dbus-run-session -- python3 smoke.py`. Remove the app with `sudo apt remove aliasaf-agent`. Settings remain in `~/.config/aliasaf-agent/` by default.
