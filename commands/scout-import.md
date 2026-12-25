---
description: Import PDFs you downloaded yourself (saved in <project>/inbox/ under any name) into a novelty-scout library
argument-hint: <project>
---
```bash
"${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" import $ARGUMENTS
```
Tell the user how many PDFs were matched (and how: file name, DOI or title), which new papers were added, and which files are still unmatched in inbox/ (suggest renaming them with the DOI). Then give the updated status counts from papers.csv.
