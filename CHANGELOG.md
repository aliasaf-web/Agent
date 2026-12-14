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

