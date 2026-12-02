# Task briefs

One brief per dev task. Tasks are grouped into tracks; each track has its own Lead, worktree and branch (`PLAN.md` section 13). A dev reads `CLAUDE.md`, its brief, and the contracts the brief names. Briefs are self-contained: none sends a dev to `PLAN.md`.

Tasks with the same order number in one track run together, on separate files.

## Foundation (Chief Lead, on `main`)

| Order | Task | Agent | Brief |
|---|---|---|---|
| 1 | T01 Foundations | dev-core | [T01-skeleton.md](T01-skeleton.md) |
| 2 | T02 Schema, migrations, domain types | dev-core | [T02-schema.md](T02-schema.md) |
| 3 | T02c Domain protocols II: light and weather, render, art | dev-sun | [T02c-domain-protocols-light.md](T02c-domain-protocols-light.md) |
| 4 | T02b Domain protocols I: services, engine, events, nudges, care advisor | dev-core | [T02b-domain-protocols-core.md](T02b-domain-protocols-core.md) |
| 5 | T02d Domain protocols III: AI routes, bot framework | dev-ai | [T02d-domain-protocols-ai-bot.md](T02d-domain-protocols-ai-bot.md) |
| 6 | T03 Fakes and conformance suites I | dev-core | [T03-fakes-conformance.md](T03-fakes-conformance.md) |
| 6 | T04 Fakes and conformance suites II | dev-core | [T04-fakes-conformance-2.md](T04-fakes-conformance-2.md) |

## Track: core

| Order | Task | Agent | Brief |
|---|---|---|---|
| 1 | T10 Services I: people, inventory, photos | dev-core | [T10-services.md](T10-services.md) |
| 2 | T14 Services II: care, readings, tasks | dev-core | [T14-services-care-tasks.md](T14-services-care-tasks.md) |
| 3 | T30 Evaluation engine | dev-core | [T30-decision-engine.md](T30-decision-engine.md) |
| 4 | T35 Care windows and occurrences | dev-core | [T35-care-windows-planning.md](T35-care-windows-planning.md) |
| 5 | T37 Nudge planning | dev-core | [T37-nudge-planning.md](T37-nudge-planning.md) |
| 5 | T34 Plant-health rules | dev-core | [T34-plant-health-rules.md](T34-plant-health-rules.md) |

## Track: light

| Order | Task | Agent | Brief |
|---|---|---|---|
| 1 | T11 Light geometry | dev-sun | [T11-light-engine.md](T11-light-engine.md) |
| 2 | T15 Light integration | dev-sun | [T15-light-integration.md](T15-light-integration.md) |
| 2 | T20 Weather | dev-sun | [T20-weather-light-pipeline.md](T20-weather-light-pipeline.md) |
| 3 | T27 Light pipeline | dev-sun | [T27-light-pipeline.md](T27-light-pipeline.md) |
| 4 | T32 Image renderers | dev-sun | [T32-visuals.md](T32-visuals.md) |
| 4 | T43 Generated art | dev-sun | [T43-generated-art.md](T43-generated-art.md) |

## Track: ai

| Order | Task | Agent | Brief |
|---|---|---|---|
| 1 | T12 AI gateway, cache policy, ledger | dev-ai | [T12-ai-gateway.md](T12-ai-gateway.md) |
| 2 | T21 Intelligence I: identification, species knowledge | dev-ai | [T21-intelligence-photos-species.md](T21-intelligence-photos-species.md) |
| 3 | T25 Intelligence II: diagnosis, rescue, dossier | dev-ai | [T25-intelligence-diagnosis-dossier.md](T25-intelligence-diagnosis-dossier.md) |
| 4 | T31 Chat | dev-ai | [T31-intelligence-chat-decisions.md](T31-intelligence-chat-decisions.md) |
| 4 | T36 Decisions and reviews | dev-ai | [T36-decisions-reviews.md](T36-decisions-reviews.md) |
| 5 | T51 AI hardening and reference set | dev-ai | [T51-ai-hardening.md](T51-ai-hardening.md) |

## Track: bot

| Order | Task | Agent | Brief |
|---|---|---|---|
| 1 | T13 Bot framework and core screens | dev-bot | [T13-bot-ui-framework.md](T13-bot-ui-framework.md) |
| 2 | T22 Bot flows I: onboarding, members, settings | dev-bot | [T22-bot-flows.md](T22-bot-flows.md) |
| 2 | T26 Bot flows II: plants | dev-bot | [T26-plant-flows.md](T26-plant-flows.md) |
| 3 | T40 Nudge delivery and care messages | dev-bot | [T40-nudges-chat-ui.md](T40-nudges-chat-ui.md) |
| 3 | T44 Plant chat | dev-bot | [T44-plant-chat.md](T44-plant-chat.md) |
| 4 | T50 Interface polish, stats, help | dev-bot | [T50-ui-polish.md](T50-ui-polish.md) |

## Track: web-ops

| Order | Task | Agent | Brief |
|---|---|---|---|
| 1 | T23 Mini App backend and shell | dev-web | [T23-miniapp-foundation.md](T23-miniapp-foundation.md) |
| 2 | T24 Mini App room editor | dev-web | [T24-room-editor.md](T24-room-editor.md) |
| 3 | T33 Mini App screens II | dev-web | [T33-miniapp-screens.md](T33-miniapp-screens.md) |
| alongside | T41 Deployment package | dev-ops | [T41-deploy.md](T41-deploy.md) |

## Integration (Chief Lead, on `main`)

| Order | Task | Agent | Brief |
|---|---|---|---|
| 1 | T42 End-to-end harness and first integration test | dev-core | [T42-e2e-acceptance.md](T42-e2e-acceptance.md) |
| 2 | T52 End-to-end suite I: care and nudges | dev-core | [T52-e2e-suite.md](T52-e2e-suite.md) |
| 2 | T53 End-to-end suite II, demo data, acceptance | dev-core | [T53-e2e-suite-2.md](T53-e2e-suite-2.md) |

## Brief format

Header line: `Track · Agent · Order · Needs merged · Builds against fakes of`.

Sections, always in this order: **Goal**, **You own**, **Read first**, **Build**, **Acceptance criteria**, **Out of scope**.

- "You own" is a hard boundary and names files or folders exactly.
- "Needs merged" is real code that must be on `main` before the task starts. Everything else the task uses comes from a fake.
- A task that implements a protocol runs that protocol's conformance suite against its implementation.
- Acceptance criteria are what the reviewer checks.

Source paths are relative to `src/plantnurse/` unless they start with a top-level folder name.
