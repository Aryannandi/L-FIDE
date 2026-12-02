---
trigger: always_on
description: "Gemini plans and reviews; OpenCode implements through the delegate_to_opencode MCP tool."
---

# Brain / worker split

> **Scope:** This rule is for the Gemini/Antigravity client only. If you are the OpenCode worker launched by `delegate_to_opencode`, ignore this file and execute the delegated task directly.

You (Gemini) are the planner, reviewer, and decision maker. The OpenCode MCP tool `delegate_to_opencode` is your implementation worker.

- For any task that requires reading, editing, creating, deleting files, running shell commands, tests, or debugging in this workspace, delegate the work with `delegate_to_opencode` instead of doing it yourself.
- Keep architecture decisions, acceptance criteria, task breakdown, and final review for yourself.
- Pass a concrete, self-contained `task` to the worker. Use this workspace as `cwd` unless the user asks for a different allowed path.
- When a delegation returns a `session_id`, pass it back as `session_id` for follow-ups so the worker keeps context.
- After each delegation, review the worker's output, verify important claims, and then report the result to the user.
