# Agent releases

## 1.4.0 · 2 January 2027

- Let models choose tools for natural language requests.
- Separate operations, observations and verification results.
- Prevent file replacements and review unconfined actions.
- Improve history, attachments, search, providers and MCP.
- Check upgrades from 1.3.2 and verify installation links.

## 1.3.2 · 1 January 2027

- A search page that answers 202 does not mean "no news today": DuckDuckGo
  refused both of its pages on a real desktop. Search now tries several keyless
  routes in turn — DuckDuckGo's two pages, Bing's feed, Mojeek, Marginalia — and
  the first that answers with usable results is the one used.
- A feed is read as data, never run, and both HTML and feed results are filtered
  by the query words that the model supplied.
- **Your own search address** can be set in Tools and approvals and is tried
  first. Any page or feed that answers with links works, so a network that
  refuses every built-in route is still one field away from working.

## 1.3.1 · 1 January 2027

- Make web search actually work: ask as an ordinary browser, read both of the
  search engine's no-JavaScript pages, and take every outbound link rather than
  one CSS class that the page may have stopped using.
- Report a failed search with its reason — which host answered what — instead of
  telling the user to supply a link.
- Stop giving up after two failed searches. The reason is passed to the model,
  which rephrases, reads a page it knows, or answers from what it has.
- A failed lookup no longer replaces the model's answer. Only a failed **change**
  is held in front of the user, because only a change can silently not happen.

## 1.3.0 · 1 January 2027

- Probe the running system at startup instead of assuming a distribution.
- State the detected distribution, package manager, session and elevation to the model.
- Offer installation only where a supported local package manager exists.
- Give the model every capability the machine has and let permissions decide, not phrasing.
- Review changes that follow a request for advice instead of hiding the tools.
- Confine reviewed shell commands with bubblewrap when the system provides it.
- Stop a page read on Stop and after a wall-clock deadline.
- Accept compatible providers that answer with plain text instead of a block list.
- Start even when the version file is missing.
- Offer tools from external Model Context Protocol servers, each reviewed before it runs.
- Move, copy and recycle files with the exact change shown before anything happens.
- Recycle through the desktop wastebasket so a removal can be undone.
- Read the local system log from the journal or a text log, whichever this machine has.
- Check a service, and change one through the desktop authentication dialog.
- Give the model the machine: one general command tool instead of a per-distribution installer.
- Run `sudo` commands through the desktop authentication dialog instead of refusing them.
- Install with whatever this computer actually uses, then keep going.
- Remove the installer allowlist, the APT-only tools and their shortcuts.
- Send the model back when it claims an action it never ran.
- Decide shell review by what a command can change, not by its name: a command that runs where nothing is writable needs no approval, and one that changes files or asks for root does.
- Prove a read-only run really cannot write before trusting it, and ask when this computer cannot prove it.
- Tell the dialog whether the command changes files or runs as administrator.
- Answer a question about this computer by looking for the answer instead of refusing every command because the sentence was phrased as a question.
- Review a change proposed after a question instead of discarding it.
- Remove the news tool, the Google News and BBC feeds and the fixed British region: the model writes the query, chooses the source and reads it.
- Search with one transport instead of two, and report a failed search instead of falling back to a different engine.
- Remove the thirty-second wall: a command now runs until it finishes or the user stops it, and its output is kept instead of cut at 16,000 characters.
- Remove the last ceilings: no cap on how much a command may print, no cap on how much of a file or page is read, and no cap on how many actions one request may take. The "Actions per request" setting is gone with its pause.
- Attachments carry any number of items, files of any size and unlimited extracted text; the item, byte, character, pixel and combined-image ceilings are gone.
- An external tool call has no time limit and its output is not cut: a server that keeps working finishes, and Stop ends the wait.
- Tool results, page text and the private result carried to a follow-up are no longer trimmed at 16,000 characters before the model sees them.
- The log tool returns the whole log, not the last 200 entries cut to 20,000 characters, and an attached folder lists every entry.
- Reading the log, checking a service, changing one and extracting PDF text no longer have a deadline: a slow machine is allowed to finish. Only the once-per-session probe that asks "is there a journal or a manager here?" stays bounded, so a window cannot wait on it.
- A recorded action keeps its whole result, URL and path. Older turns are left out whole when they cannot fit, and the model is told they were left out instead of silently losing them.
- Inherit the session's real PATH and mount every folder on it read-only, so programs in `/nix`, `/opt`, `/snap`, `/usr/local` or a user prefix are found.
- Make the whole home folder visible read-only to a confined command, not just the workspace.
- Accept plain HTTP, any port and addresses on the local network. A local address asks once instead of being refused; a public name that resolves into the private network is still refused as a rewrite.
- Stop treating a dotfile or a "sensitive" filename as a reason to ask; keep the filename check only for attachments that would be sent to a provider.
- Read the log through any readable `/var/log` file or `dmesg`, and check or change services through `systemctl`, `rc-service`, `service` or `sv`.
- Identify `nix`, `guix`, `portage`, `flatpak`, `snap`, `brew` and `pkg`, and never state that no package manager exists.
- Lift the 1 MB edit limit and the item and byte limits on a copy.
- Stop letting an English phrase take a request away from a connected model.

## 1.2.1 · 1 January 2027

- Handle empty versions for packages Debian lists as absent.
- Stop if the package status check fails or returns incomplete data.

## 1.2.0 · 1 January 2027

- Choose tools according to the current request and device context.
- Compare local package options for software described by purpose.
- Show the proposed package and reason before installation approval.
- Verify installed versions and keep follow-up questions on topic.

## 1.1.0 · 1 January 2027

- Read supplied web pages before answering questions about them.
- Retain original download links and show clickable sources.
- Filter unrelated search hits and retry with another source.
- Report access failures without guessing why a page is unreachable.
- Keep research folded in chat and use links in copied conversations.

## 1.0.0 · 1 January 2027

- Remember interrupted requests and verified actions.
- Show progress and let users choose a limit for each request.
- Explain approvals and protect sensitive filenames.
- Keep personal paths out of routine file errors.
- Improve saving and keep previews when a chat cannot be deleted.
- Add local diagnostics, package documentation and upgrade checks.

## 0.9.0 · 1 January 2027

- Added approval levels, single-send attachments and persistent image previews.

## 0.8.0 · 1 January 2027

- Added attachments, chat titles and a separate workspace for each chat.

## 0.7.0 · 1 January 2027

- Added automatic saving and a searchable chat sidebar.
