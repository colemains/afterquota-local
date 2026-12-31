# Operations and limits

## Timing and delivery

Each schedule is one normalized record. An immediate SQLite transaction creates a run and advances the timer together. The worker pool defaults to two workers and accepts 1–16 with `--workers`. A partial unique index prevents overlapping runs of one job. Local model requests share a single inference lock to reduce memory pressure. Other jobs can continue when a worker is available. If all workers are busy, a manual request waits in SQLite. The scheduler processes eligible timers, manual requests and event requests in time order, preferring queued requests on ties. A task never overlaps itself. Other jobs can still proceed while a model is occupied.

**Manual runs.** Each task has space for one waiting manual request and a separate waiting event run, including while another copy runs. Repeated submissions during that wait return the existing request ID. Once the earlier request has started, another can be queued. Cancelling a waiting request preserves the timer. Pausing a task cancels both pending requests and stops its automatic triggers. A run already in progress finishes normally. Cancel a waiting request or let it finish before editing or deleting its task. The single-task Run now button can intentionally run a paused or finished task without enabling it. Batch runs in the dashboard include active tasks only.

- Choose once, daily, selected weekdays, monthly, or every 1–525,600 minutes or 1–31,536,000 seconds. Weekday 0 is Monday. Day 31 of a monthly task means the last day of the month. Calendar schedules use IANA zones. Install time zone data with `python -m pip install tzdata` if a zone is missing. UTC is always available.
- Spring gaps move to the first valid minute that day. Fall repeats use the first occurrence. The list shows next runs in the browser's zone.
- Timers are checked roughly twice per second. Feed-backed tasks have a one-minute minimum for automatic repetitions. A one-second interval is a requested cadence. Runtime, contention and host sleep can delay it. After downtime, an overdue job runs once and skips old repetitions. Intervals retain their phase. Resuming or saving recalculates from now. Running manually preserves the scheduled timer.
- Waiting requests survive a restart. A crash after a claim leaves the run marked interrupted at the next start. Inspect it before running again. Errors stay visible. Repeating tasks try again at the next scheduled time. One-time tasks finish after the scheduled attempt. There is no guarantee of exactly-once external delivery.
- The dashboard displays the latest 100 runs across tasks. The database keeps 100 per task, up to 60,000 characters per result. Removing a task cascades to its history. Clearing results leaves queued and running work and feed tracking intact. Editing a definition resets feed tracking.
- Browser notifications are optional and include task titles. They are best effort while a dashboard tab is open. Inbox persists with the server. There is no mobile push or email relay.

## Feeds and models

Use a direct public HTTPS RSS or Atom feed. The reader requires port 443 and public IPv4, verifies TLS, skips redirects and rejects XML DTDs and entities. It accepts up to 2 MiB of UTF-8 XML. There is no account login, proxy support, or website crawling. The first check includes existing matches. The next check considers the first 100 entries against 2,000 remembered identifiers. Up to 20 new matches per check, or four for a generated briefing, are recorded after success. A comma-separated list of feed keywords matches any term. An empty list accepts every item. Frequent changes or recycled IDs can cause misses or repeats.

Text search uses SQLite FTS5 and BM25, overlapping passages, up to 24 query terms, and a small English stop list. It can miss paraphrases. Model requests include a bounded excerpt of the available references, current instructions, optional pinned notes, and up to four recent chat turns. Results can be inaccurate. Review the quoted passages. No model output is executed as a command.

## Files and backups

Data lives in `~/.afterquota-local/local.sqlite3` by default. Set `--home PATH` before the subcommand to use another directory. Use a local disk, one scheduler per directory. For a complete backup including run history, stop the scheduler, copy the entire data directory privately, then restart. Never share a live SQLite file on a network drive. A portable package includes selected definitions, documents and instructions only. It omits active state, run history, feed identifiers, model weights and live connections.

The dashboard accepts files up to 128 MiB. The command line can read a larger ZIP when its recognized JSON members together fit the 128 MiB limit. Up to 256 numbered conversation shards are read without extracting files. Load larger exports one shard at a time. Individual document text is limited to 12 million characters. Very large JSON files require additional RAM. Imports reject ambiguous ChatGPT branches. Review generic transcript formats manually. Attachments, tools and arbitrary account metadata are excluded. Duplicate normalized documents and tasks are skipped on import.

```sh
python -m afterquota import chats.zip
python -m afterquota import chats.zip --save
python -m afterquota ask "pilot release"
python -m afterquota status
python -m afterquota export private.aqlocal.json
```

