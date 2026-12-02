# Kickoff — running the PlantNurse build with several Leads in WSL Claude Code

The build uses one **Chief Lead** and up to five **Track Leads**, each a separate Claude Code session in its own terminal. They work in parallel and coordinate through git, not through you. `PLAN.md` section 13 is the full description.

## 1. Before you start

| Need | Notes |
|---|---|
| WSL tools | `git`, `uv`, Node 22 + npm, `make`. Docker in WSL is optional. |
| Repo location | This folder is `/mnt/c/Users/serpe/Projects/PlantNurse` from WSL. Builds run much faster on the Linux filesystem, so copy it once: `mkdir -p ~/projects && cp -r /mnt/c/Users/serpe/Projects/PlantNurse ~/projects/plantnurse`. |
| Clean up | Move or delete `claude.zip` from the folder. Run `unset CLAUDE_CODE_EFFORT_LEVEL`: if that variable is set it overrides the effort level of every Lead and dev. |
| Read and veto | `PLAN.md` section 3 (assumptions) and section 18 (defaults). Change anything you disagree with first. |
| Not needed yet | Bot token, Anthropic key, Meta key. The build uses fakes. |

## 2. Start the Chief Lead (foundation phase)

```bash
cd ~/projects/plantnurse
CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1 claude --model opus --effort xhigh
```

`opus` is Opus 5.5 and `--effort xhigh` is extra-high. Confirm with `/effort`; if the flag is rejected, start without it and type `/effort xhigh`. The dev agents in `.claude/agents/` set `model: sonnet` and `effort: high` themselves.

Paste this as the first message:

```
You are the Chief Lead for the PlantNurse build.

Read PLAN.md completely, then CLAUDE.md and docs/briefs/README.md.

Do phase 0 exactly as PLAN.md section 13.2 describes: create .gitignore, initialise
git, write every contract in docs/contracts/ (walk every brief while doing so, so
each protocol, table and setting a brief relies on exists), then dispatch T01, then
T02, then T03 and T04 together, each with a reviewer. Run the full check, commit,
tag the commit `foundation`, and write docs/status/chief.md saying tracks may start.

You do not write feature code. Stop and ask me only in the cases listed in PLAN.md
section 13.7. Tell me when the foundation tag exists.
```

## 3. Create the track worktrees (once the Chief says the foundation is tagged)

In a normal shell:

```bash
cd ~/projects/plantnurse
for t in core light ai bot web; do
  git worktree add ../plantnurse-$t -b track/$t foundation
  (cd ../plantnurse-$t && uv sync)
done
```

Worktrees share one repository, so every branch is visible to every session immediately. Nobody pushes or pulls.

## 4. Start the Track Leads (one terminal each)

```bash
cd ~/projects/plantnurse-core      # then -light, -ai, -bot, -web
CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1 claude --model opus --effort xhigh
```

Paste this in each, with the track name filled in (`core`, `light`, `ai`, `bot` or `web-ops`):

```
You are the Track Lead for the <TRACK> track of the PlantNurse build.

Read PLAN.md completely, then CLAUDE.md, docs/briefs/README.md and
docs/status/chief.md.

Work exactly as PLAN.md section 13 describes for a Track Lead. Your tasks, their
order and the folders you own are in the table in section 13.3. For each task:
merge main into your branch; dispatch the brief to the dev agent it names; when
the dev reports, run the scoped check and dispatch a reviewer with the brief, the
report and the task's manifest; send failures back to the same dev, two rounds at
most; commit to your branch; mark the task ready in docs/status/<TRACK>.md.

Build against the fakes for anything another track provides. Never wait for
another track. Never edit Chief-only files, another track's folders, or main. If
you need something outside your folders, commit a request file in docs/requests/
and carry on with the workaround.

Stop and ask me only in the cases listed in PLAN.md section 13.7. Begin with your
first task.
```

You do not need five people or five terminals. One Lead can take two tracks one after the other, or you can run a single Lead through all tracks in order; tell that Lead which tracks are its own.

## 5. Keep the Chief integrating

Back in the Chief's terminal, either type `integrate` now and then, or put it on a timer:

```
/loop 20m Run an integration pass as PLAN.md section 13.4 describes.
```

Each pass merges whatever tracks have marked ready, runs the full check on `main`, answers open requests, and updates `docs/status/chief.md`. When the inputs for T42 are merged the Chief starts the end-to-end work; when every track is finished it runs T52 and the release checklist in `PLAN.md` section 16.

## 6. Fewer permission prompts (optional, your call)

File edits can be auto-accepted with `--permission-mode acceptEdits` on each launch command; subagents inherit it. Routine commands can be pre-approved in `.claude/settings.local.json` in each worktree. A reasonable list:

```json
{
  "permissions": {
    "allow": [
      "Bash(make check)", "Bash(make check-scope:*)", "Bash(make check-web)", "Bash(make test:*)", "Bash(make migrate)",
      "Bash(uv sync:*)", "Bash(uv run:*)",
      "Bash(npm ci)", "Bash(npm run:*)",
      "Bash(git status)", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git add:*)", "Bash(git commit:*)",
      "Bash(git merge:*)", "Bash(git tag:*)", "Bash(git init)"
    ]
  }
}
```

I did not create this file: what to pre-approve is your decision. Background dev agents surface their permission prompts in the Lead's terminal, so an unanswered prompt stalls that track.

## 7. What to expect

- Up to six Opus sessions and roughly eight Sonnet devs can be active at once, so usage comes in a large burst. Run fewer tracks at a time if that is too much.
- Each Lead keeps `docs/status/<track>.md` current. That file is also how a Lead resumes: start a fresh session in the same worktree and tell it to continue from its status file.
- A Lead pauses for you only for the cases in `PLAN.md` section 13.7: real credentials or spending, a third-party licence, an assumption that turned out wrong.
- Requests between Leads are files in `docs/requests/`. You can read them to see what is being negotiated; you do not have to relay anything.

## 8. After the build: deploy (you do this, on the VPS)

`docs/RUNBOOK.md` has the exact steps. In outline:

1. Create the bot in BotFather; note token and username; switch "allow groups" off.
2. Clone the repo on the VPS, copy `.env.example` to `.env`, fill in the token, your Telegram user ID, the Anthropic key, and optionally the Meta key.
3. `docker compose up -d --build`.
4. Copy `deploy/nginx/plantnurse.built2spark.com.conf` into `sites-available`, fill the TLS lines from one of your existing sites (the TLS lines only, not its header includes), enable it, reload Nginx.
5. In Cloudflare: proxied record for the subdomain, cache bypass for `/api/*`.
6. In BotFather: set the Mini App URL to `https://plantnurse.built2spark.com/app/`.
7. Run `scripts/doctor.py`, then walk through `docs/ACCEPTANCE.md` in Telegram.
