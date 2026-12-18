# Repair Review

An optional Review node runs once per verified migration step when an accepted
repair matches the selected trigger. Off is the default. The other modes are
AI, deterministic, and both. Both means either kind can trigger the node.

The reviewer sees the combined diff since the first accepted repair began, the
recipe and verification evidence, and the final workspace. The initial review
agent is an explicitly configured Codex installation launched in a fresh
read-only session. It has its own timeout and can review changes from any repair
backend. Review results are advisory. An unavailable reviewer and a successful
review with zero findings have distinct outcomes. Neither starts another repair.

The monitor shows the agent, repair kinds, and findings or unavailable reason in
the existing detail panel when the user selects Review.
