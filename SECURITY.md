# Security and privacy

Use one trusted computer and one OS account. The dashboard binds to 127.0.0.1. Host, origin and session header checks limit cross-site requests. Any local process able to fetch the home page can obtain the session token. It is not a multi-user authentication system. Avoid untrusted shared machines, reverse proxies and port exposure.

The database, downloads, model profiles and backups contain plaintext. Keep them outside the public repository. Use encrypted storage. Deleting database rows is not forensic erasure. Discarding a preview or waiting 15 minutes removes the server's preview reference. Close or refresh the tab to clear displayed text. Restored schedules are paused. Review feed URLs and model names before use. A manual run can make a network request immediately.

Only user-configured feed jobs retrieve public network data directly. A feed host sees requests and any query string. Never include credentials. Ollama connections go to loopback port 11434. Use a trusted local installation with cloud features disabled. Cloud-tag and remote metadata checks are an extra precaution. Browser extensions, other programs, the model server and model downloads are outside this application's trust boundary.

Treat imported text, model instructions and feeds as untrusted content. Prompt injection can affect answers. Verify results before using them. No task can execute a shell command or authorize an external action. Use only data you have permission to process. To report a problem, contact the maintainer privately or use GitHub private vulnerability reporting if available. Never attach a real export or database to a public issue.

## Scheduling tools and folders

Use the stdio MCP adapter only with trusted clients and retain per-call approval. Clients can create persistent reminders, submit paused definitions and see aggregate status. An exact repeated submission returns existing task metadata. A hosted client may transmit your tool inputs to its provider. The adapter exposes no tool to read chat contents or task outputs. The reviewed local CLI can print both. Keep its output, generated configuration and service files private.

Saving an Ask chat or importing a conversation places it in searchable Memory. Folder assignments do not isolate chat content from search or local model retrieval. Similarity scores can be wrong. Confirm examples carefully. Folder names can be sensitive and are included in CLI exports and the dashboard's default export selection. Uncheck folder names or documents before sharing. Example assignments and automatic filing settings stay local.

**Manual triggers.** The optional MCP `--allow-run ID` flag authorizes that client to trigger an active task repeatedly, including any configured feed or model work. Permission follows that task ID through edits. Only grant it for reviewed tasks, keep per-call confirmations enabled and restart the client without the flag to revoke it. Removing a permission leaves existing requests in the queue. Review waiting requests in Schedules. For rapid repetition, consider power usage, network policies and notification volume.

**Local events.** A local process with access to the workspace can submit signals. Topic names are labels, never authentication. The app accepts no signal payload or inbound public webhook. Imported data can activate existing event rules and affect later retrieval. Pause those rules before importing unfamiliar material. New rules from MCP or a restored package require review and activation. Events cannot trigger public feed checks. Keep the local model server configured for local inference.