The first import command reports counts only. The second saves all supported entries. Add `--replies` for visible assistant replies or `--apply-folders` to restore folder labels. Use `--apply-profile` to apply instructions from a trusted AfterQuota package. Export and compile refuse to overwrite an existing path. The documented package format is illustrated in [the example](../examples/start.aqlocal.json). Only pin content you would be comfortable copying into a permanent system prompt.

## Chat folders

Only imported ChatGPT, Claude and generic conversations and saved Ask chats are eligible. Notes and files remain searchable without automatic filing. **Save chat** records a snapshot of successful questions in the current Ask session. Including model replies is optional. Reimporting the same normalized title, origin and text skips the duplicate. An updated export with changed text creates a separate snapshot.

The matcher compares up to 96 frequent terms drawn from the title and the first 6,000 characters of each chat. It drops common English terms and marked assistant replies, boosts title words and weights terms by their rarity among confirmed examples. It scores cosine similarity to the closest confirmed example per folder. A move requires two shared terms, a score of at least 0.42 and a lead of at least 0.12 over the next folder. These are heuristic cutoffs. The displayed percentage measures word similarity, with no probability guarantee. Short titles, other languages, synonyms and generic vocabulary can reduce accuracy.

Only manual choices and confirmations count as examples. Correct a match by moving it. **Undo** keeps it unfiled even on later passes. **Allow matching** makes it eligible for the next manual pass. Auto-filing runs on new chats when the switch is on. Bulk filing leaves already placed chats alone. Removing a folder returns its chats to Unfiled. Deleting the document itself in Memory removes its label and search passages.

A portable package can include the folder name for each selected chat. Choose to restore labels during import. Matching names merge, empty folders and auto-file settings stay behind, duplicate documents keep their existing choices and restored examples require confirmation. Keep the entire data directory to preserve every setting.

## Startup on Windows

Run `./scripts/start-at-login.ps1 -Workers 8` from PowerShell in the extracted folder to create a shortcut in your user Startup folder. Omit `-Workers` for two. Remove the shortcut with `./scripts/start-at-login.ps1 -Remove` before changing the configured worker count or installation path. Launching at sign-in does not wake a sleeping computer.

## Startup on macOS or Linux

Move the source to a permanent location. Test `python3 -m afterquota` there, then stop it. Use the same Python 3.11+ interpreter to preview a per-user launchd agent or systemd service. Check both paths. Use the second line only if you want to create the file. The helper refuses to overwrite an existing file.

```sh
python3 scripts/login_service.py --workers 8
python3 scripts/login_service.py --workers 8 --save
```

**macOS**. In a terminal under the same signed-in user, run these commands to start and check the agent.

```sh
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/local.afterquota.scheduler.plist"
launchctl print "gui/$(id -u)/local.afterquota.scheduler"
```

To stop, run `launchctl bootout "gui/$(id -u)/local.afterquota.scheduler"` and remove only the generated plist to disable future launches. An agent depends on the login session. Avoid operating-system protected folders that prevent the agent from reading source files.

**Linux**. The helper writes the unit to the path below. Skip manual creation if you used the helper. Then run the activation commands after the unit example.

## Linux user service

Place the source in `~/afterquota-local`. Check that `/usr/bin/python3` is Python 3.11+ with FTS5. Create `~/.config/systemd/user/afterquota-local.service` with the following content.

```ini
[Unit]
Description=AfterQuota Local scheduler

[Service]
WorkingDirectory=%h/afterquota-local
ExecStart=/usr/bin/python3 -m afterquota --no-open
Restart=on-failure
RestartSec=5
UMask=0077

[Install]
WantedBy=default.target
```

Run `systemctl --user daemon-reload` and `systemctl --user enable --now afterquota-local`. A user service usually depends on an active user session. Check status with `systemctl --user status afterquota-local`. Stop and disable it with `systemctl --user disable --now afterquota-local`. For a trusted host you administer, forward the dashboard over SSH with `ssh -L 8765:127.0.0.1:8765 user@host`. Open the same loopback address locally. Never expose the HTTP server to a LAN or the public internet.

## Optional test environments

The browser scenario uses an isolated workspace and synthetic text. In a separate test environment, run `python -m pip install playwright`, `python -m playwright install chromium` and `python scripts/ui_test.py`. It exercises desktop and phone layouts, creating an eighth task, results, edits, document review, search, export and downloading a recipe. The CI definition also checks several Python and operating system combinations. A configured workflow is not proof it passed. The offline tests use a simulated Ollama HTTP service. Run `python scripts/check_ollama.py qwen3:4b` for real generation.
