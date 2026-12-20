agent (0.18.0) unstable; urgency=low

  * A Debian package (agent_amd64.deb) is now built and tested on every release, next to the Windows installer, on one release page.

agent (0.17.8) unstable; urgency=low

  * Newer OpenAI models that refuse the old "max_tokens" setting now work: the app retries once with the name they ask for.
  * More automatic tests for the folder limit and read-only (plan) mode.
  * The three one-off audit scripts moved to tests/manual with a note on how to run them.

agent (0.17.7) unstable; urgency=low

  * A program the AI started in the background can now be stopped even after the app was restarted. The app notes each program with the time it started, so it never stops a different program that later got the same number.

agent (0.17.6) unstable; urgency=low

  * Internal clean-up: removed leftover code that nothing uses any more. No change in behaviour.

agent (0.17.5) unstable; urgency=low

  * Linux: command outputs, the journal, the history and copied attachments are now readable only by you, like the session file.
  * Linux: the password prompt is only available to commands that use sudo, doas, pkexec or su, not to every command the AI runs.
  * A mistyped option such as --chek, or --attach without a file, now gives a clear message instead of being ignored.
  * README: the Linux install steps now link to the downloads page.

agent (0.17.4) unstable; urgency=low

  * Reading a file over 20 MB: the "file was cut" note is no longer counted as a line of the file.
  * Linux builds now also check that the window code compiles.

agent (0.17.3) unstable; urgency=low

  * Windows: attached pictures no longer overwrite each other (every picture was getting the same file name).
  * Commands hidden inside quotes with $( ) or backticks are now checked like any other command.
  * Reading a very large file or web page no longer fills the memory; the first 20 MB is read and the AI is told the rest was left out.
  * A key that is rejected is reported as a key problem even when the message mentions billing.
  * An internal error is now written to the log together with where it happened.
  * The build and the downloads are only updated from the main branch, and two builds can no longer overwrite each other.
  * Linux tests now run on GitHub as well. README: install and build instructions brought up to date, and the Windows Settings gaps are listed.

agent (0.17.2) unstable; urgency=low

  * Windows: the AI is told that curl and wget are PowerShell shortcuts for Invoke-WebRequest and that curl.exe is the real curl, so its first web command no longer fails.

agent (0.17.1) unstable; urgency=low

  * The web search tool added in 0.17.0 is removed. It made answers worse. Everything else behaves as in 0.16.3.

agent (0.16.3) unstable; urgency=low

  * After a run that created, changed or ran something, the AI is asked once to check its work against the original request with a tool before it gives its final answer, and to fix anything missing or wrong. Runs that only read things are not checked. The extra step is shown as "Checked the work before finishing".

agent (0.16.2) unstable; urgency=low

  * New icon: a spark on a violet-to-blue background, replacing the globe that looked like a web browser.
  * Windows window: Enter now sends the message (Shift+Enter starts a new line); the multi-line box was swallowing the key.
  * Windows window: the "Esc" hint bubble no longer appears when clicking around; the Esc shortcut still stops a running task.

agent (0.16.1) unstable; urgency=low

  * Windows window: answers are shown formatted (headings, bold and italic, lists, tables, links and code blocks with a Copy button).
  * Windows window: if the engine stops unexpectedly, a Restart button appears.
  * An administrator command that is stopped or times out now says that it may still be running, because Windows does not let this app stop it.

agent (0.16.0) unstable; urgency=low

  * Windows: the AI can run a command with administrator rights when a task really needs it. Windows shows its own permission prompt and nothing runs unless you accept it. The same hard blocks on system folders still apply.

agent (0.15.1) unstable; urgency=low

  * At the start of every task the AI is told which common programs are installed on the computer and which are not (Python, Node, Git and others), so it stops trying programs that are missing. Windows Store shortcuts for Python are not counted as installed.
  * The AI is told to install a missing program for the current user when a task needs it, check that it runs, and then carry on.

agent (0.15.0) unstable; urgency=low

  * Every build now has its own version number. It is shown in the window title and at the bottom of Settings, and the installer carries it.

agent (0.14.0) unstable; urgency=low

  * New native Windows window (WinUI 3) that runs the engine in the background.
  * Windows: commands that create, change or delete files inside the chosen folder no longer ask for approval. Anything outside the folder, system changes and administrator actions still ask.
  * Reading a web page no longer asks because of a long address or because an earlier page looked suspicious; addresses that point to your own network or hide a login still ask.

agent (0.13.0) unstable; urgency=low

  * The app is now called Agent. On Linux, settings and sessions saved under the old name Meridian are still found.
  * Windows version with an installer, a window, a terminal program and its own safety checks for PowerShell commands. See README.md.
  * Not on Windows: plan mode, confined mode and the administrator password window.

meridian (0.12.1) unstable; urgency=low

  * A troubleshooting guide (TROUBLESHOOTING.md) explains each message the app can show and what to do about it, with the steps in plain words. It is installed in /usr/share/doc/meridian.
  * No program changes.

meridian (0.12.0) unstable; urgency=low

  Added in 0.12.0
  * Helper agents. For a side job (searching many files, reading long documents, trying something out) the agent can hand the task to a helper. The helper works in its own separate conversation with the same tools and gives back only a final report, so the main conversation stays short.
  * Everything you have set applies to helpers too: plan mode, confined mode, asking before risky actions, hidden secrets and your instructions. Their questions to you appear in the same place as the main agent's.
  * Files a helper changes can be undone with /undo like any other change. Helper work is counted in the session's token total.
  * Progress shows as short lines ("helper started", the helper's tool calls, "helper finished").

  Limits of 0.12.0
  * One helper runs at a time, for at most 40 steps. A helper cannot ask you questions or start other helpers.
  * The helper's own conversation is not kept after it finishes; only its report is saved with the session.
  * Tested with a stand-in service, not with a real AI service.

