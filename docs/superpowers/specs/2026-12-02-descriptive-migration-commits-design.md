# Descriptive migration commits

Make full-mode history distinguish upgrades using the saved step's target version and
component. Render Spring Boot upgrades and framework preparation with the Boot target;
render Boot family overrides with the exact property and version; render dependency,
parent, plugin, and MySQL relocation targets with their coordinates and version.
Preserve existing subjects for steps without these details. Include the recipe,
rationale and sorted options in the body so generic preparation steps retain context.

Use a deterministic formatter at the Git checkpoint boundary. Compared with changing
progress labels globally, this keeps scope to commit messages. An LLM diff summary
would add latency and variability unnecessarily. Values describe the executed plan;
do not invent previous versions or imply every conditional recipe changed a file.
No history rewriting, schema changes, new dependencies, or running-process changes.
