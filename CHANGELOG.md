# Changelog

## [Unreleased]

### Usage
- Pi forks report tokens from new requests only, without counting copied history or adding reasoning twice. Peak context still includes the inherited turns.
- Session cards show peak context as a token count. Codex details use the latest recorded context and its recorded window for the progress bar, not lifetime usage or a guessed limit.
- Cumulative cache hit rate now includes cache writes in the input total.
- Session usage is now **Context status**: the detail-pane button shows a mini meter with the latest occupancy, and the dialog leads with context in use on a 0–100% scale, then compactions, then the latest turn's cache reuse. Token totals move into a collapsed section.
- Pi context windows come from an exact provider + model match in the local Pi model table and are labelled as the current Pi configuration; unmatched sessions show the token count with the window unknown, never a guessed limit.
- After a compaction with no new turn yet, the dialog says so instead of showing a stale percentage. Claude separates automatic from manual compactions; Pi shows the total; Codex shows none.

### Install
- `install.sh` only builds the frontend; it no longer registers a launchd agent, and `uninstall.sh` is gone. Run `server.py` under your own process manager with a `PATH` that reaches `pi` and `node` (see README). To drop the old agent: `launchctl bootout gui/$UID/dev.session-index-viewer` and delete `~/Library/LaunchAgents/dev.session-index-viewer.plist`.

## 2026-11-02

### Windows
- The viewer now runs on Windows. Devin sessions are read from
  `%APPDATA%`, Windows paths get the right project name and host label,
  and resume opens a new PowerShell window in the session's folder.
- Delete works on Windows and sends sessions to the Recycle Bin, where
  Restore puts them back. Database-backed sources (Devin, Copilot,
  opencode) leave their JSON recovery dump there too. On a drive with no
  Recycle Bin the delete is refused instead of erasing the session.
- Sessions synced from a Windows machine to a Mac are labelled with that
  machine's user and resume in the matching folder under your home, the
  same as sessions from another Mac.

### Headless conversations
- Headless sessions now show every reply the agent wrote, not just the
  last one. They are a single prompt and one long turn, so only the
  final summary used to appear. Search matches those replies too.
- Devin sessions that compacted their context show the turns from
  before the compaction again, including the original prompt.

## 2026-10-19

### Resume fallback reads your shell config
- When Ghostty cannot be scripted (older than 1.3, or automation
  denied), resumed sessions now start in a shell that reads `.zshrc`,
  so aliases and wrapper functions around the CLIs apply there too.

## 2026-10-14

### Full-text search
- Search now covers the text of every conversation (prompts and
  replies), not just titles and paths. Sessions that match only in
  their conversation show up with a hit count, still in time order.
  Chinese, Japanese and code fragments match.
- In the detail pane, matches are highlighted and `n` / `N` step
  through them.

### Two-pane layout
- A compact session list on the left and the active session's
  conversation on the right replace the card stack. The conversation
  opens at the newest messages. On narrow screens it slides over the
  list.
- Conversations open for every source, not just Devin.
- Pinned sessions use a pushpin and are grouped visibly at the top.
  Delete is a trash icon.
- The oldest sessions are no longer silently cut off past 1,000; if the
  list is ever truncated, it says so.
- Codex titles no longer show injected IDE context or AGENTS.md text,
  and Codex subagent sessions count as headless.

### Headless sessions
- Every source except Pi now marks headless sessions (started by a
  script or another agent), not just Codex. Pi's `-p` runs leave no
  trace that tells them apart.
- A toolbar filter hides headless sessions by default and remembers the
  choice. Grok's headless sessions are shown and marked instead of
  being skipped.

## 2026-09-21

### Session cleanup
- **Delete any session via Trash.** The per-session delete flow (trash
  button on each card, `x` on the active card, or the conversation
  modal) now covers every source, not just Devin. File/dir-backed
  sessions (Claude, Codex, Pi, Grok) are moved into `~/.Trash`
  wholesale; database-backed ones (Copilot, opencode, Devin) first dump
  all session-linked rows to a JSON archive in Trash, then remove them
  (Devin still goes through `devin rm` for its own bookkeeping). When
  `~/.Trash` is unavailable the API reports it and the UI hides the
  delete affordances (`deletable` flag on each session).
- **Turns filter.** A toolbar select (`≤ 1/2/3` user turns) surfaces
  low-activity sessions for pruning — e.g. Pi's one-shot
  "reply with just: ok" noise. Sessions without usage data are
  excluded from turn-capped views rather than guessed at.
- **Multi-select bulk delete.** `m` or ⌘-click marks a card for bulk
  deletion (the card itself carries the selected state — accent border
  and wash, no checkbox). With a non-empty selection a bottom-centre
  action bar offers Select all shown / Move to Trash / Clear; `x`
  deletes the selection instead of the active card, and `Esc` clears
  it. A batch confirmation modal shows the per-source breakdown and a
  title preview, then posts to a new `/api/sessions/delete` endpoint
  that runs each item through the same per-source adapters and returns
  per-session results — partial failures stay listed in the modal for
  retry.

### Codex origins
- **Headless badge.** Codex sessions launched by automation
  (`codex exec`, ACP harnesses, MCP-driven runs) now show a filled
  amber `headless` pill next to the source pill, with the raw
  `session_meta.originator` value in the tooltip. Interactive
  `codex-tui` / `codex_vscode` sessions stay unmarked; unknown
  originators are not assumed headless.
- **Plugin recommendations no longer masquerade as prompts.** Codex
  injects a `<recommended_plugins>` marketplace listing as a user-role
  message at session start; it is now skipped like the other
  boilerplate prefixes so `first_user` reflects the real prompt.

