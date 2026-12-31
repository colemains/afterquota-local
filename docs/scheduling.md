# Use the same schedule queue from different tools

All interfaces use the same local SQLite workspace by default. One scheduler runs the work. The dashboard, CLI and MCP server create records in that queue. No paid API or model is needed for reminders or search.

## Get seven schedules running

In a terminal, open the extracted project directory. Use `py -3` on Windows or `python3` on macOS and Linux if your Python command differs. Start the scheduler with `python -m afterquota`. In a second terminal in the same directory, run the first line below to see the next three times for each example. The second command saves seven active example tasks, using UTC for calendar times.

```sh
python -m afterquota tasks preview examples/schedules.json
python -m afterquota tasks add examples/schedules.json
python -m afterquota status
python -m afterquota tasks list
```

For a disposable test with no changes to your regular data, use `python -m afterquota --demo` on its own. The command-line tools normally address the permanent workspace. Use `--home PATH` before any subcommand to select another one. Put a shared workspace on local storage. Keep a single scheduler owner.

## Manage from a script

Pass a JSON object or array of objects. Use `-` as the filename to read standard input. Input is UTF-8, up to 16 MiB per invocation. The whole batch is validated and saved in one transaction. An invalid entry rolls back all new records. Exact replays preserve each existing timer and state, including paused or finished tasks. Use **Duplicate** on the dashboard to deliberately create another copy. Dashboard workspace imports are always paused. CLI `tasks add` enables new tasks unless you specify `--paused`. Never enable an unreviewed feed or model prompt.

```json
{
  "title": "Review release notes",
  "kind": "search",
  "prompt": "release checklist",
  "mode": "weekly",
  "days": [0, 4],
  "time": "09:00",
  "tz": "America/New_York"
}
```

| Field | Values |
| --- | --- |
| title | 1 to 120 characters |
| kind | `reminder`, `search`, `feed` or `ollama` |
| prompt | Reminder, query or local prompt up to 8,000 characters. Optional comma-separated keywords for a feed. |
| mode | `interval` takes integer `minutes` from 1 through 525600. Other modes require `time` in 24-hour HH:MM. |
| calendar | `daily` needs only a time. `weekly` takes `days` with Monday 0 through Sunday 6. `monthly` takes `day` 1 through 31, limited to the last day of a short month. `once` takes a future `date` in YYYY-MM-DD and a time. |
| tz | IANA zone, default UTC. Install tzdata for missing zones. |
| url | Public HTTPS RSS or Atom address, required for feeds and optional for conditional model runs. |
| model, memory | For Ollama, supply an installed `model` name and optionally set `memory` to true to retrieve matching passages. |

Use only fields for the selected mode and action. The commands return JSON. Due times in task listings are Unix seconds. Supply your task ID from `tasks list`. Use the run ID from `history` for a specific result.

```sh
python -m afterquota tasks pause 7
python -m afterquota tasks resume 7
python -m afterquota tasks history 7
python -m afterquota tasks result 12
```

The command `python -m afterquota tasks delete 7` permanently deletes task 7 and its results. Use **Edit** or **Run now** on the dashboard to change a task or test it without shifting the timer. The CLI prints private definitions and results to your local terminal. Avoid shared logs.

## Let an AI client create schedules

For a desktop client that supports [MCP tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) over [stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), run the command below from the final project location.

```sh
python -m afterquota mcp --config
```

Copy the generated server entry into the client's local MCP configuration. If the client provides individual fields, use the printed executable and arguments in order. Restart the client. Keep confirmations enabled. The configuration contains local paths. Regenerate it after moving the project. A client that only supports remote URLs cannot use this transport. No subscription or provider sign-in is required by the server.

| Tool | Effect |
| --- | --- |
| `scheduler_status` | Returns counts, tasks due and recent polling information. |
| `preview_schedule` | Validates one definition and shows up to three projected run times without writing. |
| `create_schedule` | Saves one definition and returns its ID, state and next due time. New reminders start enabled. New search, feed and local model tasks start paused for review in **Schedules**. |

Try asking your client to preview a weekday reminder at 09:00 UTC to check a project list. After verifying the times, ask it to save the reminder with `create_schedule`. Check the returned ID in **Schedules**. The MCP tools cannot retrieve notes, task lists, results or prompts, activate a paused job or run shell commands. The client can see the inputs you give it. Use only a trusted client.

## Run without a dashboard

Choose either the continuously running service in the [operations guide](operations.md) or a periodic system timer invoking `python -m afterquota tick` in the project directory. The latter runs due work once and exits, returning the run IDs. It refuses a second owner of the workspace. For example, with a POSIX cron implementation, replace both absolute paths below and use your own user account.

```cron
* * * * * cd /absolute/path/to/afterquota-local && /absolute/path/to/python3 -m afterquota tick
```

A long run can overlap the next launch. The second process exits with a lock error. The next successful tick catches up once per overdue task. Check the actual run status in history, since a recorded run can include an error. The `recent_heartbeat` status means a poll was recorded in the last 30 seconds. With a once-per-minute timer, check the `last_tick` timestamp instead. A powered-off host cannot run or notify you.
