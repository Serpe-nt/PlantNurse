# Q5-ai: QA round 5 fixes

Track: ai. Every finding below was confirmed by an independent verifier (QA round 5, 2026-12-16). Fix each at its root, in the narrowest responsible place.

## You own
- `src/plantnurse/ai/**`
- `tests/ai/**`

## Read
`CLAUDE.md`, and the contracts each finding names (docs/contracts/). Contract lines marked "(QA round 5, 2026-12-16)" are new rulings for this round.

## Do
1. For each finding: reproduce it, fix it, and add a permanent regression test in your own tests folder that fails before the fix. A scratch test named below may be copied and adapted; the scratch folder `tests/e2e/qa5/` is deleted after this round, so nothing may import from it.
2. If you think a finding is wrong or its suggested fix breaks a contract, do not fix it: say so under Deviations, with the contract line.
3. Other agents fix other packages at the same time in this tree. Touch nothing outside your owned paths, and run only your package's checks.

## Acceptance
- Every finding below: fixed with a regression test, or argued under Deviations.
- `make check-scope PKG=ai` passes.

## Findings
### html-escape-1 (low): Chat sanitiser leaks a '>' inside a non-href attribute of a model link into the visible text

File: src/plantnurse/ai/html.py:15 · Contract: docs/contracts/ai-routes.md Chat rule 6 (Telegram HTML subset for chat answers; sanitise keeps only the href of a) 

What happens: _TAG (line 15) is `<(/?)([A-Za-z][A-Za-z0-9-]*)((?:\s[^<>]*)?)/?>`, so an attribute value containing '>' makes the tag fail to match. The tag is then escaped as text, and the leftover attribute text ends up in the visible message. The href is kept, but the rest of the attribute is printed as visible characters, e.g. b"&gt;x. Only reachable when the model writes a '>' inside an attribute of an a tag, so it is unlikely in practice.

Repro: uv run pytest -q -x tests/e2e/qa5/html-escape/test_qa5_html_escape_3.py (sanitise('<a href="https://x.com/" title="a>b">x</a>') then plain_text)

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/html-escape/test_qa5_html_escape_3.py

Finder's evidence: E   AssertionError: '<a href="https://x.com/">b"&gt;x</a>'  E   assert 'b"&gt;x' == 'x'

Verifier: _TAG forbids '>' inside the attribute part, so an a tag with title="a>b" is escaped as text and part of the attribute leaks into the visible answer. Output stays safe HTML, but it breaks the 'keep only href' rule. Very unlikely model output.

Verifier's evidence: Regex in ai/html.py: <(/?)([A-Za-z][A-Za-z0-9-]*)((?:\s[^<>]*)?)/?>. Read from code; I did not run the cited test.

Suggested fix: Let the attribute part match quoted values: ((?:\s(?:[^<>"']|"[^"]*"|'[^']*')*)?), so quoted '>' stays inside the tag and is stripped with it.

### ai-cyrillic-1 (high): a species name typed in Cyrillic fails
File: src/plantnurse/ai/species.py:60. Found by the language survey, not by a finder, and not yet reproduced; reproduce it first.
The species name is folded to ASCII through NFKD, so "Монстера" becomes empty and raises ValidationFailed. Any member who types a plant name in Ukrainian or Russian gets a refusal today, before any translation work.
Fix: keep letters of every script (casefold and trim, collapse spaces), and refuse only a name that is empty after trimming. Keep the cache key and dossier text stable for names that are already ASCII, so no stored profile changes its key. Test with a Cyrillic name, an accented Latin name, and an ASCII name whose key must not change.
