# PlantNurse runbook

For the person deploying PlantNurse by hand on the existing VPS. Follow the steps in order. After
each step there is a line that starts with **Success:**. If you do not see it, stop and read
"When something fails" at the end of that section.

What you are deploying: one Docker container (Telegram polling, the scheduler and the web server
in one process), one data folder (`./data`, mounted as `/data`), the host's Nginx in front, and
Cloudflare in front of that. Address: `https://plantnurse.built2spark.com`. Everything below runs
on the VPS, in the project folder (the examples use `/opt/plantnurse`; use yours).

Commands starting with `sudo` need root. Replace anything in `UPPER-CASE-WORDS`.

## Contents

1. BotFather
2. First deploy
3. Nginx
4. Cloudflare
5. Doctor
6. Health and restarts
7. Upgrades
8. Rollback
9. Backups, restore, off-site copy
10. Reading logs
11. Rotating the bot token and the API keys
12. Never run a second copy with the production token

---

## 1. BotFather

Do this first: you need the token for step 2. Menu names in BotFather change now and then; the
intent of each step stays the same.

1. In Telegram open `@BotFather` and send `/newbot`. Give the bot a name, then a username that
   ends in `bot`.
   **Success:** BotFather replies with a token that looks like `123456789:AAE...`. Keep it private:
   it goes only into `.env` on the server. Write the username (without the `@`) down too.
2. Turn **"Allow groups" off** so nobody can add the bot to a group (it is private-chat only).
   Send `/setjoingroups`, choose your bot, choose **Disable**.
   **Success:** BotFather replies that the status is now DISABLED.
3. Set the Mini App address. Send `/mybots`, choose your bot, then **Bot Settings**,
   **Configure Mini App** (turn it on if asked) and send exactly:
   `https://plantnurse.built2spark.com/app/`
   **Success:** BotFather confirms the new Mini App URL.
4. Set the menu button to open it. In `/mybots`, choose your bot, **Bot Settings**, **Menu Button**,
   **Configure menu button**, send the same URL `https://plantnurse.built2spark.com/app/`, then a
   button title such as `Open`.
   **Success:** BotFather confirms the menu button is updated.
5. Find your own numeric Telegram ID: message `@userinfobot` (a third-party bot; it sees only your
   ID) and note the number in its reply. This is `ADMIN_USER_ID`.
6. Open your new bot and press **Start**. Without this the bot cannot message you, and the doctor
   (section 5) fails its admin check.
   **Success:** the bot's chat shows your `/start`; there is no reply yet, that is normal.

---

## 2. First deploy

1. Get the code into the project folder and go there.
   ```
   sudo git clone YOUR-REPOSITORY-URL /opt/plantnurse && cd /opt/plantnurse
   ```
   **Success:** `ls Dockerfile compose.yaml .env.example scripts/doctor.py` lists all four.
2. Pick a free local port. The container publishes one port on 127.0.0.1 only (never on the
   internet). The default is 8087.
   ```
   ss -ltn | grep -E ':8087\b' || echo "8087 is free"
   ```
   **Success:** it prints `8087 is free`. If something already listens there, choose another
   number and use it for `APP_PORT` in step 3 and in the Nginx file in section 3.
