# Contributing

Thanks for helping. Useful contributions, roughly in order of value:

1. **Conference tiers for your field**: edit `novelty_scout/data/conferences.json` (acronym, full names
   as they appear in proceedings titles, tier A or B) and say in the pull request where the tier comes
   from (CORE, your field's consensus...).
2. **Bug reports with a topic that misbehaves**: the `plan.json` and the command you ran.
3. **New sources**: an adapter in `novelty_scout/sources.py` that returns `blank(...)` records, plus a test.

Rules: standard library only in the core (optional extras are fine); tests must pass on Windows, macOS
and Linux (`python -m unittest discover -s tests`); never add code that gets around paywalls, logins or
bot protection.
