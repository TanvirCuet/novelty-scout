---
description: Download the open-access PDFs of the top-ranked papers in a novelty-scout project
argument-hint: <project> [--top 40] [--min-tier Q2]
---
```bash
"${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" download $ARGUMENTS
```
Report how many PDFs and full texts were saved and the folder. Then list the top papers from to_download.md with their links: open-access ones to save in the browser, paywalled ones for the university library. Remind the user to save what they download into <project>/inbox/ and run /scout-import.
