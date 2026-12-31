# AfterQuota Local

**Run your sixth scheduled task without another subscription.** Create and manage schedules on a computer you control. Organize saved chats across providers and take your work with you when you switch models.

[Download the source ZIP](https://github.com/colemains/afterquota-local/archive/refs/heads/main.zip) · [Scheduler tools](docs/scheduling.md) · [Feature comparison](docs/capabilities.md) · [Test results](https://github.com/colemains/afterquota-local/actions/workflows/checks.yml)

This independent MIT project builds free alternatives to workflows limited by AI subscription tiers. Scheduling comes first. [AfterQuota](https://github.com/colemains/afterquota) is a separate project for resuming interrupted conversations when a provider becomes available again. Neither project requires the other.

AfterQuota Local is a single-user Python app with a browser dashboard, a SQLite job queue and an optional Ollama connection. It works independently of hosted subscriptions. You can leave your existing cloud schedules in place.

| What you want to do | What runs it |
| --- | --- |
| Create schedules from other tools | Command-line JSON batches or an MCP client with stdio support |
| React to a saved chat, note, document or named signal | [Local event rules](docs/scheduling.md#local-events) in the same queue |
| Organize similar chats | Your folders and a local word matcher trained only by your choices |
| Set a reminder or schedule a document search | Local timer and SQLite full-text search |
| Watch a release feed and report new entries | Direct HTTPS request to one RSS or Atom feed |
| Ask questions about notes or generate a recurring briefing | An installed Ollama model with optional retrieved passages |
| Move work to another computer | Reviewed JSON package of documents, task definitions and instructions |
| Use selected reference notes outside the app | Named Ollama model profile or downloadable Modelfile |

**There is no fixed limit on enabled schedules.** Two tasks can run simultaneously by default. Configure 1–16 workers. Other due tasks wait in the queue. Local model generation is serialized. Your hardware, available storage and uptime determine throughput. There is no hosted account login, paid API integration, session reuse or subscription change.

## Can I have more than five active at once?

Yes. One local scheduler can manage 12 active timers alongside five existing hosted tasks. You would see 12 here and five in the other app. If all 12 local tasks are due at once and you start eight workers, up to eight distinct tasks can run together. The others wait for capacity. One task never runs two copies at once. Local AI generation uses one model at a time.

| What to do on Windows | Launcher in the extracted folder | What happens |
| --- | --- | --- |
| Test the scheduler first | **Verify-Windows.cmd** | Runs eight timed searches with temporary data, prints the overlap count and exits. |
| Run your real schedules | **Start-Windows-8.cmd** | Opens the persistent dashboard with eight workers. A new workspace starts empty. |
| Use fewer resources | **Start-Windows.cmd** | Opens the same workspace with two workers. |

Run only one dashboard per workspace. On any platform, use `python -m afterquota verify` to test and `python -m afterquota --workers 8` to start. The [verification guide](docs/scheduling.md#verify-overlapping-jobs) explains exactly what is measured. Creating a task here does not add an entry to ChatGPT. Your computer must stay awake and the local scheduler must run.

## Try it in two minutes

Use Python 3.11 or newer with SQLite FTS5. Standard CPython builds commonly include it. The app has no frontend build step.

**Windows.** Extract the entire folder. Double-click **Start-Windows.cmd**. The launcher offers to install the Python time zone database if missing. You can decline and use UTC. If needed, get [Python for Windows](https://www.python.org/downloads/windows/).

**macOS or Linux.** From the extracted folder, run the following command.

```sh
python3 -m afterquota
```

The dashboard opens at **http://127.0.0.1:8765/**. Open that address directly if the browser stays closed. Keep the terminal and computer running. Closing the browser stops desktop alerts, while the scheduler continues to write to Inbox. Press Ctrl+C in the terminal to stop the service.

1. Choose **Schedules → New task** and enter a name.
2. Choose **Send a reminder to Inbox**. Enter a short note, set the frequency to **Every N minutes or seconds**, enter 1 and leave the unit on **Minutes**. Leave **Enable after saving** checked.
3. Choose **Save task**. Use **Run now** to test immediately. Open **Inbox** to see the result and verify that the one-minute timer also fires.
4. Pause or delete the test task. Add tasks as needed. Each has a separate schedule and result history.

For a temporary workspace preloaded with seven sample tasks, stop the normal server and run `python -m afterquota --demo`. On Windows use `py -3` in place of `python` if needed. On macOS and Linux use `python3`. Demo data disappears on exit. A model you explicitly create in Ollama and any downloaded files persist.

## Run a task whenever you need it

**Schedules → Run now** requests an extra run at any time. For a group, choose **Run active tasks**, review the list and choose **Run selected**. You can run the same task several times in an hour. Its regular timer stays in place. For example, if a daily briefing is due at 9 AM and you run it at 8:45, it will still run at 9 AM.

- If every worker is busy or that task is already running, the request waits in the local database. Use **Cancel queued** before it starts. Repeat clicks while a request is waiting share a single request.
- For automatic checks every 5, 10 or 15 minutes, choose **Every N minutes or seconds**. Local reminders, searches and local model prompts can repeat as often as once a second. Automatic public feed checks start at one minute. Check the source's usage policy before setting a high frequency.
- Run `python -m afterquota tasks list` to find an ID, then `python -m afterquota tasks run 7` to trigger task 7. See the [on-demand guide](docs/scheduling.md#on-demand-runs) for batch runs and opt-in AI client access.

**Existing installations.** Stop the previous scheduler, back up the private data directory, then launch this version from its extracted folder. Repoint any existing startup service to the new installation. Keep all clients on the same version. Version 0.4 updates the waiting queue on first use. Avoid opening an upgraded workspace with an older version. To roll back, restore your pre-upgrade copy.

## Create schedules from any of three entry points

| Entry point | How to start |
| --- | --- |
| Dashboard | Choose **New task** or **Duplicate**. Select once, interval, daily, weekdays, monthly or **On a local event**. Use **Preview next runs** to check your time zone. |
| Terminal or script | Run `python -m afterquota tasks preview examples/schedules.json` and then `python -m afterquota tasks add examples/schedules.json` to create seven active local tasks. |
| Compatible AI client | Run `python -m afterquota mcp --config` and add the printed entry to a local stdio MCP client. Ask it to preview and create a reminder. |

Keep a scheduler running separately from your AI client. Run `python -m afterquota status` to check the queue. The [scheduling guide](docs/scheduling.md) covers batch creation, manual triggers, a headless timer, history, privacy and client setup.

## Trigger a task on a local event

Choose **New task → Search memory**. Enter search terms such as `release checklist`. Under **Frequency**, select **On a local event → A note is added**. Save it, then add a note containing those terms under **Memory**. Open **Inbox** to see the result. Search covers your workspace. It can return older notes too.

For scripts, use **A named signal arrives** with a name such as `backup.done`. Run `python -m afterquota tasks emit backup.done` after a successful backup. All matching active rules receive a request. [Event rules](docs/scheduling.md#local-events) are local and carry no message body.

## Organize a chat collection

1. Use **Transfer** to preview and import [five synthetic conversations](examples/folders.json). Choose **Select all** and **Import selected**. You can also choose **Save chat** in **Ask** to save a conversation locally.
2. Open **Chat folders** and create two folders named **Space** and **Baking**. Move *Saturn telescope alignment* into Space and *Bread baking* into Baking.
3. Choose **Organize existing chats**. Two similar chats should be filed. *Train tickets* should stay in **Unfiled**. Open **Auto-filed** to see the closest example for each match. Use **Confirm** to teach the matcher, **Undo** to keep a chat unfiled or choose another folder to correct it.
4. Turn on **Automatically file new imports and saved chats** to apply the same process each time you add chats. This setting starts off. Run the manual organizer again after adding new examples to revisit uncertain chats.

The matcher runs locally without a model. It uses words in the title and your messages. Reworded topics may be missed. These folders organize saved copies on this machine. They do not change the sidebar in a hosted app or restrict what local search can retrieve. [How matching works](docs/operations.md#chat-folders).

## Move a workspace

Start with [the small example package](examples/start.aqlocal.json) before using personal data.

1. Under **Transfer**, choose the file, then **Preview import**. Inspect each document or task. Select the entries you want. Replacing instructions requires a separate checkbox.
2. Choose **Import selected**. Open **Ask** and search for `Atlas`. You should find a restore drill on a spare laptop. This step works without an AI model.
3. Go to **Schedules**. Imported tasks start paused. Check each prompt, feed URL, time zone and model before resuming. **Run now** executes a task even while paused.
4. Under **Transfer**, choose which categories to export. Keep your private JSON outside this repository and out of shared folders. Load the package the same way on the destination computer.

For your chats, request your own [ChatGPT data export](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data) or [Claude data export](https://support.claude.com/en/articles/9450526-export-your-claude-data). Select the ZIP or conversation JSON locally. Common ChatGPT message trees, Claude chat_messages, generic role/content lists, UTF-8 Markdown, text and CSV are supported. Only your visible text is selected by default. Assistant replies require an opt-in for chat imports. Review every selection. A restored AfterQuota package contains documents as saved.

Account exports do not provide the proprietary model weights. AfterQuota transfers your material and recreates selected workflows around another model. It cannot duplicate ChatGPT or Claude, unlock their hosted features, reproduce private training or inherit access to their web search, agents or connectors. Recreate provider-specific schedules in the local editor.

## Build your own local profile

Install [Ollama](https://ollama.com/download) separately. For local-only use, configure [Ollama's cloud setting](https://docs.ollama.com/faq) with `OLLAMA_NO_CLOUD=1` in its server environment and restart Ollama. Then download an appropriate model. The [Qwen3 4B example](https://ollama.com/library/qwen3:4b) is about 2.5 GB to download and needs additional memory to run. Each model has its own license.

```sh
ollama pull qwen3:4b
python scripts/check_ollama.py qwen3:4b
```

The live check creates a temporary scheduled job and asks the model for a synthetic reference number. It checks the answer before the appended citations. It requires a working local server and never pulls a model itself.

- **Memory** saves instructions. Review anything that may become an instruction.
- **Models → Refresh** lists installed models. Choose a base and a new name. Optionally pin short notes. Choose **Create in Ollama** to build the named profile or **Download Modelfile** to review it first.
- **Ask** offers local model generation and keyword search. With memory enabled, up to five matching passages are selected. In the app, current workspace instructions take precedence. A standalone Ollama profile uses instructions saved at creation.
- **Schedules → Run a local AI prompt** uses that model on a timer. A feed URL makes the run conditional on new items. A model alone has no live web access.

A Modelfile configures the base model through its system prompt and parameters. It does not train new weights. Pinned notes are copied into the profile and remain there if you delete the original. Keep large collections in searchable memory. Use the smaller profile for stable, reviewed facts.

To reproduce the example outside the dashboard, choose a fresh output directory or filename. Use a new model name in Ollama.

```sh
python -m afterquota compile examples/start.aqlocal.json Modelfile --include-documents
ollama create atlas-local -f Modelfile
ollama run atlas-local "What is the first step in the Atlas pilot?"
```

## Keep it running

To start eight workers without opening the browser, run the following command.

```sh
python -m afterquota --workers 8 --no-open
```

On Windows, the optional PowerShell command `./scripts/start-at-login.ps1 -Workers 8` creates one minimized shortcut for the current user. Run it only after placing the folder in a permanent location. Run `./scripts/start-at-login.ps1 -Remove` to remove the shortcut. This does not start a machine that is off or asleep. For macOS and Linux, preview a startup service with `python3 scripts/login_service.py --workers 8`. See the [operations guide](docs/operations.md) to install, verify or remove it.

## Verify the software

```sh
python -m unittest discover -s tests -v
```

The offline suite checks 8 and 16 overlapping scheduled searches, 250 schedules due together with four workers, local event rules, competing claims, daylight saving changes, restarts, real CLI and MCP subprocesses, chat filing and correction, import selection, archive parsing, simulated model responses and the dashboard HTTP API. It needs no account or model. Browser and live model checks are separate. See [operations and limitations](docs/operations.md) and [security and privacy](SECURITY.md).

[MIT license](LICENSE) for the code. Model licenses and ownership of imported material remain separate. This independent project is unaffiliated with OpenAI, Anthropic or Ollama.
