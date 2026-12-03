# Open completion findings from the monitor

Add View findings beside review outcomes and in step details. Opening it reveals an
in-page report with remaining findings, severity, rule, source location, reason,
limitations and unresolved objectives. Report loading, missing historical reports,
errors and empty results are explicit. Do not imply an unavailable report is clean.

Persist the actual ModernizationRunResult separately from journals, per run and
execution generation. This avoids bloating event lines and preserves previous results
on resume. A confined same-origin read-only API serves the selected run/generation;
no arbitrary paths, external Sonar service, fresh scans or mutations are involved.
Include terminal node results, final run results, and blocked destinations.

An embedded event payload would exceed journal limits on large projects. Linking to
a temporary Sonar server would break after teardown. Use a durable local report.
Existing journals remain compatible but cannot recover final details never recorded.
Keep the original checkout and running processes untouched.
