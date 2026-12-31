# Free alternatives to subscription features

Snapshot reviewed December 30, 2026. Provider policies, regions and account eligibility change. Follow each source before relying on a limit. This project measures an alternative by the work someone can finish without buying a higher tier.

## Current coverage

| Workflow | What providers document | What you can do here | What stays separate |
| --- | --- | --- | --- |
| Extra scheduled work | [ChatGPT Tasks](https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt) lists 3 active tasks on Free and Go, 5 on Plus, 10 on Business and Edu, 15 on Pro and Enterprise. | Create as many independent schedules as the host can support. Run `python -m afterquota verify` for eight overlapping jobs. The tests also exercise 250 timers due together. | Each hosted account keeps its own limits. Hosted tools, app connections and background compute remain with the provider. |
| More frequent updates | [ChatGPT Tasks](https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt) lists hourly repetition on eligible paid plans. Event triggers have separate rules. | Request an extra run whenever needed, queue several active tasks together, or configure local intervals in seconds or minutes. | Requires an available host. Public feeds have a one-minute minimum for automatic checks. Tasks that take longer than their interval run serially. |
| Acting on changes | [ChatGPT Tasks](https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt) supports selected app events in eligible workspaces. | Trigger a saved local action on new memory, saved chats or a named signal from a script. | No subscription to hosted app events or incoming public webhooks. Repeated changes share a waiting run. |
| Recurring reports | [Claude Cowork](https://support.claude.com/en/articles/13854387-schedule-recurring-tasks-in-claude-cowork) lists scheduling on paid plans. | Schedule a local model briefing with local memory or a public feed. Use reminders or search without any model. | No authenticated browser research, SaaS connectors or external actions. |
| Larger schedule collections | [Gemini schedules](https://support.google.com/gemini/answer/17094710?hl=en) list 10 active schedules without a subscription or on AI Plus and 50 on AI Pro or Ultra. | Use the dashboard, command line or an MCP client with one queue. Keep the same tasks when you switch clients. | No hosted event triggers or access to your provider inbox. |
| Organizing chats | [ChatGPT Projects](https://help.openai.com/en/articles/10169521-projects-in-chatgpt) provides organization with account and workspace conditions. [Claude Projects](https://support.claude.com/en/articles/9519177-how-can-i-create-and-manage-projects) lists up to five projects for free users. | Create local folders. Confirm examples from different chat sources. Automatically file close matches and correct mistakes. | Native projects and their sharing, permissions and separate context remain independent. Folders here are labels within one searchable workspace. |
| Keeping work when switching models | [ChatGPT exports](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data) and [Claude exports](https://support.claude.com/en/articles/9450526-export-your-claude-data) provide account data. ChatGPT's task guide excludes scheduled tasks from these exports. | Bring selected chats, notes and instructions to a local model. Move local schedules to another host via a reviewed JSON package. | Recreate hosted schedules manually. An export cannot transfer proprietary weights, hidden tools or a model's learned abilities. |

The published ChatGPT guide specifies counts and timing rules. It gives no explanation for the exact five-task threshold. Hosted tasks can consume compute without the user being online. Budgeting capacity is a plausible explanation, and the precise pricing decision is unknown.

## What to evaluate next

| Priority | User outcome | Evidence needed before calling it ready |
| --- | --- | --- |
| 1 | Reliable results while away from the computer | An opt-in private notification channel, delivery receipts, retry limits and a replay test that prevents duplicate sends. |
| 2 | Useful research beyond a single feed | Reproducible multi-source collection with citations, deduplication, explicit source permissions, rate limits and visible gaps when sources fail. |
| 3 | Better chat sorting when titles use different vocabulary | Compare a local semantic matcher to the existing word matcher on labeled synthetic examples. Measure wrong moves, abstentions and speed on CPU. |
| 4 | Independent project context | Demonstrate that retrieval in one project cannot surface another project's private text. Verify import, backup and deletion. |

For proposals, start with a dated link to the plan or feature, identify which part actually requires payment, describe the smallest useful workflow and estimate compute and storage. Include a no-subscription test with synthetic data, a failure case and a way to remove the feature and its data. Distinguish a feature already available free from a higher paid allowance. Do not post account exports, tokens, prompts or screenshots with private details.