3. Create `.env` from the example and lock it down.
   ```
   cp .env.example .env
   chmod 600 .env
   nano .env
   ```
   Set these lines. No quotes, no spaces around `=`, no `export`.

   | Line | Value |
   |---|---|
   | `ENV` | `production` (leave it). Never `dev` on this server. |
   | `TELEGRAM_BOT_TOKEN` | the token from BotFather |
   | `TELEGRAM_BOT_USERNAME` | the username without `@` |
   | `ADMIN_USER_ID` | your numeric ID from section 1, step 5 |
   | `ANTHROPIC_API_KEY` | your Claude API key |
   | `META_API_KEY` | your Meta image key, or leave empty (art generation stays off) |
   | `DEFAULT_TIME_ZONE` | for example `Europe/Berlin` |
   | `APP_PORT` | the port from step 2 |
   | `PUBLIC_BASE_URL` | `https://plantnurse.built2spark.com` (the example file has a different address) |
   | `MINIAPP_URL` | `https://plantnurse.built2spark.com/app/` |
   | `TELEGRAM_OFFLINE` | `0` |
   | `DATA_DIR`, `WEB_PORT`, `WEB_HOST`, `PLANTNURSE_TAG` | leave as in the example (`/data`, `8080`, `0.0.0.0`, `latest`) |

   **Success:** both commands print their expected value:
   ```
   grep -c '^ENV=production$' .env     # prints 1
   stat -c '%a' .env                   # prints 600
   ```
4. Prepare the data folder. The container runs as user ID 10001 and must own it.
   ```
   mkdir -p data && sudo chown 10001:10001 data && sudo chmod 700 data
   ```
   **Success:** `ls -ldn data` shows `drwx------` and `10001 10001`.
5. Build the image (a few minutes the first time).
   ```
   docker compose build
   ```
   **Success:** it ends without an error, and `docker images plantnurse` lists `plantnurse   latest`.
6. Start it.
   ```
   docker compose up -d
   ```
   **Success:** `docker compose ps` shows the service `running`, port `127.0.0.1:8087->8080/tcp`,
   and health `starting` (then `healthy` within about a minute).
7. Check health. Give it up to 90 seconds.
   ```
   curl -s http://127.0.0.1:8087/healthz
   ```
   **Success:** JSON starting with `{"status":"ok"`. Polling may say `starting` for the first minute. Then `docker compose ps` says `healthy`.
8. Set the bot's public profile (name, description, short description and the five commands). It
   uses `TELEGRAM_BOT_TOKEN` from the container's environment; you type no token. Run it once now
   that the bot is healthy, and again only when the wording or the avatar changes (Telegram limits
   profile changes). First a dry run, which makes no network call and sends nothing:
   ```
   docker compose exec -T plantnurse python scripts/set_bot_profile.py --dry-run
   ```
   **Success:** it prints the name, the descriptions and the five commands, and exits 0. Read them,
   then run it for real:
   ```
   docker compose exec -T plantnurse python scripts/set_bot_profile.py
   ```
   **Success:** one line per step (name, description, short description, commands) and exit code 0.
   It sets a profile photo only if you have approved an avatar picture in the bot under
   Settings, then Art; with none approved it skips the photo, which is normal. If a step fails the
   others still run and the exit code is 1: read the line, then run it again later.

**When something fails:** run `docker compose logs --tail 50`. `invalid settings: NAME (...)` means
that `.env` line is missing or malformed (the value is never printed). `another PlantNurse instance
holds /data/plantnurse.lock` means a second copy is running (section 12). `polling conflict` means
another program uses the same bot token (section 12). A permission error on `/data` means step 4
was skipped.

---

## 3. Nginx

The site file is `deploy/nginx/plantnurse.built2spark.com.conf`. It is complete except for the two
TLS certificate lines, which you copy from a site that already works on this server.

> **Header warning.** Do not add another site's header includes or snippets to this file. The file
> sets its own headers on purpose. An inherited `X-Frame-Options` header stops the Mini App loading
> inside Telegram Web. The application sends `Content-Security-Policy ... frame-ancestors
> https://web.telegram.org` and never sends `X-Frame-Options`.

1. Find the TLS lines of an existing site.
   ```
   grep -n -E 'listen|ssl_' /etc/nginx/sites-available/EXISTING-SITE
   ```
   **Success:** you see `ssl_certificate` and `ssl_certificate_key` lines (and maybe others such as
   `ssl_client_certificate`).
