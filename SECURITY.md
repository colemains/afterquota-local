# Security and privacy

Use one trusted computer and one OS account. The dashboard binds to 127.0.0.1. Host, origin and session header checks limit cross-site requests. Any local process able to fetch the home page can obtain the session token. It is not a multi-user authentication system. Avoid untrusted shared machines, reverse proxies and port exposure.

The database, downloads, model profiles and backups contain plaintext. Keep them outside the public repository. Use encrypted storage. Deleting database rows is not forensic erasure. Discarding a preview or waiting 15 minutes removes the server's preview reference. Close or refresh the tab to clear displayed text. Restored schedules are paused. Review feed URLs and model names before use. A manual run can make a network request immediately.

Only user-configured feed jobs retrieve public network data directly. A feed host sees requests and any query string. Never include credentials. Ollama connections go to loopback port 11434. Use a trusted local installation with cloud features disabled. Cloud-tag and remote metadata checks are an extra precaution. Browser extensions, other programs, the model server and model downloads are outside this application's trust boundary.

Treat imported text, model instructions and feeds as untrusted content. Prompt injection can affect answers. Verify results before using them. No task can execute a shell command or authorize an external action. Use only data you have permission to process. To report a problem, contact the maintainer privately or use GitHub private vulnerability reporting if available. Never attach a real export or database to a public issue.
