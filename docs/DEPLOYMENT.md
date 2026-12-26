# Full TestPilot operator installation

## Railway and GitHub

1. Sign into [Railway](https://railway.com/login) with the GitHub account that administers Azacri454/TestPilotAI. In account settings link GitHub and configure the Railway GitHub App for **Only select repositories** and **Azacri454/TestPilotAI**. Confirm the app under [GitHub installations](https://github.com/settings/installations). Connecting a repository as a service may start a build immediately. Pause before deploying until the budget is approved.
2. Review [limits and metered rates](https://docs.railway.com/pricing/plans). A trial volume is too small for the 986 MB model. Set a hard usage limit and alerts before starting paid services. Reaching a hard limit may take the project offline.
3. After cost approval, use a dedicated project and environment. Add a private Docker image service named exactly `ollama` using `ollama/ollama:latest`. Set `OLLAMA_HOST=[::]:11434`, `OLLAMA_NUM_PARALLEL=1`, and mount a persistent volume at `/root/.ollama`. Never add a public domain or TCP proxy to Ollama. In its Railway SSH session run `OLLAMA_HOST=127.0.0.1:11434 ollama pull qwen2.5:1.5b` and verify with `OLLAMA_HOST=127.0.0.1:11434 ollama list`.
4. Create the operator service using the reviewed GitHub deployment branch, repository root, Dockerfile and railway.toml. Keep one replica and no start command override. Attach a separate persistent volume at `/data`. Generate a fresh password hash locally with `docker run --rm -it caddy:2-alpine caddy hash-password`. Save the password in a password manager. Paste only the raw bcrypt hash into the service variable `OPERATOR_HASH` without quotes. Set `PORT=8080`. Do not reuse any local testing password. Use Settings → Networking → Public Networking → Generate Domain on port 8080. Redeploy after the domain is assigned so RAILWAY_PUBLIC_DOMAIN is populated.
5. The final Docker stage runs the existing testpilot.ui under UID 10001 behind Caddy. The supervisor needs write access to /etc/resolv.conf to enforce DNS filtering. Verify this in deployment logs. If it fails, keep the service offline pending a supported network configuration. The only unauthenticated route is /_health. The app uses the original loopback planner endpoint through a private proxy to ollama.railway.internal. The existing Open demo site link uses /northstar on the same generated domain.
6. In the app service SSH session run `su -s /bin/sh pilot -c 'cd /app && TESTPILOT_DATA=/data python -m testpilot.admin'` to issue the separate admin key. Store it privately. Sign in over HTTPS as `operator`, save the model name under Settings and run the verification below. Check planning statistics and persistence across a redeploy. The initial cloud journal is empty. Avoid committing or uploading local session data through GitHub.

## Local Compose alternative

Use a dedicated Linux x86-64 VM with Docker Engine and the Compose plugin. A starting estimate for one operator is 4 vCPUs, 8 GiB RAM and at least 30 GiB free SSD plus recording space. Allow more memory for larger models or long missions. This is a capacity estimate. Monitor disk, memory and mission deadlines before committing to a plan.

The image runs `python -m testpilot.ui` on loopback. All services share the gateway network namespace. Only Caddy publishes ports. Keep one instance because process tracking, SQLite and the fixture belong to this instance. Use a dedicated trusted operator account. Anyone holding its password can read every report and authorize missions. The separate staging administrator key still applies. Never expose the raw image, Docker socket, Ollama or fixture directly.

## Prepare a clean checkout

Include the current Python sources, including previously untracked modules, when committing. Review `git status --short` and `git diff --cached` before pushing. Exclude local journals, models, captures, virtual environments and secrets. On the host clone your reviewed branch and change into its root. Use the same Compose project name for subsequent updates.

Generate a high-entropy operator password in a password manager and enter it interactively.

```sh
docker run --rm -it caddy:2-alpine caddy hash-password
umask 077
touch .env
chmod 600 .env
```

Set `OPERATOR_HASH` in .env to the output in **single quotes** so Compose preserves dollar signs. For local verification this is the only required variable. The default URLs are http://localhost:18080 and http://localhost:18081. Use the login name `operator`. Keep these HTTP bindings restricted to loopback.

## Public HTTPS

Point two DNS A records at the VM. Add AAAA only with working IPv6. Permit inbound TCP 80 and 443 and restrict SSH to your management IP. Replace both example names in .env and include the hash above.

```dotenv
UI_SITE=https://pilot.example.org
DEMO_SITE=https://northstar.example.org
HTTP_BIND=80:80
HTTPS_BIND=443:443
PORT=8080
```

Use bare origins without trailing slashes. Caddy obtains and renews certificates. PORT selects the private NiceGUI upstream. Leave 8081 and 11434 reserved. Optional SMTP settings and staging approvals follow the existing README. Recreate the whole group after network or gateway changes.

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose exec ollama ollama pull qwen2.5:1.5b
docker compose exec ollama ollama list
docker compose exec app python -m testpilot.admin
```

Store the admin key separately. Set the model to `qwen2.5:1.5b` under Settings and save. An empty model keeps the original deterministic behavior. Check report planning statistics for accepted recommendations and fallbacks. The gateway authenticates each hostname separately. The built-in fixture stays available through Open demo site. Use the isolated checkbox for independent fixture missions. Generic targets must be public and explicitly authorized. The resolver filters private answers at each lookup. Keep the VM isolated from private infrastructure, disable provider metadata where possible and enforce provider egress restrictions as defense in depth.

## Verify and maintain

From a workstation with the README Python environment and Chromium installed, run the following against your own host. Supply a local file containing just the operator password. The check creates an actual fixture run.

```sh
python deploy/check.py https://pilot.example.org /private/path/to/password
docker build --target verification -t testpilot-verify .
docker run --rm --shm-size=1g testpilot-verify
```

Review the new session, recordings, screenshots, HTML, PDF and ZIP downloads. Confirm the separate admin key is required. A successful HTTP response alone does not validate a mission. If startup fails, use `docker compose logs --tail 100 app gateway resolver ollama` and inspect the worker log in Reports.

The journal volume at /data holds testpilot.sqlite, settings, approvals, session history and evidence. Models and certificates have separate volumes. New installs start empty. To migrate, stop both applications, back up both data directories, transfer the entire original .testpilot directory privately, and restore into an empty journal volume owned by UID/GID 10001. Never include history in the image. Protect backups as credentials. Stop missions before maintenance. Use `docker compose down` without volume removal and `docker compose up -d --build` for updates. Recheck history and evidence after restarting.
