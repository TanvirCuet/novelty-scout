---
description: Send a novelty-scout project's papers into a Zotero collection (metadata and links; dry run first)
argument-hint: <project> [--collection NAME] [--top N]
---
1. Dry run first:
```bash
"${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" zotero $ARGUMENTS
```
2. Show the user how many papers would go to which collection, and ask them to confirm. This writes to their Zotero account.
3. Only after a clear yes from the user, run the same command with `--yes` added.

If it reports missing settings, run `"${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" settings --open` and have the user paste ZOTERO_API_KEY (created at https://www.zotero.org/settings/keys with write access) and ZOTERO_USER_ID (the numeric ID on that page) into the file that opens. Never ask the user to paste the key into the chat. PDFs are not uploaded; Zotero gets the metadata, abstract and links.
