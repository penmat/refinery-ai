# Descriptive migration labels

Use the same component/version descriptions in UI history, planned migration lists,
current-step summaries, and progress messages as in commit subjects. Carry complete
RecipeRecommendation values to a shared deterministic label formatter. Preserve the
string-only display-name API and legacy labels when no options are recorded.

Extract the subject logic into a shared labels module rather than duplicating it in
React or parsing commit messages. Continue persisting the existing name fields, so
no journal schema or frontend protocol changes are required. Existing journals keep
the labels originally recorded; do not guess missing historical versions.

Allow graph history labels to wrap so the newly added version remains visible in
narrow cards. Rebuild the packaged frontend and validate an isolated fixture in a
browser. Keep existing checkout and running processes untouched.
