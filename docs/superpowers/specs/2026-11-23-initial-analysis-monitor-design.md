# Monitor initial modernization analysis

The user approved starting the monitored workflow before initial analysis, keeping the analyze, plan and migrate nodes. Analyze must stream dependency and SonarQube status into its node and history before collection returns. Planning and initial failures must also be visible.

Use the existing graph from startup. Allocate a destination ID first; the first analyze visit collects evidence, and the first plan visit resolves and saves the destination under that ID. Then enter the existing verified execution loop. Preserve the existing fresh analysis after destination planning, drift checks, saved-plan resume, ownership locks and child correlation. The plan node gains a route back to analyze; node identities do not change.

Alternatives considered: adding a bootstrap node violates the requested node set; wrapping CLI work in synthetic events duplicates graph ownership. The approved existing-node approach keeps one journal and topology throughout.

Standalone plan commands remain unchanged. No application migration or provider calls are needed to test this monitoring change. Failures before a destination exists remain discoverable as failed/cancelled runs; retrying a new request creates a new ID. Once a destination is saved, the existing resume option applies.