2. Copy the file into place.
   ```
   sudo cp deploy/nginx/plantnurse.built2spark.com.conf /etc/nginx/sites-available/plantnurse.built2spark.com
   sudo nano /etc/nginx/sites-available/plantnurse.built2spark.com
   ```
   Edit three things:
   - Replace the two `/PLACEHOLDER/...` certificate paths with the existing site's paths, and copy
     any other TLS lines that site has (the file says where).
   - Match the existing sites' HTTP-to-HTTPS redirect: if a catch-all port-80 server already
     redirects every host, change nothing. Otherwise uncomment the `listen 80` block.
   - If `APP_PORT` is not 8087, change `proxy_pass http://127.0.0.1:8087;` to your port.

   **Success:** both commands print nothing (no placeholder left, no include line):
   ```
   grep -n PLACEHOLDER /etc/nginx/sites-available/plantnurse.built2spark.com
   grep -n -E '^\s*include' /etc/nginx/sites-available/plantnurse.built2spark.com
   ```
3. Enable it, test the syntax, reload.
   ```
   sudo ln -s /etc/nginx/sites-available/plantnurse.built2spark.com /etc/nginx/sites-enabled/
   sudo nginx -t
   sudo systemctl reload nginx
   ```
   **Success:** `nginx -t` prints `syntax is ok` and `test is successful`; the reload prints nothing.
4. Test through Nginx before DNS and Cloudflare are involved.
   ```
   curl -sk --resolve plantnurse.built2spark.com:443:127.0.0.1 https://plantnurse.built2spark.com/healthz
   curl -skI --resolve plantnurse.built2spark.com:443:127.0.0.1 https://plantnurse.built2spark.com/app/ | grep -i -E 'content-security-policy|x-frame-options'
   ```
   **Success:** the first prints the health JSON. The second prints one `content-security-policy`
   line containing `frame-ancestors https://web.telegram.org` and **no** `x-frame-options` line.
   (If `/app/` answers 404 the Mini App was not built into the image; `/healthz` is enough for now.)

**When something fails:** a `x-frame-options` line means an Nginx include adds it. Run
`sudo nginx -T | grep -n -i x-frame-options` to see where, and remove any such line from this
site file (an `http`-level one is already neutralised by this file's own `add_header`, so look for
an `include` or an `add_header` inside this file). `502 Bad Gateway` means the container is not up
or `proxy_pass` has the wrong port.

---

## 4. Cloudflare

Origin TLS is already set to strict; do not change it.

1. DNS. In the Cloudflare dashboard open the `built2spark.com` zone, **DNS**, **Records**, add an
   `A` record (and `AAAA` if the VPS has IPv6): name `plantnurse`, content the VPS address, proxy
   status **Proxied** (orange cloud). Skip this if a wildcard record already covers it.
   **Success:** `dig +short plantnurse.built2spark.com` prints Cloudflare addresses, not the VPS address.
2. Cache bypass for the API. **Caching**, **Cache Rules**, **Create rule**: name
   `plantnurse api no cache`; when **URI Path** **starts with** `/api/`; then **Bypass cache**; save.
   (The application already sends `Cache-Control: no-store`; the rule is a second guard.)
   **Success:** the rule is listed and enabled.
3. Check SSL/TLS mode. **SSL/TLS**, **Overview**.
   **Success:** it says **Full (strict)**. Leave it.
4. Test from anywhere.
   ```
   curl -sI https://plantnurse.built2spark.com/healthz
   ```
   **Success:** `HTTP/2 200`, `cache-control: no-store`, and no `cf-cache-status: HIT`.

**When something fails:** `521` or `522` means Cloudflare cannot reach Nginx (firewall, or Nginx
down). `525` or `526` means the origin certificate lines in section 3 are wrong.

---

## 5. Doctor

