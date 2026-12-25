---
description: Check the novelty-scout setup (Python, optional API keys, SCImago journal ranks, source APIs) and explain what to improve
---
```bash
"${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" doctor
```
Explain each "--" line in plain words and in order of how much it helps: SCImago file (exact quartiles), OpenAlex key, pypdf, Semantic Scholar key, Unpaywall email. Keys are optional. Never ask the user to paste a key into the chat. To add keys, run `"${CLAUDE_PLUGIN_ROOT}/bin/novelty-scout" settings --open`: it opens a private settings file in their text editor, where they paste each value after the = sign and save. No restart is needed.
