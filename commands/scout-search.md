---
description: Search, snowball and rank papers for an existing novelty-scout project (no screening or downloads)
argument-hint: <project> [--max 1000] [--sources openalex,s2,arxiv,europepmc]
---
```bash
"${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" harvest $ARGUMENTS && "${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" snowball $(echo $ARGUMENTS | cut -d' ' -f1) && "${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" rank $(echo $ARGUMENTS | cut -d' ' -f1) --show 15
```
Summarise: matches per source, how many the snowball added, papers per tier, and the top 15. If there is no project yet, use /scout instead.
