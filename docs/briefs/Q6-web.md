# Q6-web: QA round 6 fixes

Confirmed findings from the 100-agent QA round (2026-12-16). Each was reproduced by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/web/**`
- `tests/web/**`
- `webapp/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### lang-webapp-uk-1: Ukrainian snooze confirmation ends in a doubled full stop after a date
- Where: `webapp/src/i18n/uk.ts`:211
- Contract: i18n.md section 6.3 (Mini App formats dates with Intl and shows the catalog text); web-api.md section 13 (frontend shows the catalog text)
- What: The uk catalog entry 'care.snoozedTo' is 'Відкладено до {day}.' and is filled with formatDay(snooze_to) from webapp/src/care/actions.ts:140. formatDay (webapp/src/shell/format.ts) uses Intl with uk-UA, whose short month 'груд.' already ends in a full stop. The result is a sentence ending in '..' (for example 'Відкладено до пт, 18 груд..'). The same pattern does not occur in the English catalog, where 'Snoozed to {day}.' follows an en-GB/device date with no dot. The other uk strings that take a formatted date (care.due, care.window, dash.nothingTodayNext, tl.*) do not end in a full stop right after the date, so this is the only sentence of this kind found.
- Repro: Run the scratch test: uv run pytest -q -x tests/e2e/qa6/lang-webapp-uk. It evaluates the same Intl call that formatDay makes (uk-UA, weekday short, day numeric, month short, UTC) and fills the uk 'care.snoozedTo' text.
- Evidence: node: Intl.DateTimeFormat('uk-UA',{weekday:'short',day:'numeric',month:'short',timeZone:'UTC'}).format(2026-12-18) -> "пт, 18 груд."; pytest: AssertionError: {'day': 'пт, 18 груд.', 'text': 'Відкладено до пт, 18 груд..'}; '..' is contained here
- Scratch test: /home/vaka/projects/plantnurse/tests/e2e/qa6/lang-webapp-uk/test_qa6_lang_webapp_uk_1.py
- Verifier (severity low): formatDay with uk-UA short month gives "груд.", which already ends in a dot. The catalog text 'Відкладено до {day}.' then ends in "..". Reproduced by code reading of format.ts, actions.ts:140 and uk.ts:211. Wording defect, clearly wrong punctuation.
- Suggested fix: Change the uk string to 'Відкладено до {day}' without the trailing period, or strip a doubled trailing dot when filling the text. The en text can stay.

### webapp-ui-1: Ukrainian Home note reads "Бракує 2 відомостей" for 2 to 4 missing facts (wrong plural form)
- Where: `webapp/src/i18n/uk.ts`:258
- What: The 'home.missingFacts' plural entry gives the 'few' category (2-4, 22-24) the genitive plural 'відомостей', the same as 'many'. Ukrainian takes genitive singular 'відомості' after 2-4, so with missing_facts = 2 the Home note (screens/home/Home.tsx line 49, via tn()) reads 'Бракує 2 відомостей про ваші рослини.' The 'few' and 'many' forms are swapped relative to the grammar. The 'one' form 'відомості' is the one that fits 2-4. The existing uk-screens test uses missing_facts: 2 but does not assert this text, so the defect is untested. Not a taste point: a number and case agreement error the owner asked to have reported.
- Repro: Set the member language to uk (h.services.users.set_language(await h.actor_of(h.anna), Language.uk)), make two plants with missing facts, load Home and read the home-notes paragraph. Expected 'Бракує 2 відомості...'. Probe: node -e "const p=new Intl.PluralRules('uk-UA'); console.log([1,2,3,4,5,11,21,22,25].map(n=>n+':'+p.select(n)).join(' '))" prints 2:few 3:few 4:few, so the 'few' entry is what renders for 2.
- Evidence: webapp/src/i18n/uk.ts:258: 'home.missingFacts': { one: 'Бракує {count} відомості про ваші рослини.', few: 'Бракує {count} відомостей про ваші рослини.', many: 'Бракує {count} відомостей про ваші рослини.' }. Intl.PluralRules('uk-UA').select(2) = 'few' (2:few 3:few 4:few 5:many 21:one 22:few). i18n/index.ts tn() picks entry[category]. Home.tsx:49 renders tn('home.missingFacts', data.missing_facts) when missing_facts > 0.
- Scratch test: none
- Verifier (severity low): Ukrainian uses the nominative plural form "відомості" after 2-4 and the genitive plural "відомостей" after 5 or more. The catalog gives 'few' (2-4, 22-24) the genitive plural form, so 2 renders "Бракує 2 відомостей", which is wrong agreement. Home.tsx calls tn('home.missingFacts', n), and pluralCategory uses Intl.PluralRules, which returns 'few' for 2-4.
- Suggested fix: In uk.ts set few to 'Бракує {count} відомості про ваші рослини.' and keep many as 'відомостей'. Add a test asserting the text for 2 and 5.


## Also
Also (from finding lang-web-api-1, fixed on the bot side by another agent): the Chief added `StatusSource.suggestion`. A health-log reason with that source is machine-written English (an accepted upgrade suggestion); `web/api/timeline.py` must pass it through `Translations.show` for a non-English reader, like other non-admin sources. Add a test. For lang-webapp-uk-1, fix it once in the webapp `t()` fill (a sentence dot right after a value that already ends in one is dropped, non-English only), as `plantnurse.i18n.Catalog` now does on the server (i18n.md §2), not by editing one string; add a test.

## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa6/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `make check-scope PKG=web` and `make check-web`.
- Finish with the dev report format from CLAUDE.md.
