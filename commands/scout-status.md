---
description: Show the state of a novelty-scout project (papers per stage and tier, screening, PDFs), or list all projects
argument-hint: [project]
---
```bash
if [ -n "$ARGUMENTS" ]; then "${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" status $ARGUMENTS; else "${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" list; fi
```