### UI
- **Hero simplified.** The headline and host filter are gone; the
  toolbar is now a single row of search / source / turns / refresh.

### Fixes
- **opencode resume works.** `/api/resume` previously validated every
  non-Devin session id against the hex pattern, which opencode's
  `ses_…` ids could never satisfy. Resume and delete now share a
  per-source id pattern.

### Terminal launch
- **Ghostty resume opens a tab in the running instance.** Resume now uses
  Ghostty's AppleScript dictionary (≥ 1.3, `new tab in front window` /
  `new window` with `initial input`) instead of `open -na`, which spawned a
  throwaway second instance with its own Dock icon. The command runs in a
  normal login shell so the tab stays usable after it exits. Ghostty < 1.3
  still falls back to `open -na`. First use triggers a one-time macOS
  automation permission prompt for the process hosting the server.

## 2026-09-08

### Fixes
- **Devin CLI detection covers `~/.local/bin`.** The Devin executable
  lookup now checks `~/.local/bin/devin` in addition to `PATH`,
  Homebrew, and `/usr/local/bin`, so session deletion works when Devin
  CLI was installed via its own installer instead of a package manager.

## 2026-09-04

### Devin conversations
- **In-app conversation viewer.** Devin session cards can now be opened
  in a conversation modal backed by a new paginated `/api/session`
  endpoint (50 messages per page, up to 200). The backend follows the
  active `message_nodes` chain and collapses consecutive assistant tool
  activity into a single entry with a call count, so large sessions stay
  responsive.
- **Session deletion.** The conversation modal offers a confirmed
  delete flow that calls a new delete API, removes the session via the
  Devin CLI, and evicts the stale cache entry so the card disappears on
  the next refresh.

## 2026-09-03

### Theme
- **Dark mode.** A theme toggle (sun / moon icon) in the hero's
  top-right corner switches between the original warm light palette
  and a new dark palette. The choice persists in `localStorage` and
  falls back to the OS `prefers-color-scheme` on first visit. An
  inline script in `index.html` applies the stored theme before first
  paint to avoid a flash. All surface, text, border, and shadow
  colours were refactored into semantic CSS variables under `:root`
  and flipped as a set via `[data-theme="dark"]`; agent identity
  colours (Claude / Codex / Devin / …) stay the same in both themes.

### Fixes
- **Virtualizer height cache keyed by index, not session.**
  `useWindowVirtualizer` was using the default `getItemKey` (index),
  so the per-item height cache was keyed by position, not by session
  identity. When `filtered` reordered (pin/unpin, session updates, new
  arrivals), the cached heights shifted to the wrong items and
  produced visible gaps and overlaps between cards. The cache is now
  keyed by `sessionKey(filtered[index])` so heights follow their
  content across reorders.

## 2026-08-17

### Sources
- **Three new session sources.** Added adapters for **Pi**
  (`~/.pi/agent/sessions/*/*.jsonl`, per-file JSONL like Codex),
  **Copilot CLI** (`~/.copilot/session-store.db`, SQLite `turns` +
  `assistant_usage_events`), and **opencode**
  (`~/.local/share/opencode/opencode.db`, SQLite `message`/`part`).
  Each is searchable, resumable (`pi --session`, `copilot --resume`,
  `opencode --session`), and reports token/tool usage. Source filter,
  accent colours, and context-window limits updated accordingly.

### Performance
- **Skeleton loading state.** The board now renders shimmer placeholder
  cards while `/api/sessions` is in flight instead of a blank
  "Loading…" line, so the first paint no longer looks frozen (respects
  `prefers-reduced-motion`).
- **Faster Devin refetch.** The Devin adapter only re-aggregates
  `message_nodes` usage for sessions whose `last_activity_at` changed.
  A warm `/api/sessions` (e.g. on tab refocus) dropped from ~0.65s to
  ~0.09s with no change to reported usage.

## 2026-08-11

### Performance
- **Virtual list.** The session board now uses
  [`@tanstack/react-virtual`](https://tanstack.com/virtual) window
  virtualization — only visible cards are mounted in the DOM, and
  variable card heights are measured per-item via `measureElement`.
  `SessionCard` is wrapped in `React.memo` with stable `useCallback`
  props so unchanged cards skip re-render. This keeps the UI smooth
  with the new 1000-session limit.
- **Window-scrolled layout.** Switched from a container-scrolled
  virtualizer to `useWindowVirtualizer` so the hero section scrolls
  away naturally with the page instead of being frozen at the top.
  A back-to-top button (↑) appears in the bottom-right after
  scrolling past the hero.

### Usage modal
- **Context pressure bar.** The usage modal now shows a colour-coded
  progress bar comparing peak context tokens against the model's
  context window limit. Green (< 60 %), yellow (60–85 %), red
  (≥ 85 %). Model → limit mapping is prefix-based and covers Claude,
  GPT/Codex, GLM, Gemini, Grok, DeepSeek, Kimi, and SWE variants,
  including 1 M-context variants.
- **Global single-instance modal.** `UsageModal` state was lifted
  from per-card to the App level so multiple modals can no longer
  stack on top of each other.

### Session limit
- **100 → 1000 sessions.** The default and maximum scan limits were
  raised from 100 / 500 to 1000 / 1000 across the backend
  (`siv/config.py`), frontend API client, and legacy shell indexer.
  This makes older sessions searchable without sacrificing
  responsiveness (virtual list + mtime/size cache).

### Terminal launch
- **Clean Ghostty windows.** Ghostty is now launched with
  `--window-save-state=never` so new terminal instances don't
  inherit the layout of previously closed windows.