The doctor checks the whole deployment from inside the container. It prints one line per check and
exits non-zero if any check failed. It never prints a token or key (they appear only as "set" or
"missing"), and it never calls `getUpdates` (that would end the live bot's polling).

```
docker compose exec -T plantnurse python scripts/doctor.py
```

**Success:** every line starts with `PASS` or `SKIP`, and the last line says `0 failed`. A `SKIP`
on `meta` is normal (no free key check exists, or the key is not set).

| Line | What `FAIL` means and what to do |
|---|---|
| `config` | A required `.env` line is missing or malformed; the line names the variable. Fix `.env`, then `docker compose up -d --force-recreate`. |
| `database` | No database file (the app never started), a failed integrity check, or migrations not at head. Read the logs; restore a backup (section 9) if integrity failed. |
| `stores` | A photo or art file is missing or does not match its hash (the line names the first few), or the check could not run. The files and the database no longer agree: restore a backup (section 9). |
| `telegram` | Telegram refused the token, or the token belongs to a different bot than `TELEGRAM_BOT_USERNAME`. Re-copy the token from BotFather. |
| `webhook` | A webhook is set on the bot, so polling cannot work. Remove it once with `read -rs TOKEN; curl -s "https://api.telegram.org/bot${TOKEN}/deleteWebhook"; unset TOKEN` (paste the token at the silent prompt, press Enter), then re-run the doctor. |
| `polling` | The app is not running (`/healthz` did not answer), or its last `getUpdates` is stale, or polling has not started yet (wait a minute), or `TELEGRAM_OFFLINE=1` in production. Look at section 6. |
| `admin` | `ADMIN_USER_ID` is not a positive number, or the admin never pressed Start on the bot (section 1, step 6). |
| `anthropic` | The Claude key is wrong or lacks access to `claude-sonnet-5-5` or `claude-opus-5-5` (the line says which). |
| `open-meteo` | The VPS cannot reach the weather service. Check the VPS's outgoing network. |
| `meta` | Only ever `SKIP`. |
| `public-url` | `https://plantnurse.built2spark.com/app/` does not answer (sections 3 and 4), or it answers with a redirect (the line shows where to; fix the Nginx or Cloudflare rule so the Mini App URL itself answers 200), or `MINIAPP_URL` is not an `https://` address, or it sends `X-Frame-Options` (section 3, the header warning), or it lacks `frame-ancestors`. |
| `env` | `ENV=dev` while the public address answers. Set `ENV=production` in `.env` and recreate the container. |

---

## 6. Health and restarts

**Docker does not restart a container because it is unhealthy.** The `healthcheck` in
`compose.yaml` only sets the word `healthy` or `unhealthy` in `docker compose ps`, for you to read.
What restarts the container is the process exiting: the application exits with a non-zero code when
Telegram polling, the scheduler or the web server stops, and `restart: unless-stopped` then starts
it again.

So there are two different situations:

- **The process exited** (a loop died): Docker restarts it by itself within seconds. You only need
  to find out why.
- **The process is running but `unhealthy`**: Docker will not touch it. Look at the logs, then
  restart it yourself with `docker compose restart plantnurse`.

Commands:

```
docker compose ps
docker inspect -f 'status={{.State.Status}} restarts={{.RestartCount}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}} finished={{.State.FinishedAt}}' $(docker compose ps -q plantnurse)
docker compose logs --no-log-prefix --tail 200 | grep -E 'a loop ended|polling conflict|startup failed|another PlantNurse instance'
```

**Success:** `status=running`, `healthy`, and a `restarts` number that does not grow between checks.

How to read the last exit reason: exit code `1` and the log line `a loop ended; shutting down` means
one of the three loops stopped (the lines before it say which; `polling conflict` means another
program is using the bot token). Exit code `1` and `startup failed` means it could not start.
Exit code `2` means invalid settings or `another PlantNurse instance holds ...`. Exit code `0` is
a normal stop (`docker compose stop`, or the VPS shutting down). A `restarts` number that keeps
growing is a crash loop: read the logs.

`/healthz` is green only when the last Telegram `getUpdates`, the last scheduler tick and a
database query are each fresh (under two minutes).

---

## 7. Upgrades

Do the steps in this order every time, so you can go back (section 8).

1. Take a backup by hand.
   ```
   docker compose exec -T plantnurse python scripts/backup.py
   ```
   **Success:** one line, `backup ok: /data/backups/YYYYMMDDTHHMMSSZ-manual (...)`.
2. Keep the running image as the previous one.
   ```
   docker tag plantnurse:latest plantnurse:previous
   ```
   **Success:** `docker images plantnurse` lists both `latest` and `previous` with the same IMAGE ID.
3. Fetch the new code.
   ```
   git pull
   git log -1 --oneline
   ```
   **Success:** the commit line is the version you intended.
4. Build the new image.
   ```
   docker compose build
   ```
   **Success:** no error; `docker images plantnurse` shows `latest` with a new IMAGE ID and a new
   time under CREATED.
5. Start it. The application takes a backup of its own before it migrates a database that is not
   at the newest schema (a folder ending in `-pre-migrate`), and migrations are additive for one
   release.
   ```
   docker compose up -d
   ```
   **Success:** `docker compose ps` shows the container recreated and, within a minute,
   `healthy`. If the schema changed, this lists a new folder:
   `docker compose exec -T plantnurse ls -1 /data/backups | grep pre-migrate`.
6. Verify.
   ```
   curl -s http://127.0.0.1:8087/healthz
   docker compose exec -T plantnurse python scripts/doctor.py
   ```
   **Success:** status `ok` and the doctor ends with `0 failed`. Then open the bot in Telegram and
   press the menu button once.

If any of these fail, go to section 8.

---

## 8. Rollback

Rollback is the previous image plus the pre-migration backup. **Everything recorded after that
backup is lost** (care entries, notes, photos added since). The newer data stays in
`data.failed-DATE-TIME` so nothing is destroyed. Use it only when the new version is bad.

1. Stop the new version.
   ```
   docker compose stop plantnurse
   ```
   **Success:** `docker compose ps` lists no running service.
2. Find the pre-migration backup that this upgrade made. Folders ending in `-pre-migrate` are kept
   14 days, so an old one from an earlier upgrade may still be there: do not take the newest by
   name without checking it. List them with their dates and notes:
   ```
   sudo sh -c 'n=0; for d in data/backups/*-pre-migrate; do [ -d "$d" ] || continue; n=1; echo "$d"; grep -E "created_at|reason|note" "$d/manifest.json"; done; [ "$n" = 1 ] || echo "no pre-migrate folders"'
   ```
   Each folder is named `YYYYMMDDTHHMMSSZ-pre-migrate`. Its `manifest.json` has `"created_at"` (UTC),
   `"reason"` and `"note"`, which is `OLD-to-NEW` for the database revision before and after that migration.
   For the 0002 to 0003 upgrade the note is `0002_schema-to-0003_plant_sizes`. The right folder is
   the one whose `created_at` is the time of the `docker compose up -d` in section 7, step 5,
   even if you only notice the problem days later (compare with `date -u` and your shell history, not with
   "how long ago"), and whose note ends in the revision the new version migrated to.
   Copy its folder name into `NAME` in step 3.

   **Success:** you have one folder whose manifest says `"reason": "pre-migrate"`, a `created_at` from
   this upgrade and the expected note.

   **If the command prints `no pre-migrate folders`**, or no folder is from this upgrade, the upgrade did not change the schema (any folder listed
   has an older `created_at`): use the "Lighter rollback" below instead.

   **Going back to an image older than the database's revision always needs the full restore of
   that folder** (steps 3 to 6). Once the database has been migrated (here to `0003_plant_sizes`),
   the old image cannot start on it: its migrations do not know that revision. Starting the
   previous image on the migrated data does not work and is not a rollback.
3. Move the data aside and make a fresh empty data folder. Keep this terminal open: the next
   step uses the `FAILED` and `NAME` variables (set `NAME` to the folder name from step 2).
   ```
   NAME=NAME-OF-THE-FOLDER-FROM-STEP-2
   FAILED=data.failed-$(date +%Y%m%d-%H%M%S)
   sudo mv data "$FAILED"
   mkdir data && sudo chown 10001:10001 data && sudo chmod 700 data
   ```
   **Success:** `ls -ldn data` shows `drwx------ ... 10001 10001`, and `sudo ls data` shows nothing.
4. Restore with the previous image. (`restore.py` refuses a folder that is not empty.)
   ```
   PLANTNURSE_TAG=previous docker compose run --rm --no-deps \
     -v "$PWD/$FAILED/backups:/restore-from:ro" \
     plantnurse python scripts/restore.py "/restore-from/$NAME" /data
   ```
   **Success:** the last line says `restore ok: database intact, every file matches its hash`.
5. Start the previous version.
   ```
   PLANTNURSE_TAG=previous docker compose up -d
   ```
   **Success:** `docker compose ps` shows `healthy` within a minute, and
   `docker inspect -f '{{.Config.Image}}' $(docker compose ps -q plantnurse)` prints `plantnurse:previous`.
6. Make it stick. Go back to the code that built the previous image, and make `latest` mean it, so
   the next `docker compose up -d` does not start the bad version.
   ```
   git checkout PREVIOUS-COMMIT
   docker tag plantnurse:previous plantnurse:latest
   docker compose up -d
   ```
   **Success:** `healthy` again, and `docker compose exec -T plantnurse python scripts/doctor.py` ends
   with `0 failed`.

**Lighter rollback**, only when step 2 found no folder from this upgrade (the schema did not change, so the old image can read the current data; it does not work once the database has been migrated):
```
docker compose stop plantnurse
PLANTNURSE_TAG=previous docker compose up -d
```
Then do step 6 above. Nothing is lost.

---

## 9. Backups, restore, off-site copy

**What exists.** The application backs itself up every night at 03:30 (household time zone) with
its own job; no cron entry on the host is needed. Each backup is a folder
`data/backups/YYYYMMDDTHHMMSSZ-REASON/` (reason: `nightly`, `pre-migrate` or `manual`) holding the
database (copied with SQLite's online backup, so it is consistent while the bot runs), the photo and
art files (hard-linked, so they cost almost no extra space) and `manifest.json`. Thumbnails and the
render cache are left out; the application redraws them when needed. Backups are kept **14 days**;
older ones are deleted after each successful new backup. This also means **deleted data stays in a
backup for up to 14 days**.

Backups live on the same disk as the data, so they do not protect against losing the VPS: for that
use the off-site copy below.

**Take one by hand.**
```
docker compose exec -T plantnurse python scripts/backup.py
```
**Success:** one line, `backup ok: /data/backups/... (database N bytes, N files linked, 0 copied)`.
On failure it prints one line starting `backup failed:` and exits non-zero.

**List them.**
```
docker compose exec -T plantnurse ls -1 /data/backups
```

**Test a backup (do this once a month, and after the first deploy).** A backup that has never been
restored is not known to work. This restores into a scratch folder inside the container and does
not touch the live data:
```
docker compose exec -T plantnurse python scripts/restore.py /data/backups/NAME /tmp/restore-test
docker compose exec -T plantnurse rm -rf /tmp/restore-test
```
**Success:** the last line of the first command says `restore ok: database intact, every file
matches its hash`. When the photo and art stores are part of the build it also checks that every row has its file.

**Restore a backup over the live data** (data loss or damage). It is section 8, steps 1, 3, 4 and 5,
with the backup folder you choose, and without `PLANTNURSE_TAG=previous` unless you also want the
older image.

### Off-site copy

Do this regularly (it is the only protection against losing the VPS). It encrypts the newest complete backup
folder (one with a `manifest.json`; a folder cut short by a crash has none) with `age` and copies it to another machine with `rsync`. You need `age` on the VPS
(`sudo apt install age`) and a key pair made on **another** machine, never on the VPS:
`age-keygen -o plantnurse-backup.key` prints the public key (`age1...`); keep the `.key` file
safe off the server.

```
cd /opt/plantnurse
latest=$(sudo sh -c 'cd data/backups && for d in *; do [ -f "$d/manifest.json" ] && echo "$d"; done | sort | tail -n 1')
[ -n "$latest" ] || echo "STOP: no complete backup (no folder has a manifest.json)"
echo "$latest"
umask 077
sudo tar -C data/backups -cf - "$latest" | age -r age1REPLACE-WITH-YOUR-PUBLIC-KEY -o "/tmp/plantnurse-$latest.tar.age"
rsync -av --partial "/tmp/plantnurse-$latest.tar.age" BACKUP-USER@BACKUP-HOST:/path/for/plantnurse-backups/
rm -f "/tmp/plantnurse-$latest.tar.age"
```
**Success:** `rsync` lists the `.tar.age` file and ends with a `sent ... bytes` line. Put the
commands in a script and run it from root's crontab (`sudo crontab -e`) a little after 03:30 if you
want it daily. Delete old files on the other machine yourself, and remember they hold deleted data too.

To use an off-site copy: on a machine with the key,
`age -d -i plantnurse-backup.key plantnurse-FOLDER.tar.age | tar -x` recreates the backup folder;
copy it to the VPS and restore as above.

---

## 10. Reading logs

```
docker compose logs --tail 100            # the last 100 lines
docker compose logs -f                    # follow live; Ctrl-C to stop
docker compose logs --no-log-prefix | grep '"level": "ERROR"'
```
Each line is one JSON object (`ts`, `level`, `logger`, `message`, plus identifiers). Logs hold
identifiers and types only, never message text, photo captions, chat answers or Mini App login data,
and secrets are masked. Docker keeps three files of 10 MB for this container, then drops the oldest.
Nginx logs are in `/var/log/nginx/plantnurse.access.log` (path only, no query string) and
`/var/log/nginx/plantnurse.error.log`.

---

## 11. Rotating the bot token and the API keys

Do these one at a time, then run the doctor.

**Bot token** (the bot is offline for about a minute):
1. In BotFather: `/mybots`, your bot, **API Token**, **Revoke current token**. Copy the new token.
2. `nano .env`, replace the `TELEGRAM_BOT_TOKEN` line.
3. `docker compose up -d --force-recreate` (a plain `restart` does not re-read `.env`).

**Claude key:** create a new key in the Anthropic console, replace `ANTHROPIC_API_KEY` in `.env`,
`docker compose up -d --force-recreate`, run the doctor, then delete the old key in the console.

**Meta key:** same as the Claude key, with `META_API_KEY`.

**Success** for each: `docker compose exec -T plantnurse python scripts/doctor.py` ends with `0 failed`.
Never paste a key into chat, a ticket or a commit. `.env` is excluded from git and from the Docker
image; keep it mode 600.

---

## 12. Never run a second copy with the production token

Telegram allows one program to poll a bot at a time. A second copy using the same token makes the
live bot's polling fail with HTTP 409, which the application treats as fatal: it exits (and Docker
restarts it, and the two copies fight). Rules:

- Do not start another container, or `make run`, on a laptop or on the server, with the production
  `.env`. `make run` refuses to start unless `ENV=dev` (`make run is for ENV=dev only`).
- On the server, a second container on the same `./data` folder cannot start: it fails to take
  `/data/plantnurse.lock`, logs `another PlantNurse instance holds /data/plantnurse.lock` and exits
  with code 2, while the first keeps running.
- If you want a test copy, make a separate bot in BotFather with its own token and its own data
  folder, and use `ENV=dev` only there.