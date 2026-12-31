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
| mode | `interval` takes one positive whole number, either `minutes` up to 525600 or `seconds` up to 31536000. Automatic feed checks have a 60-second minimum. Other modes require `time` in 24-hour HH:MM. |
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

## On-demand runs

Every request is an extra execution. Your next timer, interval phase and active state stay the same. For example, an hourly schedule created at 12:00 still has its 13:00 timer after manual checks at 12:03, 12:08 and 12:22. A manual run also leaves a one-time timer intact. New feed items reported during a manual run count as seen in later checks.

Choose **Run now** beside a task, or **Run active tasks** to review a checklist of all active tasks across all pages. The checklist identifies feed hosts. Use **Clear selection** and select just the tasks you need. Confirm with **Run selected**. Tasks already waiting appear disabled. Choose **Queued** from the status filter to find and cancel waiting requests. Running work cannot be cancelled. **History** distinguishes manual runs from timers.

From the command line, choose one command below. IDs are examples. An explicit list can intentionally run paused or finished definitions. Review feed URLs and local model prompts before running. A run can make an immediate network request.

```sh
python -m afterquota tasks run 7
python -m afterquota tasks run 1 3 7
python -m afterquota tasks run --all-active
python -m afterquota tasks run 7 --queue-only
python -m afterquota tasks cancel 42
```

With the scheduler running, the CLI submits requests to that process. If the workspace is idle, the CLI runs only the requested tasks itself and waits for them in sequence. Use `--queue-only` to leave requests for the scheduler or next tick. Each receipt includes the job ID, run ID, creation flag and current status. Use the run ID with `tasks cancel` or `tasks result`. Cancelling only affects a request still waiting. A duplicate waiting request returns the original ID. A request submitted after the earlier one starts counts as a new trigger.

For frequent local tasks use a definition such as the following. For five minutes, replace `"seconds": 15` with `"minutes": 5`. The scheduler never starts two copies of the same task together. Short intervals can consume CPU, storage and power. Use longer intervals for models and respect each feed's rate limits.

```json
{"title":"Quick check","kind":"reminder","prompt":"Check the local test.","mode":"interval","seconds":15}
```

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

### Allow a client to trigger existing tasks

Existing MCP configurations have no permission to run tasks on demand. To opt in, first find the intended task IDs with `python -m afterquota tasks list`. Generate a configuration for a trusted client and review the entries before applying them.

```sh
python -m afterquota mcp --config --allow-run 3 --allow-run 7
```

That client receives an extra `run_schedule` tool accepting `{"id":3}` or `{"id":7}` in this example. It can queue extra runs only while the specified tasks are active. The client receives a receipt, never the result text. The scheduler or next tick must process the request. Keep tool confirmations enabled. Access follows the allowed ID if you edit its task. Remove the flags and restart the client to revoke access. Review any requests still waiting.

## Run without a dashboard

Choose either the continuously running service in the [operations guide](operations.md) or a periodic system timer invoking `python -m afterquota tick` in the project directory. The latter processes due timers and queued manual requests once and exits, returning the run IDs. It refuses a second owner of the workspace. For example, with a POSIX cron implementation, replace both absolute paths below and use your own user account.

```cron
* * * * * cd /absolute/path/to/afterquota-local && /absolute/path/to/python3 -m afterquota tick
```

A long run can overlap the next launch. The second process exits with a lock error. The next successful tick catches up once per overdue task. Check the actual run status in history, since a recorded run can include an error. The `recent_heartbeat` status means a poll was recorded in the last 30 seconds. With a once-per-minute timer, check the `last_tick` timestamp instead. A powered-off host cannot run or notify you.
