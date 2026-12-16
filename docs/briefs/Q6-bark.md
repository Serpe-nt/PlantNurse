# Q6-bark: a bark plant's check never says soil

QA round 6 finding lang-readings-uk-1 (low). A bark plant's check occurrence has TaskKind.check. Its wording names the soil in every surface. The bot (bot/ui/copy.py) now passes the plant's growing medium: bark gives "Check the bark" / "Перевірити кору"; soil and unknown media keep "Check the soil" / "Перевірити ґрунт". Do the same in your package's texts named below, so every surface agrees.

## Rules
- English for soil and unknown media stays byte-identical. Bark gets "the bark" where the text now says "the soil"; Ukrainian uses "кору" (accusative) or the right case for the sentence; the apostrophe is ʼ (i18n.md §7).
- The medium comes from data you already read (the plant or the decision input); never guess it. Unknown medium keeps the soil wording.
- Add a test per text: bark in en and uk, and soil unchanged.
- Run your package's scoped check. Finish with the dev report format from CLAUDE.md.
