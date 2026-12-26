# Probe results

Recorded on 2026-12-26 with Claude Code 2.1.358 in the VS Code extension on Windows 11. A temporary hook logged event names and
ids, never prompt text. These facts are the basis of `webstatuslib/state.py` and `webstatuslib/hook.py`.

| Question | Answer | Observed |
|---|---|---|
| Does a permission request fire `PermissionRequest`? | Yes | At once, for the main session and for a subagent (with `agent_id`). `Notification` of type `permission_prompt` follows about 6 seconds later. |
| Does a question dialog fire events? | Yes | `PreToolUse`, then `PermissionRequest`, both with tool `AskUserQuestion`; `PostToolBatch` after the answer. |
| Can wake-ups be told from user prompts? | Yes | See below. |
| Does closing a tab end its process? | Yes | `SessionEnd` with reason `other`; the session file disappears. |
| Does an idle open tab keep its process? | Yes | Five idle sessions were alive after 14 hours. |

## Wake-ups

- Background task: the prompt starts with `<task-notification>`.
- An agent that ends its turn while its own background work runs also sends a `<task-notification>` with status `completed`. Only the
  summary tells it from a finished one: `Agent "NAME" is waiting on its own background work`. It notifies again later.
- Message from an agent: the prompt starts with `<agent-message from=`. It can arrive in the middle of a turn.
- Message from another session: `<cross-session-message from=`. Seen in the queue of a session log, not in a hook event; the status
  that WebStatus recorded for that session fits it.
- Notice about another session: `[Cross-session idle notice]`, seen as a prompt of its own; it had reset a finished session.
  `[Cross-session delivery notice]` is known only from the description of the `SendMessage` tool.
- Timer (`CronCreate`, `ScheduleWakeup`): the plain prompt text, with no marker. The same text is listed in `session_crons` of the
  preceding `Stop`, so a hash of it identifies the wake-up.
- A real user prompt can also start with a tag, for example `<browser_instruction>`. A leading `<` alone proves nothing.

## Other facts

- The id of a `subagent` entry in `background_tasks` equals `agent_id` in that agent's own events.
- `CLAUDE_CODE_ENTRYPOINT` is `claude-vscode` in the extension and `sdk-cli` for `claude -p`.
- Esc fires `Interrupt` and no `Stop`. `/clear` fires `SessionEnd` with reason `clear`, then `SessionStart` with a new session id.
- `SubagentStop` also fires for internal helper agents that no other event mentions.
- Changed hooks apply to sessions that are already open. A changed `CLAUDE.md` did not reach them: six sessions opened before the
  installation never mentioned the new rule in their logs. What a `UserPromptSubmit` hook prints is meant to reach them.
- An empty session file of a process that no longer runs can stay in `~/.claude/sessions/` for weeks.
