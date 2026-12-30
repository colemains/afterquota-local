# AfterQuota Local

Run your sixth scheduled task on a computer you control. Bring selected conversations and notes with you when you change models.

AfterQuota Local is a single-user Python app with a browser dashboard, a SQLite job queue and an optional Ollama connection. It works independently of hosted subscriptions. You can leave your existing cloud schedules in place.

| What you want to do | What runs it |
| --- | --- |
| Set a reminder or schedule a document search | Local timer and SQLite full-text search |
| Watch a release feed and report new entries | Direct HTTPS request to one RSS or Atom feed |
| Ask questions about notes or generate a recurring briefing | An installed Ollama model with optional retrieved passages |
| Move work to another computer | Reviewed JSON package of documents, task definitions and instructions |
| Use selected reference notes outside the app | Named Ollama model profile or downloadable Modelfile |

The scheduler has no subscription-based task count. Jobs share a configurable worker pool. Your hardware, available storage and uptime determine throughput. There is no hosted account login, paid API integration, session reuse or subscription change.

## Try it in two minutes

Use Python 3.11 or newer with SQLite FTS5. Standard CPython builds commonly include it. The app has no frontend build step.

**Windows.** Extract the entire folder. Double-click **Start-Windows.cmd**. The launcher offers to install the Python time zone database if missing. You can decline and use UTC. If needed, get [Python for Windows](https://www.python.org/downloads/windows/).

**macOS or Linux.** From the extracted folder, run the following command.

```sh
python3 -m afterquota
```

The dashboard opens at **http://127.0.0.1:8765/**. Open that address directly if the browser stays closed. Keep the terminal and computer running. Closing the browser stops desktop alerts, while the scheduler continues to write to Inbox. Press Ctrl+C in the terminal to stop the service.

1. Choose **Schedules → New task** and enter a name.
2. Choose **Send a reminder to Inbox**. Enter a short note, set the frequency to **Every N minutes** and enter 1. Leave **Enable after saving** checked.
3. Choose **Save task**. Use **Run now** to test immediately. Open **Inbox** to see the result and verify that the one-minute timer also fires.
4. Pause or delete the test task. Add tasks as needed. Each has a separate schedule and result history.

For a temporary workspace preloaded with seven sample tasks, stop the normal server and run `python -m afterquota --demo`. On Windows use `py -3` in place of `python` if needed. On macOS and Linux use `python3`. Demo data disappears on exit. A model you explicitly create in Ollama and any downloaded files persist.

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

The default is two workers. Example with four workers and no automatic browser launch.

```sh
python -m afterquota --workers 4 --no-open
```

On Windows, the optional PowerShell script `./scripts/start-at-login.ps1` creates one minimized shortcut for the current user. Run it only after placing the folder in a permanent location. Run `./scripts/start-at-login.ps1 -Remove` to remove the shortcut. This does not start a machine that is off or asleep. For an always-on Linux host see the [operations guide](docs/operations.md).

## Verify the software

```sh
python -m unittest discover -s tests -v
```

The offline suite covers 50 active tasks with four workers, competing claims, daylight saving changes, restarts, import selection, archive parsing, model contracts via a loopback fixture and the dashboard HTTP API. It needs no account or model. Browser and live model checks are separate. See [operations and limitations](docs/operations.md) and [security and privacy](SECURITY.md).

[MIT license](LICENSE) for the code. Model licenses and ownership of imported material remain separate. This independent project is unaffiliated with OpenAI, Anthropic or Ollama.
