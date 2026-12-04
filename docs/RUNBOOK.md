# docmd runbook

Turn documents into Markdown. Drop PDF, Word, PowerPoint, Excel, HTML, CSV, JSON, XML or
text files into a web page and get clean Markdown back. It runs on your own computer as a
single container, so documents never leave the machine and nothing is sent to an outside
service.

Built for a very small group (two or three people). It also has a small HTTP API; the
machine-readable spec is served at `/openapi.json`.

## Contents

1. [Quick start](#1-quick-start)
2. [Deployment: from scratch to a running docmd](#2-deployment-from-scratch-to-a-running-docmd)
   ([Windows](#22-windows-11-step-by-step) · [macOS](#23-macos-step-by-step) ·
   [from the registry](#24-route-b-deploy-from-the-registry) · [verify](#25-check-that-it-works) ·
   [full version](#26-the-full-version-scanned-documents-and-complex-pdfs) ·
   [sharing](#27-sharing-with-other-computers))
3. [Operations](#3-operations)
   ([commands](#31-everyday-commands) · [settings](#32-settings-reference) ·
   [logs](#33-logs-health-and-reference-codes) · [updating](#34-updating-and-rolling-back) ·
   [resources](#35-resource-use) · [security](#36-data-backups-and-security) ·
   [uninstall](#37-uninstalling) · [troubleshooting](#38-troubleshooting))
4. [CI/CD (for maintainers)](#4-cicd-for-maintainers)
5. [Running from source and development](#5-running-from-source-and-development)
6. [Privacy and security](#6-privacy-and-security)
7. [Script reference](#7-script-reference)
8. [Running the tests](#8-running-the-tests)
   ([stages](#82-the-stages) · [one test](#84-running-less-one-file-one-test-one-idea) ·
   [Docling](#85-the-docling-stage-step-by-step) · [reading results](#86-reading-the-results) ·
   [test map](#87-what-each-test-file-covers) · [before you push](#89-before-you-push) ·
   [problems](#811-common-problems))
9. [Git hooks: lint before commit and push](#9-git-hooks-lint-before-commit-and-push)
   ([launchers](#71-launchers-start-and-stop) · [smoke tests](#72-smoke-tests) ·
   [images](#73-building-and-exporting-images) · [downloads](#74-making-the-downloads) ·
   [CI helpers](#75-testing-an-image-and-the-ci-gate) · [releasing](#76-cutting-a-release))

## 1. Quick start

You need **Docker Desktop** once: <https://www.docker.com/products/docker-desktop>.

1. Download `docmd-<version>-starter.zip` from the
   [latest release](https://github.com/nebupm/docmd/releases/latest) and unzip it. (The user-facing
   steps are in the [README](../README.md).)
2. Double-click **Start docmd** (`Start docmd.bat` on Windows, `Start docmd.command` on a Mac).
3. Your browser opens at <http://localhost:8080>. Drop documents on the page.
4. Double-click **Stop docmd** when you are done.

The first start takes a minute or two while the image loads. The rest of this document
explains every step in detail, for both Windows and macOS, and what to do when running it
day to day.

---

## 2. Deployment: from scratch to a running docmd

### 2.1 What you are deploying

docmd is one **Linux container**. There are no separate "macOS" or "Windows" builds of it:

| Your computer | How it runs the container | Image architecture |
|---|---|---|
| Mac with Apple silicon (M1 or later) | Docker Desktop, natively | `linux/arm64` |
| Mac with an Intel chip | Docker Desktop | `linux/amd64` |
| Windows 11 or 10 (Intel or AMD) | Docker Desktop with WSL 2 | `linux/amd64` |
| Windows on ARM | Docker Desktop with WSL 2 | `linux/arm64` |

Docker picks the right architecture for you. The image is published on Docker Hub as
`deneasta/docmd`. There are three ways to get it onto the computer:

| | **Starter zip** (what the README tells users) | **Route A: offline bundle** | **Route B: registry** |
|---|---|---|---|
| Where it comes from | The **GitHub Release** for each version, attached by CD (`docmd-<version>-starter.zip`, and `-starter-full.zip` for OCR; about 12 KB each) | Built by hand with `scripts/make-release.sh` and handed over; not published | Nothing but `compose.yaml`; the image is pulled from Docker Hub |
| What is inside | `compose.yaml`, a `.env` that names the image and pins the version, and double-click launchers for **both** Windows and macOS | The image itself (about 200 MB zip) plus launchers, for one OS | A small `compose.yaml` |
| Needs internet when starting | First start only (the launcher pulls the image) | No | Yes, to pull the image |
| Starting it | Double-click **Start docmd** | Double-click **Start docmd** | Two commands in a terminal |
| Updating | Download the newer starter zip | Replace the bundle (see [3.4](#34-updating-and-rolling-back)) | One command |
| Best for | People who do not use a terminal | Offline or locked-down machines | Whoever looks after docmd |

All routes end with the same running container and the same web page. The sections below
describe Route A and Route B; the starter zip is Route B with the commands wrapped in the launchers
(it ships a `.env` with `DOCMD_IMAGE_REPO` and `DOCMD_IMAGE_TAG`, and the launchers run
`docker compose pull` when those are set).

### 2.2 Windows 11 step by step

**What you need**

- Windows 11, or Windows 10 version 22H2, 64-bit. Home, Pro and Enterprise all work.
- Administrator rights for the installation (not for using docmd afterwards).
- At least 8 GB of memory (16 GB if you will use the [full version](#26-the-full-version-scanned-documents-and-complex-pdfs))
  and about 5 GB of free disk space (12 GB for the full version).
- **Virtualization switched on** in the computer's firmware. To check: press
  `Ctrl+Shift+Esc` to open Task Manager, open the **Performance** tab, choose **CPU**, and
  look for **Virtualization: Enabled**. If it says Disabled, restart into the firmware
  (BIOS/UEFI) settings and enable Intel VT-x, AMD-V or SVM. The key to press at start-up
  and the menu names depend on the manufacturer.

**Step 1. Install Docker Desktop**

1. Download it from <https://www.docker.com/products/docker-desktop>, or open **PowerShell**
   and run:

   ```powershell
   winget install -e --id Docker.DockerDesktop
   ```

2. Run the installer. Leave **Use WSL 2 instead of Hyper-V** ticked.
3. When it finishes, restart the computer if it asks you to.

Docker Desktop is free for personal use, education, open-source projects and small
businesses (fewer than 250 employees and under US$10 million revenue). Larger companies need
a paid subscription. Podman Desktop and Rancher Desktop are free alternatives.

**Step 2. Start Docker Desktop and wait for it to be ready**

1. Open **Docker Desktop** from the Start menu and accept the service agreement. Signing in
   is not required.
2. Wait until the whale icon in the taskbar stops animating and the window shows
   **Engine running** (bottom left). The first start can take a few minutes.
3. If Docker says WSL 2 is missing or needs updating, open **PowerShell as administrator**
   and run `wsl --install` (then restart), or `wsl --update` if it is already installed.
   `wsl --status` shows the current state.
4. If someone else installed Docker Desktop for you and you get a permission error, ask an
   administrator to add your account to the **docker-users** group (Computer Management →
   Local Users and Groups → Groups).

**Step 3. Check that Docker works**

Open a normal **PowerShell** window and run:

```powershell
docker version
docker compose version
docker run --rm hello-world
```

`docker version` must show both a **Client** and a **Server** section, and `hello-world`
must print "Hello from Docker!". If it does not, fix this first: see
[Troubleshooting](#38-troubleshooting).

**Step 4. Get docmd** (choose a route)

*Route A, the release bundle.* You will be given a file named like
`docmd-0.1.0-windows-amd64.zip` (or `...-windows-amd64-full.zip` for the full version).

1. Save it somewhere simple such as `C:\docmd`. Avoid folders that sync to the cloud
   (OneDrive) and very long paths.
2. Right-click the zip file → **Extract All…**. Do **not** run anything from inside the zip.
3. Open the extracted folder. It contains **Start docmd**, **Stop docmd**, `README.txt`, the
   image file (`docmd-lite-amd64.tar`), `compose.yaml` and `.env.example`.

*Route B, the registry.* Go to [2.4](#24-route-b-deploy-from-the-registry) instead of the
next step.

**Step 5. Start docmd (Route A)**

1. Double-click **Start docmd**.
2. Windows may show **"Windows protected your PC"** because the file was downloaded. Click
   **More info**, then **Run anyway**.
3. A black window opens and reports its progress. The first time it says **"Loading docmd…"**
   (one to two minutes); after that it starts in seconds. If Docker Desktop is not running, the
   launcher starts it and waits.
4. When it says **"docmd is running at http://localhost:8080"** your browser opens on the page.

You should not see a Windows Firewall prompt: by default docmd answers only on this computer.

**Step 6. Use it and stop it**

Drop documents onto the page, use **Preview** and **Download**. When you are finished,
double-click **Stop docmd**. Starting docmd again is quick, and it is also fine to leave it
running: it does nothing while idle.

Now [check that it works](#25-check-that-it-works).

### 2.3 macOS step by step

**What you need**

- A Mac with macOS 13 or later. Apple silicon (M1 or later) works with both routes; an Intel
  Mac works with Route B (the release bundle is built for Apple silicon).
- About 5 GB of free disk space (12 GB for the full version) and 8 GB of memory or more.

**Step 1. Install Docker Desktop**

1. Download it from <https://www.docker.com/products/docker-desktop>. Choose **Apple chip**
   or **Intel chip** to match your Mac (Apple menu → **About This Mac** tells you which).
   Or, if you use Homebrew: `brew install --cask docker`.
2. Open the downloaded file and drag **Docker** into **Applications**.
3. Open **Docker** from Applications. Accept the agreement and give your password when it
   asks to install its helper. Signing in is not required.
4. Wait until the whale icon in the menu bar stops animating and the window says **Engine
   running**.

OrbStack and Colima also work, as long as the `docker` command is available.

**Step 2. Check that Docker works**

Open **Terminal** (Spotlight → "Terminal") and run:

```bash
docker version
docker compose version
docker run --rm hello-world
```

`docker version` must show a **Client** and a **Server**, and `hello-world` must print
"Hello from Docker!".

**Step 3. Get docmd and start it (Route A)**

1. Download the file named like `docmd-0.1.0-macos-arm64.zip` and double-click it to unzip.
2. Open the folder and double-click **Start docmd.command**.
3. The first time, macOS may say the file is from an **unidentified developer** (it does
   this for anything downloaded or emailed). Right-click the file, choose **Open**, then
   click **Open**. You only need to do this once.
4. A Terminal window opens. The first time it says **"Loading docmd…"** (one to two minutes).
   If Docker is not running, the launcher opens it and waits. When it says **"docmd is
   running at http://localhost:8080"** your browser opens on the page.

Double-click **Stop docmd.command** when you are finished.

*Route B, the registry*, is described next.

### 2.4 Route B: deploy from the registry

This route downloads the image from Docker Hub, so it needs internet access the first time,
and it needs the image to have been published (see [CI/CD](#4-cicd-for-maintainers)). The
same commands work on Windows (PowerShell) and macOS (Terminal), except where marked.

**1. Make a folder with the compose file and a settings file.**

You need two things in one folder: `compose.yaml` and a small `.env` settings file that says
which image to pull. Get `compose.yaml` from the repository (open the file on GitHub and
choose **Raw**, or clone the repository)  or copy it out of any release bundle or starter zip.

Windows (PowerShell):

```powershell
mkdir C:\docmd
cd C:\docmd
# put compose.yaml in this folder, then:
Set-Content -Path .env -Value "DOCMD_IMAGE_REPO=docker.io/deneasta/docmd","DOCMD_VARIANT=lite"
```

macOS (Terminal):

```bash
mkdir ~/docmd && cd ~/docmd
# put compose.yaml in this folder, then:
printf 'DOCMD_IMAGE_REPO=docker.io/deneasta/docmd\nDOCMD_VARIANT=lite\n' > .env
```

If the Docker Hub repository is **private**, run `docker login` first and sign in with an
account (or access token) that can read it.

**2. Pull and start.**

```bash
docker compose pull
docker compose up -d --no-build
docker compose ps
```

`docker compose ps` should show `docmd` as **healthy** within about 20 seconds. Then open
<http://localhost:8080>. The image that is used is `<DOCMD_IMAGE_REPO>:<tag>`, where the tag
defaults to the variant (`lite` or `full`).

**Pinning a version.** The moving tags `lite` and `full` always point at the latest release.
To stay on a specific release, add `DOCMD_IMAGE_TAG=0.1.0-lite` (or `0.1.0-full`) to `.env`.

### 2.5 Check that it works

Do these in order. If a step fails, stop and see [Troubleshooting](#38-troubleshooting).

1. **The container is healthy.** In the docmd folder run `docker compose ps`. The status
   column must say `healthy`. (Route A launchers report this for you.)
2. **The health endpoint answers.**
   - Windows (PowerShell): `Invoke-RestMethod http://localhost:8080/healthz`
   - macOS: `curl -s http://localhost:8080/healthz`

   Either must show `status` / `{"status":"ok"}`.
3. **The page loads.** Open <http://localhost:8080>. You should see the docmd page with a
   dashed drop zone and an **Engine** selector.
4. **A conversion works.** Drop a small Word, PDF or text file on the drop zone. The row
   should turn green with "Converted in … s". Click **Preview** to see the Markdown, then
   **Download**.
5. **It is locked to this computer.** From another computer on the network,
   `http://<this computer's address>:8080` must **not** answer (unless you deliberately
   [shared it](#27-sharing-with-other-computers)).

*Optional, if you have the repository:* the smoke test converts every sample file and checks
the results. On macOS run `./scripts/smoke.sh`; on Windows run
`powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1`. Every line must say `PASS`.

### 2.6 The full version (scanned documents and complex PDFs)

The standard ("lite") version reads text-based documents. The **full** version adds
[Docling](https://github.com/docling-project/docling): it reads scanned PDFs and images
(PNG, JPEG, TIFF) with OCR, keeps table structure and reading order in complex PDFs, and
uses it automatically for PDFs. It is several times larger and slower (seconds per page, not
a fraction of a second), is about 4 GB on disk, and needs about 6 GB of memory.

- **Route A:** ask for the full bundle (`...-full.zip`). It is already set up for the full
  version. To switch an existing lite installation instead, use the full bundle's files.
- **Route B:** set these two lines in `.env`, then run `docker compose pull` and
  `docker compose up -d --no-build`:

  ```
  DOCMD_VARIANT=full
  DOCMD_MEM_LIMIT=6g
  ```

On Windows, Docker Desktop must be allowed that much memory: see
[Troubleshooting](#38-troubleshooting) ("Large documents fail on Windows"). OCR works for
English text; other languages are not set up. The models are inside the image and nothing is
downloaded when documents are converted. Their licences are in
[`licenses/THIRD-PARTY-MODELS.md`](../licenses/THIRD-PARTY-MODELS.md).

### 2.7 Sharing with other computers

By default docmd answers only on the computer it runs on. To share it on a **trusted office
network** put these in `.env` and restart (`docker compose up -d`):

```
DOCMD_BIND_HOST=0.0.0.0
DOCMD_AUTH_USER=choose-a-username
DOCMD_AUTH_PASSWORD=choose-a-long-password
```

Always set both the username and the password when you do this. Others then use
`http://<this computer's address>:8080` and are asked to sign in. Traffic is plain HTTP, so
the password is not encrypted on the network: use this only on a network you trust, or put a
reverse proxy that provides HTTPS in front of it. Windows asks once whether to allow the
connection through the firewall: choose **Private networks** only.

---

## 3. Operations

All commands below are run in the **docmd folder** (the one with `compose.yaml`), in
PowerShell on Windows or Terminal on macOS. The container is named `docmd-docmd-1`.

### 3.1 Everyday commands

| What you want | Command |
|---|---|
| Start (Route A) | Double-click **Start docmd** |
| Stop (Route A) | Double-click **Stop docmd** |
| Start (any route) | `docker compose up -d --no-build` |
| Stop | `docker compose down` |
| Restart | `docker compose restart` |
| Is it running and healthy? | `docker compose ps` |
| Health check | `docker inspect --format "{{.State.Health.Status}}" docmd-docmd-1` |
| Follow the logs | `docker compose logs -f --tail 100` |
| Memory and CPU use | `docker stats --no-stream` |
| Which version is running? | Windows: `Invoke-RestMethod http://localhost:8080/api/info`; macOS: `curl -s http://localhost:8080/api/info` (shows the version, the variant and the limits) |
| Apply a change made in `.env` | `docker compose up -d --no-build` (this recreates the container) |

The container restarts by itself after a crash and when Docker Desktop starts, unless you
stopped it with `docker compose down`.

### 3.2 Settings reference

Settings live in a file named `.env` in the docmd folder. The Route A launchers create it from
`.env.example` the first time; delete a line (or comment it out with `#`) to go back to its
default. After editing, run `docker compose up -d --no-build`.

| Setting | Default | What it does |
|---|---|---|
| `DOCMD_PORT` | `8080` | The port on this computer. Change it if something else uses 8080, then open that port. |
| `DOCMD_VARIANT` | `lite` | `lite` or `full` (see [2.6](#26-the-full-version-scanned-documents-and-complex-pdfs)). |
| `DOCMD_MEM_LIMIT` | `2g` | Memory limit for the container. Use `6g` for the full version. |
| `DOCMD_BIND_HOST` | `127.0.0.1` | `127.0.0.1` means this computer only. `0.0.0.0` shares it on the network (set the two sign-in settings too). |
| `DOCMD_AUTH_USER`, `DOCMD_AUTH_PASSWORD` | off | If **both** are set, the page and API ask for this username and password. |
| `DOCMD_MAX_UPLOAD_MB` | `50` | Largest single file accepted. |
| `DOCMD_MAX_BATCH_FILES` | `20` | Most files accepted in one batch request. |
| `DOCMD_MAX_UNZIPPED_MB` | `500` | Largest allowed size of a Word, PowerPoint, Excel or similar file once unpacked. |
| `DOCMD_TIMEOUT_S` | `120` (lite), `300` (full) | Time allowed for one conversion before it is stopped. |
| `DOCMD_MAX_CONCURRENT` | `2` | Conversions running at once. Others wait up to 30 seconds, then get a "busy" answer. |
| `DOCMD_DEFAULT_PDF_ENGINE` | `markitdown` (lite), `docling` (full) | Which engine "Auto" uses for PDFs. |
| `DOCMD_LOG_LEVEL` | `INFO` | How much is logged. |
| `DOCMD_LOG_FILENAMES` | `false` | Whether original file names appear in the logs. |
| `DOCMD_WORKER_MEM_MB` | off | Optional memory cap per conversion. Leave it **off**: a low value (for example 2048) makes the full version fail. |
| `DOCMD_IMAGE_REPO` | `docmd` | Advanced. Where to pull the image from, for [Route B](#24-route-b-deploy-from-the-registry), e.g. `docker.io/<user>/docmd`. |
| `DOCMD_IMAGE_TAG` | the variant | Advanced. Pins an exact image tag, e.g. `0.1.0-lite`. |

Every setting is also described, with its rationale, in `docs/DESIGN.md` section 5.

### 3.3 Logs, health and reference codes

- **Health.** The container reports itself healthy when its `/healthz` page answers. Docker
  checks every 30 seconds and shows the result in `docker compose ps`.
- **Logs.** `docker compose logs --tail 200`. Every line is JSON and holds metadata only:
  time, request id, file extension, size, engine, duration and outcome. Document content is
  never logged, and file names only if you set `DOCMD_LOG_FILENAMES=true`.
- **Reference codes.** When a conversion fails, the row on the page shows what went wrong and
  a **Reference** (for example `1b8d9629c77f`). Whoever looks after docmd can find that
  request: Windows `docker compose logs | Select-String 1b8d9629c77f`, macOS
  `docker compose logs | grep 1b8d9629c77f`. The same code is in the `X-Request-Id` header
  of every response and in the `_report.json` of batch downloads.
- **Reporting a problem.** Send the reference code, the time, the file type and size (not the
  file, if it is confidential), and the output of `docker compose ps`.

### 3.4 Updating and rolling back

docmd keeps no data, so updating means replacing the program and nothing else: your settings
stay in `.env`.

**Route B (registry):**

```bash
docker compose pull
docker compose up -d --no-build
```

To go back to a previous release, set `DOCMD_IMAGE_TAG` to its tag (for example
`0.1.0-lite`) in `.env` and run the two commands again. Remove the line to follow the latest
release again.

**Route A (release bundle):** the launcher only loads the image from the bundle when the
image is *missing*, so after unzipping a newer bundle you must replace the image yourself:

1. Double-click **Stop docmd** (or run `docker compose down`).
2. Unzip the new bundle into a **new folder**, and copy your old `.env` into it if you changed
   any settings.
3. In the new folder open PowerShell / Terminal and load the new image:

   ```bash
   docker load -i docmd-lite-amd64.tar          # Windows. Mac: docmd-lite-arm64.tar. Full: docmd-full-<arch>.tar
   ```

4. Double-click **Start docmd** in the new folder.

Keep the previous bundle until you are sure the new one works; rolling back is the same
procedure with the old bundle.

### 3.5 Resource use

- Idle, docmd uses about 125 MB of memory (lite). A conversion adds a few hundred MB for its
  short life; the full version uses about 1.5 GB for a page or two and 2.5 GB for 20 pages.
- At most `DOCMD_MAX_CONCURRENT` (default 2) conversions run at once. A further request waits
  up to 30 seconds and then receives a "busy" message, so the computer cannot be overwhelmed.
- Disk: the lite image is about 0.9 GB and the full image about 3.6–3.9 GB. docmd stores no
  documents. To see Docker's total use run `docker system df`.
- Windows only: Docker Desktop runs inside WSL 2, which by default may take up to half of
  the computer's memory. See [Troubleshooting](#38-troubleshooting) to change that.

### 3.6 Data, backups and security

- **No data to back up.** Documents are processed in a private temporary folder that is
  deleted after each request. Nothing is stored in the container or on the computer. Keep
  your `.env` (it holds your settings and, if you set it, the sign-in password).
- **Local by default.** The page is served only to this computer. Sharing needs
  `DOCMD_BIND_HOST=0.0.0.0` plus a username and password ([2.7](#27-sharing-with-other-computers)).
- **No outbound traffic.** docmd makes no network calls when converting; the full version's
  OCR models are inside the image. You can test this: stop docmd and run it with Docker's
  `--network none` option.
- **Hardened container.** It runs as an ordinary user, with a read-only filesystem, all
  Linux capabilities removed, and limits on memory and processes.
- **The `.env` file may contain a password** in plain text. Do not share the folder or send
  the file by email. It is excluded from git.

### 3.7 Uninstalling

1. Stop docmd: **Stop docmd**, or `docker compose down`.
2. Remove the image to free the disk space:
   - Route A: `docker rmi docmd:lite` (or `docmd:full`)
   - Route B: `docker rmi docker.io/deneasta/docmd:lite`
3. Delete the docmd folder.
4. If you no longer need Docker: remove **Docker Desktop** with the Windows *Apps & features*
   list or by dragging it to the Bin on a Mac.

### 3.8 Troubleshooting

| Problem | What to do |
|---|---|
| `docker version` shows no **Server**, or "Docker is not running" | Open Docker Desktop and wait until it says **Engine running**, then try again. The launchers also try to open Docker for you. |
| Windows: "WSL 2 is not installed" / Docker Desktop will not start | Open **PowerShell as administrator**, run `wsl --install`, restart. Then `wsl --update`. |
| Windows: Docker Desktop reports "Virtualization support not detected" | Virtualization is switched off in the firmware. Enable Intel VT-x / AMD-V / SVM (see [2.2](#22-windows-11-step-by-step)). On a managed laptop your IT team may need to do this. |
| Windows: "Access denied" / permission error running `docker` | Your account must be in the **docker-users** group (ask an administrator), then sign out and back in. |
| Windows says "Windows protected your PC" | Click **More info**, then **Run anyway**. Windows does this for downloaded files. |
| macOS says the file is from an unidentified developer | Right-click the file, choose **Open**, then **Open**. Needed once, for files that arrived by download or email. |
| The port is already in use (a message mentions "port is already allocated" or "address already in use") | Edit `.env` and change `DOCMD_PORT=8080` to another number such as `8081`; open `http://localhost:8081`. To find what holds 8080: Windows `netstat -ano \| findstr :8080`, macOS `lsof -i :8080`. If there is no `.env`, copy `.env.example` to `.env` (on a Mac press `Command`+`Shift`+`.` in Finder to show files whose names start with a dot). |
| The launcher says the image file is missing | You did not unzip the whole bundle, or `docmd-lite-*.tar` is not next to the launcher. Unzip everything into one folder and try again. |
| Route B: `pull access denied` or `not found` | Check `DOCMD_IMAGE_REPO` and the tag. For a private repository run `docker login` first. Check the image exists: `docker buildx imagetools inspect docker.io/<user>/docmd:lite`. |
| The container is `unhealthy` or keeps restarting | `docker compose logs --tail 100`. Look for an error near the start. |
| A conversion says "needs more memory" | The document is too large for the memory limit. Raise `DOCMD_MEM_LIMIT` (and on Windows the WSL 2 memory, below), or try a smaller file. |
| A conversion says "stopped after N seconds" | Try a smaller or simpler file, or raise `DOCMD_TIMEOUT_S`. |
| "The server is busy" | Too many conversions at once. Wait a moment and try again. |
| Large documents fail on Windows | Docker Desktop on Windows is limited by WSL 2 memory. Open Notepad and save a file named `.wslconfig` in your user folder (`%UserProfile%`) with the lines `[wsl2]` and `memory=8GB`, then run `wsl --shutdown` and restart Docker Desktop. The default is enough for the lite version; the full version needs at least 6 GB. |
| Windows asks about the firewall | Only happens when docmd is shared with other computers. Allow **Private networks** only. |
| A corporate proxy or antivirus blocks Docker | Ask your IT team to allow Docker Desktop and the registry (`docker.io` / `registry-1.docker.io`) for Route B. Route A needs no network access after the zip is downloaded. |
| The full version fails every time | Make sure `DOCMD_WORKER_MEM_MB` is **not** set in `.env`, and that `DOCMD_MEM_LIMIT=6g` and WSL 2 has at least 6 GB. |
| A conversion fails and you do not know why | The row shows a **Reference** code. Find it in the logs ([3.3](#33-logs-health-and-reference-codes)) and send it with the details listed there. |

---

## 4. CI/CD (for maintainers)

Two GitHub Actions workflows in `.github/workflows/` keep the code healthy and publish the
images. Nothing sensitive is stored in the repository.

### 4.1 The pipelines at a glance

**CI** (`ci.yml`), on every pull request and every push to `main`. It uses no secrets, so it is
safe for pull requests from forks. Lint runs first, so a quick failure (a lint error) does not
spend minutes on the slower jobs; if it passes, the three jobs after it run **in parallel**:

```
 lint ──┬──► Tests (ubuntu-latest)
        ├──► Tests (windows-latest)   informational
        └──► Image smoke test (lite)
```

If the Linux tests fail, the Windows tests and the image test still run to completion (only a
lint failure skips them): that is the price of finishing sooner when everything passes.

| Stage | Job | What it checks |
|---|---|---|
| 1 | **Lint and format** | Runs the git hooks in `.pre-commit-config.yaml` over the whole tree, for both stages: `ruff check`, `ruff format --check`, `uv lock --check`, `shellcheck` and `gitleaks` on the staged changes (commit stage), `hadolint`, `actionlint`, `docker compose config` (push stage) and `gitleaks` over the whole git history (the `manual` stage, which only CI runs). The rules live only in that file; see [section 9](#9-git-hooks-lint-before-commit-and-push) |
| 2 | **Tests (ubuntu-latest)** | The whole `pytest` suite on Linux. Required. |
| 2 | **Tests (windows-latest)** | The same suite on Windows. Informational for now: a failure is shown on this job but does not fail the run or stop the image test. Make it required by removing `continue-on-error: true` from the job once it has been seen green. |
| 2 | **Image smoke test (lite)** | Builds the lite image, starts it through `compose.yaml` with its real hardening, checks it runs as a non-root user with a read-only filesystem and dropped capabilities, and runs `scripts/smoke.sh` against it (every sample file, a batch and a bundle). |

A new commit always starts a fresh run of every stage. GitHub's **Re-run failed jobs** button (or
`gh run rerun <run-id> --failed`) re-runs only the failed jobs and the ones skipped after them,
on the *same* commit: that helps with a flaky runner or a network blip, not with a code fix.
Skipping tests whose code did not change between commits is deliberately not done, because it
can hide a regression.

**CD** (`cd.yml`), on a version tag (`v0.1.1`) or run by hand.

There are no macOS or Windows container images: a Mac runs `linux/arm64` and Windows (via
WSL 2) runs `linux/amd64`. CD therefore builds both **variants** (`lite`, `full`) for both
**architectures** and publishes each variant as **one multi-architecture tag**; each computer
pulls the matching one automatically.

```
 tag v0.1.1 ──► prepare ──► build (4 jobs, native runners) ──► merge (2 jobs)
                 │            lite/amd64   lite/arm64            lite ─► tags: lite, 0.1.1-lite, latest
                 │            full/amd64   full/arm64            full ─► tags: full, 0.1.1-full
                 │             each: build → test → push UNTAGGED
                 └─ checks the tag matches the version in pyproject.toml
```

1. **prepare** reads the version from `pyproject.toml`, fails if the tag does not match it, and
   decides whether to push. When it is going to push, it also **requires that CI passed on this
   exact commit**: if CI is still running it waits (up to 25 minutes), and if CI failed or never
   ran it stops with a message. A manual dry run skips this check.
2. **build** runs four jobs, one per variant and architecture, each on a native runner (no
   slow emulation). Each builds the image, **tests it** with `scripts/ci-image-test.sh`
   (the same checks as CI, and for `full` also converts the OCR samples with networking
   switched off), and only if that passes pushes it to the registry **untagged** (by digest),
   so nobody can pull it yet.
3. **merge** runs **only if every build job passed**. It creates the tags and checks that each
   one holds both architectures. If any variant or architecture fails, no tag moves and users
   keep the previous release.
4. **release** runs only for a real version tag (never a manual run), after **merge**. It builds
   `docmd-<version>-starter.zip` (lite, pinned to `<version>-lite`) and
   `docmd-<version>-starter-full.zip` (pinned to `<version>-full`, with OCR) with
   `scripts/make-starter.sh`, and attaches both with one `SHA256SUMS` file to a GitHub Release
   named after the tag. Lite is the default download; the README points to the full zip for scans.
   Users can still switch an installed copy by editing `.env` ([3.4](#34-updating-and-rolling-back)). It is the only job with `contents: write`, and it holds no registry credentials. The
   README links to the latest release, so the download is always the newest starter zip.

### 4.2 One-time setup

Registry details live in GitHub's settings, in two kinds of place:

| Kind | Name | Value | Why there |
|---|---|---|---|
| Repository **variable** | `REGISTRY` | `docker.io` (the default) | Not sensitive |
| Repository **variable** | `IMAGE_NAME` | `deneasta/docmd` (lower case) | Not sensitive |
| Repository **variable** (optional) | `ARM64_RUNNER` | a runner label, if you do not want the default `ubuntu-24.04-arm` | Not sensitive |
| **Secret** in the `release` environment | `REGISTRY_USERNAME` | your Docker Hub user name | Credential |
| **Secret** in the `release` environment | `REGISTRY_PASSWORD` | a Docker Hub **access token** | Credential |

GitHub has no separate vault: secrets scoped to an **environment** are the right place. An
environment can also restrict which tags may use the secrets and require a reviewer's
approval. A pull request from a fork cannot reach them.

**Step 1. Create a Docker Hub access token.** Docker Hub → your avatar → **Account settings** →
**Personal access tokens** → **Generate new token**. Give it a name such as `docmd-ci` and the
**Read & Write** permission (not Delete). Copy the token now; it is shown only once. (A token
is safer than your password and can be revoked on its own.)

**Step 2. Create the `release` environment.** On GitHub: repository → **Settings** →
**Environments** → **New environment** → name it exactly `release`. Recommended: under
**Deployment branches and tags** choose **Selected branches and tags** and add the tag rule
`v*` (and the branch `main` if you want to publish from it manually). Optionally add
**Required reviewers** if you want an approval before each publish.

**Step 3. Add the variables and secrets.** In the same repository settings:
**Secrets and variables → Actions → Variables** for `REGISTRY` and `IMAGE_NAME`; then in the
**release** environment add the secrets `REGISTRY_USERNAME` and `REGISTRY_PASSWORD`. Or, with
the [GitHub CLI](https://cli.github.com/) (`gh auth login` first):

```bash
gh variable set REGISTRY --body docker.io
gh variable set IMAGE_NAME --body deneasta/docmd
gh api --method PUT repos/OWNER/REPO/environments/release        # creates the environment
gh secret set REGISTRY_USERNAME --env release --body deneasta
gh secret set REGISTRY_PASSWORD --env release                   # prompts: paste the token
```

(Replace `OWNER/REPO` with this repository, for example `nebupm/docmd`.)

**GitHub Container Registry instead of Docker Hub.** Set `REGISTRY` to `ghcr.io` and
`IMAGE_NAME` to `owner/docmd` (lower case). Leave the two secrets unset: the workflow then
uses the built-in `GITHUB_TOKEN`, so nothing needs to be stored.

**Step 4. Optional but recommended: protect `main`.** Under **Settings → Branches**, add a rule
for `main` that requires the checks **Lint and format**, **Tests (ubuntu-latest)** and
**Image smoke test (lite)** to pass before merging.

### 4.3 Doing a dry run first

A manual run builds and tests all four images but **pushes nothing**. Use it to confirm the
setup before the first release:

```bash
gh workflow run cd.yml          # dry run on the default branch
gh run watch                    # follow it
```

Or in the browser: **Actions → CD → Run workflow**, leaving **Push the images** unticked.

### 4.4 Publishing a release

**Day-to-day changes versus releases.** Merging to `main` is not releasing. Only pushing a tag
`v<version>` publishes: CD runs on version tags or by hand, never on a merge. So small changes
can be merged as often as you like, and a release is cut when enough has accumulated:

1. Work on a branch and test it locally first: `scripts/run-tests.sh lint unit ui pdf`, plus the
   stages for what you touched ([8.9](#89-before-you-push)). To try the real thing, run
   `docker compose build && docker compose up -d && ./scripts/smoke.sh`, or run from source
   ([section 5](#5-running-from-source-and-development)).
2. Push the branch and open a pull request. The git hooks ([section 9](#9-git-hooks-lint-before-commit-and-push))
   run on your commit and push, and CI runs on the pull request.
3. Merge it. CI runs again on `main`. **Nothing is published**, the version in `pyproject.toml`
   does not change, and people using the starter zip stay on the last released version, because
   its `.env` pins `<version>-<variant>`.
4. When you want to ship what has accumulated, follow the steps below. Optionally rehearse first
   with a manual CD run ([4.3](#43-doing-a-dry-run-first)), which builds and tests all four
   images but pushes nothing.

Releasing, step by step:

1. Make sure everything you want released is already merged into `main` and that CI is green on it.
2. **Prepare the release on a branch** (the script refuses to run on `main`):

   ```bash
   git switch -c release/0.1.1
   scripts/release-tag.sh prepare 0.1.1
   ```

   It shows the version being replaced (`0.1.0 → 0.1.1`) and asks `Proceed? [y/N]` before it
   changes anything. On `y` it sets `version` in `pyproject.toml`, runs `uv lock`, commits both
   files as `Release 0.1.1`, and pushes **the branch** (never `main`). It does not create the tag.
3. **Open a pull request and merge it** as usual (`gh pr create --fill`, or on GitHub). CI runs on
   the merge commit on `main`; wait for it to pass.
4. **Tag the merged commit** from `main`:

   ```bash
   git switch main && git pull
   scripts/release-tag.sh tag
   ```

   It reads the version from `pyproject.toml`, shows it next to the last release tag, checks
   that CI passed on this commit (`--skip-ci-check` leaves that to CD's own gate), asks
   `Proceed? [y/N]`, creates the annotated tag `v0.1.1` and pushes **only the tag**, which
   starts CD.

   The tag is created after the merge, not on the branch, because a merge produces a commit on
   `main` that is not the one from your branch; CI and CD's gate look at the commit on `main`, and
   CD compares the tag with `pyproject.toml` at that commit.

   Both steps refuse to start if something is off (not `X.Y.Z` or not a higher version, wrong
   branch, uncommitted changes, out of step with the remote, tag already exists, CI not green)
   and change nothing before the prompt. If a push fails part-way, the script prints the command
   to finish; it never deletes or resets anything itself.

5. Watch **Actions → CD**. The lite images take roughly 5–10 minutes; the full images take
   longer (about 15–25 minutes) because they download PyTorch and the OCR models.

**Publishing a version that was tagged before CD existed** (such as `v0.1.0`): the tag
predates the workflow, so pushing it does nothing. Publish it by running CD by hand from
`main` with pushing switched on (this works only while `main` still has that version):

```bash
gh workflow run cd.yml --ref main -f push=true
```

Manual pushing is only accepted from `main` or a version tag. A manual run is not on a tag, so it
publishes the images but **not** the GitHub Release. For `v0.1.0`, create the release yourself:

```bash
scripts/make-starter.sh docker.io/deneasta/docmd 0.1.0
cd release && shasum -a 256 docmd-0.1.0-starter.zip > SHA256SUMS && cd ..
gh release create v0.1.0 release/docmd-0.1.0-starter.zip release/SHA256SUMS --title "docmd 0.1.0" \
  --notes "Download docmd-0.1.0-starter.zip and follow the README."
```

Before that, make sure the Docker Hub repository `deneasta/docmd` is **public**, so users can pull
without logging in. (Docker Hub: repository → Settings → Visibility.)

### 4.5 What gets published

For `IMAGE_NAME=deneasta/docmd` and version `0.1.1`:

| Tag | What it is |
|---|---|
| `docmd:lite` | The latest lite release (moves with each release) |
| `docmd:full` | The latest full release |
| `docmd:0.1.1-lite`, `docmd:0.1.1-full` | Exact, immutable-by-convention releases, for pinning and rollback |
| `docmd:latest` | Same as `lite` |

Each tag is a multi-architecture manifest holding `linux/amd64` and `linux/arm64`. Check one:

```bash
docker buildx imagetools inspect docker.io/deneasta/docmd:lite
```

The run's summary page lists the tags that were published. For a version tag, the **GitHub
Release** also carries `docmd-<version>-starter.zip`, `docmd-<version>-starter-full.zip` and
`SHA256SUMS`.

### 4.6 Running the same checks yourself

Everything CI runs can be run locally before pushing:

```bash
uv sync --frozen
uv run ruff check . && uv run ruff format --check .
uv lock --check
uv run pytest -q
shellcheck scripts/*.sh scripts/*.command   # needs shellcheck (brew install shellcheck)
# or run every lint check exactly as CI does (needs Docker for the push stage):
uvx pre-commit run --all-files && uvx pre-commit run --all-files --hook-stage pre-push

docker compose build                          # build the lite image
scripts/ci-image-test.sh lite                 # the CI/CD image test (use `full` for the full image)
```

`scripts/ci-image-test.sh` uses its own compose project name and port (18080), so it does not
disturb a docmd you already have running. `scripts/run-tests.sh` runs these in named stages and
explains them: see [section 8](#8-running-the-tests).

### 4.7 CI/CD troubleshooting

| Symptom | Cause and fix |
|---|---|
| `tag v… does not match the version … in pyproject.toml` | Tag and `version` must agree exactly. Fix `pyproject.toml` (and run `uv lock`) or tag again. |
| `set the repository variable IMAGE_NAME` / `IMAGE_NAME must be lower case` | Add the variable ([4.2](#42-one-time-setup)); Docker names must be lower case, like `myuser/docmd`. |
| `unauthorized: incorrect username or password` | Wrong `REGISTRY_USERNAME`, or the token is wrong, revoked or read-only. Create a new Read & Write token and update the secret. |
| `denied: requested access to the resource is denied` | The Docker Hub namespace in `IMAGE_NAME` is not one your account can write to. |
| The arm64 jobs wait forever or fail to start | The `ubuntu-24.04-arm` runner is unavailable to your account. Set the `ARM64_RUNNER` variable to a label you do have (for example a larger runner), or check your plan's minutes for private repositories. |
| A build job is waiting for approval | The `release` environment has required reviewers. Approve it on the run page, or remove the rule. |
| The tests pass in CI but a tag was not created | `merge` runs only if every build job passed. Open the failed job: no tag moved, and nothing was published under a tag. Untagged digests left behind are harmless. |
| `full` runs out of disk space | The full image is about 4 GB plus layers; hosted runners have limited free space. Re-run, or free space before the build. |
| Windows test job fails in CI | It is informational. Read the log, fix or skip the test, then remove `continue-on-error: true` from the `test-windows` job in `ci.yml`. |
| CD stops at "Require a passing CI run for this commit" | CI did not pass on the tagged commit, or no CI run was found for it (CI runs on pushes to `main` and on pull requests, so the commit must have been pushed to `main`). Open the run links it prints, fix the problem, push, and tag the new commit. If CI was merely slow, wait for it to finish and use **Re-run failed jobs** on the CD run. |
| `Could not read the CI runs from GitHub` / `HTTP 403` | The token could not read workflow runs. The `prepare` job needs `actions: read` (it is set in `cd.yml`); check that nobody removed it, and that the organisation does not restrict the default token. |
| The Linux tests, Windows tests and image test are all "skipped" | Lint failed, which gates them. Fix lint first; they run again on the next push. |

---

## 5. Running from source and development

Requires Docker with Compose v2 (or Podman) to run it, and Python 3.12 with
[uv](https://docs.astral.sh/uv/) to develop it.

```bash
docker compose build
docker compose up -d        # open http://localhost:8080
./scripts/smoke.sh          # optional: converts every test fixture
docker compose down
```

`scripts/start-mac.command` and `scripts/start-windows.bat` do the same and open the
browser (and build the image if there is no bundled image file).

```bash
uv sync                                                     # install dependencies
uv run pytest -q                                            # tests (or: scripts/run-tests.sh, section 8)
uv run ruff check . && uv run ruff format .                 # lint and format
uv run uvicorn docmd.main:create_app --factory --port 8080  # run without a container
uv run python tests/make_fixtures.py                        # regenerate the test fixtures
```

The Docling engine is optional. To run its real-engine tests (they skip otherwise):

```bash
uv sync --extra docling                                          # installs Docling and PyTorch
uv run docling-tools models download layout tableformer rapidocr # about 400 MB, once
uv run pytest -q
```

Without the models, Docling reports itself unavailable and never downloads anything on its
own.

Release bundles (for someone without a build environment):

```bash
scripts/make-release.sh windows          # release/docmd-<version>-windows-amd64.zip
scripts/make-release.sh macos            # release/docmd-<version>-macos-arm64.zip
scripts/make-release.sh windows full     # the full version
```

Every script, with its arguments and settings, is described in [section 7](#7-script-reference).

Design, API, security model and decisions are in `docs/DESIGN.md`; the phased plan, acceptance
criteria and measured results are in `docs/PLAN.md`.

## 6. Privacy and security

- No outbound network calls at runtime. Fonts and all UI assets are served from the app itself.
- Nothing is stored: each request uses a private temporary folder that is deleted afterwards.
- The container runs as a non-root user with a read-only filesystem and no extra capabilities.
- Document content is never logged. File names are logged only when `DOCMD_LOG_FILENAMES=true`.
- The fonts (Atkinson Hyperlegible Next and Mono) are licensed under the SIL Open Font
  License; the licence text is in `src/docmd/static/fonts/`. The OCR and layout models in the
  full image have their own licences, listed in `licenses/THIRD-PARTY-MODELS.md`.

## 7. Script reference

Everything in `scripts/`, in one place. Run them from the repository root unless noted. "Local"
means the script changes nothing outside this computer; the two exceptions are marked.

| Script | Who runs it | What it does | Reaches outside this computer? |
|---|---|---|---|
| [`start-*` / `stop-*`](#71-launchers-start-and-stop) | End users (double-click) | Start and stop docmd | Only to download the image, if `.env` names a registry |
| [`smoke.sh`, `smoke.ps1`](#72-smoke-tests) | Maintainers | Posts every test fixture to a running docmd | No (your own instance) |
| [`build-image.sh`](#73-building-and-exporting-images), [`export-image.sh`](#73-building-and-exporting-images) | Maintainers | Build an image for one platform; export it as a tar file | No |
| [`make-release.sh`](#74-making-the-downloads), [`make-starter.sh`](#74-making-the-downloads) | Maintainers | Build the offline bundle and the starter zip | No |
| [`ci-image-test.sh`](#75-testing-an-image-and-the-ci-gate) | Maintainers, CI, CD | Start a built image with its real hardening and check it | No |
| [`require-ci-green.sh`](#75-testing-an-image-and-the-ci-gate) | CD, `release-tag.sh` | Check that CI passed on a commit | **Reads** from GitHub |
| [`lint-docker.sh`](#78-lint-checks-that-need-docker) | Git hooks (push stage), CI | Run `hadolint`, `actionlint`, `docker compose config` with pinned tool images | Only to pull the tool image the first time |
| [`run-tests.sh`](#77-running-the-tests) | Maintainers | Run the tests in named stages, printing each command | No (only what a stage needs: Docker for `image`) |
| [`release-tag.sh`](#76-cutting-a-release) | Maintainers | Prepare a release branch, then tag the merged commit | **Pushes** a branch and a tag; the tag starts CD, which publishes |

### 7.1 Launchers: start and stop

| File | Platform |
|---|---|
| `scripts/start-mac.command`, `scripts/stop-mac.command` | macOS |
| `scripts/start-windows.bat`, `scripts/stop-windows.bat` | Windows |

These are what the **Start docmd** and **Stop docmd** shortcuts in a bundle or starter zip run.
Double-click them; there are no arguments.

**Start** does, in order: finds Docker (or Podman) and starts Docker Desktop if it is not running;
creates `.env` from `.env.example` if there is none; gets the image; runs
`docker compose up -d --no-build`; waits for `/healthz`; opens the browser. It gets the image
from the first of these that applies:

1. the registry, when `.env` sets `DOCMD_IMAGE_REPO` (it runs `docker compose pull`; the tag is
   `DOCMD_IMAGE_TAG`, default the variant),
2. the local image `docmd:<variant>`,
3. a bundled `docmd-<variant>-*.tar` (`docker load`),
4. building from the `Dockerfile`, if the source is present.

If docmd is already running it just opens the browser. **Stop** runs `docker compose down`.

Settings: `DOCMD_PORT`, `DOCMD_VARIANT`, `DOCMD_IMAGE_REPO` and `DOCMD_IMAGE_TAG` are read from
`.env`; set `DOCMD_NO_BROWSER=1` in the environment to skip opening the browser. The `.bat` files
must stay CRLF and ASCII-only, and cannot be run on a Mac (see `docs/PLAN.md` for the Windows
checklist).

### 7.2 Smoke tests

`scripts/smoke.sh` (macOS, Linux) and `scripts/smoke.ps1` (Windows PowerShell) post every file in
`tests/fixtures/` to a **running** docmd and check the result: valid files must return `200` with
Markdown, and the deliberately bad ones must be rejected with `415 unsupported_type`. What counts
as correct for scanned files depends on the image variant, which they read from `/api/info`.

```bash
./scripts/smoke.sh                          # http://127.0.0.1:8080
DOCMD_PORT=8081 ./scripts/smoke.sh          # another port
DOCMD_SMOKE_HOST=192.168.1.20 ./scripts/smoke.sh   # another host
DOCMD_AUTH_USER=u DOCMD_AUTH_PASSWORD=p ./scripts/smoke.sh   # when basic auth is on
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
$env:DOCMD_PORT = 8081; powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
```

Exit status `0` means every check passed. They need `curl` (`curl.exe` on Windows).

### 7.3 Building and exporting images

```bash
scripts/build-image.sh                       # this machine's platform, lite
scripts/build-image.sh linux/amd64 lite      # for a Windows (x86-64) machine
scripts/build-image.sh linux/arm64 full

scripts/export-image.sh linux/amd64 lite     # writes release/docmd-lite-amd64.tar
```

- `build-image.sh [platform] [variant]` builds with `docker buildx` and loads the result as
  `docmd:<variant>-<arch>` (for example `docmd:lite-amd64`), so an image for another architecture
  never replaces the `docmd:<variant>` that compose uses. Platform is `linux/amd64` or
  `linux/arm64` (default: this machine); variant is `lite` (default) or `full`.
- `export-image.sh <platform> [variant]` writes a tar file to `release/` (git-ignored) without
  loading anything locally. The tar carries the tag compose expects, `docmd:<variant>`, and the
  launchers `docker load` it on the target machine. The platform is required.

Both exit `2` on an unknown platform or variant. Building the `full` image downloads PyTorch and
the OCR models and takes a long time.

### 7.4 Making the downloads

```bash
scripts/make-release.sh windows [lite|full]  # release/docmd-<version>-windows-amd64[-full].zip
scripts/make-release.sh macos   [lite|full]  # release/docmd-<version>-macos-arm64[-full].zip

scripts/make-starter.sh <image> [version] [lite|full]
scripts/make-starter.sh docker.io/deneasta/docmd 0.1.0     # release/docmd-0.1.0-starter.zip
```

- `make-release.sh` builds the **offline bundle** for one OS: it calls `export-image.sh` and zips
  the image tar with `compose.yaml`, `.env.example`, that OS's launchers and a `README.txt`. It is
  built by hand and not published (the Windows bundle is about 200 MB). The staged `.env.example`
  selects the variant and memory limit and keeps the opt-in worker memory cap off.
- `make-starter.sh` builds the **starter zip** that users download from the GitHub Release: about
  12 KB, both operating systems, no image inside. Its `.env` sets `DOCMD_IMAGE_REPO=<image>` and
  pins `DOCMD_IMAGE_TAG=<version>-<variant>`. The version defaults to the one in
  `pyproject.toml` and must look like `0.1.0`. CD runs it for you on a version tag; run it by hand
  only for a release that CD did not create ([4.4](#44-publishing-a-release)).

Both write to `release/`, which is git-ignored, and exit `2` on bad arguments.

### 7.5 Testing an image and the CI gate

```bash
scripts/ci-image-test.sh lite        # needs the image docmd:lite (docker compose build)
scripts/ci-image-test.sh full        # needs docmd:full
DOCMD_CITEST_PORT=18081 scripts/ci-image-test.sh lite   # another port (default 18080)

scripts/require-ci-green.sh <40-character commit sha>
```

- `ci-image-test.sh <lite|full>` is the image test that CI and CD run. It starts the image
  through `compose.yaml` (so the real hardening applies) under its own project name
  `docmd-citest` and port `18080`, which leaves a docmd you already run alone. It waits for
  healthy, checks the container is locked down (non-root, read-only root, capabilities dropped,
  no-new-privileges, init, localhost-only port), runs `smoke.sh`, and for `full` also converts the
  OCR samples with networking off. It always tears down, and prints the container logs on failure.
  Exit `0` means every check passed.
- `require-ci-green.sh <sha>` asks GitHub (through the `gh` CLI, with `jq`) for the CI runs on that
  exact commit: it exits `0` when one passed, waits while one is queued or running or none exists
  yet, and exits `1` when all failed or the time ran out (`2` for a bad sha). CD runs it before
  publishing and `release-tag.sh tag` runs it before tagging. It needs `gh` to be logged in.
  Settings: `CI_WORKFLOW` (default `ci.yml`), `CI_WAIT_SECONDS` (default `1500`),
  `CI_POLL_SECONDS` (default `20`).

### 7.6 Cutting a release

> **This is the one script that publishes.** `prepare` pushes a branch. `tag` pushes a tag, and
> a tag starts the CD workflow, which publishes the images and the GitHub Release. Both show what
> they will do and ask `Proceed? [y/N]` first, and neither ever pushes `main`.

```bash
git switch -c release/0.1.1
scripts/release-tag.sh prepare 0.1.1         # on a branch, never on main
#   open a pull request, merge it, wait for CI on main
git switch main && git pull
scripts/release-tag.sh tag                   # tags the merged commit
scripts/release-tag.sh tag --skip-ci-check   # leave the CI check to CD's own gate
```

`prepare <version>` (`0.1.1` or `v0.1.1`) sets `version` in `pyproject.toml`, runs `uv lock`,
commits `Release <version>` and pushes the branch. `tag` takes the version from `pyproject.toml`,
checks CI, creates the annotated tag `v<version>` on the merged commit and pushes only the tag.
The full procedure, the reason for two steps, and what each step refuses to do are in
[4.4](#44-publishing-a-release).

### 7.7 Running the tests

```bash
scripts/run-tests.sh                        # lists the stages; runs nothing
scripts/run-tests.sh --list                 # every stage with the commands it runs
scripts/run-tests.sh lint unit ui pdf       # several stages, in this order
scripts/run-tests.sh all                    # lint, unit, ui, pdf, docling, then a summary
scripts/run-tests.sh image                  # build the lite image and test it (needs Docker)
scripts/run-tests.sh unit -- -k release_tag -x          # arguments after -- go to pytest
scripts/run-tests.sh docling --download-models          # fetch the Docling models (~400 MB)
scripts/run-tests.sh unit --dry-run         # print the commands without running them
```

Stages: `lint`, `hooks`, `unit`, `ui`, `pdf`, `docling`, `image`. Each command is printed before it runs
(`+ uv run pytest -q -rs`). A stage that cannot run because Node, Docker or the Docling models are
missing is reported as `NOT RUN` with the reason, and the exit status is 1, so a stage never passes
by doing nothing. Nothing is downloaded unless `--download-models` is given. Exit status `0` means
every stage passed; `2` means bad arguments. The full guide, including how to read the results, is
[section 8](#8-running-the-tests).

### 7.8 Lint checks that need Docker

```bash
scripts/lint-docker.sh hadolint      # the Dockerfile
scripts/lint-docker.sh actionlint    # the GitHub Actions workflows
scripts/lint-docker.sh compose       # compose.yaml is valid
```

The push-stage hooks call this script, so the tool versions are pinned in one place (the two
`*_IMAGE` lines at its top). If Docker is not installed or not running the check **fails** with a
message rather than passing by doing nothing. Exit status `2` means an unknown check name.

## 8. Running the tests

A guide to running, reading and choosing tests. Every command here is also what
`scripts/run-tests.sh` runs, and it prints each command before it runs it, so you can follow along
and then type the same thing yourself.

### 8.1 The short version

```bash
scripts/run-tests.sh                   # lists the stages and runs nothing
scripts/run-tests.sh --list            # the stages, with the exact commands each one runs
scripts/run-tests.sh lint unit ui pdf  # what to run before you push (see 8.9)
scripts/run-tests.sh all               # lint, unit, ui, pdf and docling, then a summary
scripts/run-tests.sh unit --dry-run    # show what would run, without running it
```

Needs [uv](https://docs.astral.sh/uv/) and a first `uv sync`. The stages below add Node, Docker
or the Docling models only when you ask for them, and a stage that cannot run says so (8.6).

### 8.2 The stages

| Stage | Command it runs | What it tells you |
|---|---|---|
| `lint` | `uvx pre-commit@4.7.0 run --all-files --show-diff-on-failure` (the commit-stage hooks: `ruff check`, `ruff format --check`, `uv lock --check`, `shellcheck`) | The code follows the style rules, the lockfile matches `pyproject.toml`, and the shell scripts have no common mistakes. The same file and version CI uses ([section 9](#9-git-hooks-lint-before-commit-and-push)). The first run downloads the hook tools. |
| `hooks` | `uvx pre-commit@4.7.0 run --all-files --hook-stage pre-push --show-diff-on-failure` (the push-stage hooks: `hadolint`, `actionlint`, `docker compose config`) | The Dockerfile, the workflows and `compose.yaml` pass their checks. Needs Docker running (`NOT RUN` otherwise). Not part of `all`. |
| `unit` | `uv run pytest -q -rs` | The whole test suite (about 400 tests). **Tests that need Docling or its models skip themselves**, so a pass here says nothing about the Docling engine (8.6). A minute or two. |
| `ui` | `uv run pytest -q -rs tests/test_ui.py tests/test_markdown_js.py` | The web page's source-level guarantees (layout, security rules, no inline script) and the Markdown parser behind the formatted Preview, which runs under **Node**. |
| `pdf` | `uv run pytest -q -rs tests/test_pdf_text.py` | The warning for PDFs whose pages hold no text. Seconds. |
| `docling` | `uv run --extra docling pytest -q -rs tests/test_docling.py` | The **real** Docling engine: OCR, table layout, and `&` coming out as `&`. Needs the models (8.5). The first run installs Docling and PyTorch into your environment, which is a large download. |
| `image` | `docker compose build`, `scripts/ci-image-test.sh lite` | The built lite image starts, is locked down (non-root, read-only, no capabilities) and converts every fixture. Minutes, and needs Docker running. Not part of `all`. |

Examples: after changing the page, `scripts/run-tests.sh ui`; after changing the PDF warning,
`scripts/run-tests.sh pdf`; after changing the Docling engine, `scripts/run-tests.sh docling`.
You can give several stages, in the order you want them: `scripts/run-tests.sh lint unit`.
`--dry-run` prints the commands and stops; `--list` does that for every stage.

### 8.3 What the commands are doing

- **`uv run`** runs a command inside the project's own environment (`.venv`), so the right
  versions of everything are used. `uv sync` first makes sure that environment is up to date.
- **`ruff check`** looks for mistakes and style problems (the rules are in `pyproject.toml`);
  **`ruff format --check`** reports files that are not formatted, without changing them. Fix
  both at once with `uv run ruff check --fix . && uv run ruff format .`.
- **`uv lock --check`** fails if `pyproject.toml` and `uv.lock` disagree, which CI also checks.
- **`pytest -q -rs`**: `-q` is quiet (one dot per passing test), and `-rs` adds a list of every
  skipped test with the reason, which is how you notice what did not really run.
- **`uvx pre-commit run --all-files`** is the `lint` stage: it runs the commit-stage git hooks over
  every file, using the same `.pre-commit-config.yaml` and pre-commit version as CI. The `hooks`
  stage adds `--hook-stage pre-push`, which runs the checks that need Docker (`hadolint` for the
  Dockerfile, `actionlint` for the workflows, `docker compose config`). To run one of those alone:

  ```bash
  scripts/lint-docker.sh hadolint
  scripts/lint-docker.sh actionlint
  scripts/lint-docker.sh compose
  ```

  See [section 9](#9-git-hooks-lint-before-commit-and-push).

### 8.4 Running less: one file, one test, one idea

Run these directly, or after `--` through the script (`scripts/run-tests.sh unit -- -k release_tag -x`;
only one pytest stage at a time).

```bash
uv run pytest tests/test_pdf_text.py                     # one file
uv run pytest tests/test_ui.py::test_new_files_go_to_the_top_of_the_list   # one test
uv run pytest -k "release_tag and prepare"               # tests whose name matches
uv run pytest -x                                         # stop at the first failure
uv run pytest --lf                                       # only what failed last time
uv run pytest -vv tests/test_ui.py                       # one line per test, full diffs
uv run pytest -s tests/test_runner.py                    # show print output as it happens
uv run pytest --durations=10                             # the ten slowest tests
uv run pytest --collect-only -q | tail -3                # list the tests, run none
uv run pytest -m real_docling                            # only the tests with that marker
```

### 8.5 The Docling stage, step by step

The Docling tests need two things the plain suite does not have: the `docling` extra (Docling and
PyTorch) and its model files (about 400 MB). Neither is installed or downloaded by accident.

1. See what would happen: `scripts/run-tests.sh docling --dry-run`.
2. Download the models once, on request: `scripts/run-tests.sh docling --download-models`. This
   runs `uv run --extra docling docling-tools models download layout tableformer rapidocr` into
   `~/.cache/docling/models` (or `$DOCLING_ARTIFACTS_PATH`).
3. From then on: `scripts/run-tests.sh docling`.

Without the models the stage stops with `NOT RUN` and prints the command above. The engine
itself behaves the same way: with the package but no models it reports itself unavailable and
never downloads anything.

### 8.6 Reading the results

A run ends with a summary line such as `415 passed, 10 skipped in 81.35s`.

| Mark | Meaning |
|---|---|
| `.` | passed |
| `F` | a test **failed**: an assertion was wrong |
| `E` | an **error** before or after the test body (a fixture could not be set up) |
| `s` | **skipped**: not run. `-rs` lists the reason for each |

**A green run can still skip things.** A pass means "nothing that ran failed", not "everything
was checked". Read the `SKIPPED` lines:

| Skip reason | What it means | To make it run |
|---|---|---|
| `Docling or its models are not installed` | The Docling tests (marker `real_docling`) did not run. | The `docling` stage (8.5) |
| `pandoc not installed` | The ODT, RTF and EPUB conversions did not run. | `brew install pandoc` |
| `node is not installed` | The Markdown parser tests did not run. | `brew install node` (the `ui` stage refuses to pass without it) |
| `jq not available`, `bash or zip missing` | The CI-gate and starter-zip script tests did not run. | `brew install jq zip` |
| bash or git tests on Windows | The release and script tests need bash. | Run them on macOS, Linux or WSL |

A stage that cannot run at all is reported in the final summary:

```
== summary
  lint     passed
  unit     passed
  ui       NOT RUN: node is not installed. The Markdown parser tests run under Node; ...
  docling  NOT RUN: The Docling models are not in /Users/you/.cache/docling/models. Download them ...
```

`NOT RUN` and `FAILED` both make the script exit with status 1 (`echo $?` shows it), which is
what CI and `&&` chains look at.

**Reading a failure.** pytest prints one block per failing test. This one is real (a test that
set up a git repository on a machine whose default branch was `master`):

```
______ test_tag_refuses_when_the_tag_exists_on_the_remote_only ______

    other = repo.parent / "other"
    git(repo.parent, "clone", "-q", str(remote_of(repo)), str(other))
>   git(other, "tag", "v0.2.0")                              <- the line that failed

tests/test_release_tag.py:405:                               <- where
E   AssertionError: git tag v0.2.0 failed: fatal: Failed to resolve 'HEAD' as a valid ref.
                                                             <- why: the "E" lines
```

Read it bottom-up: the `E` lines say what went wrong, `>` marks the line, and the code above it
shows what the test was doing. Then re-run just that test with `-x -vv` (8.4).

### 8.7 What each test file covers

| File | Covers |
|---|---|
| `test_api.py` | The HTTP endpoints through FastAPI's test client: `/healthz`, `/api/info`, conversion, bundles, error shapes |
| `test_config.py` | Reading and validating settings from the environment |
| `test_engines.py` | The MarkItDown and Pandoc engines on the sample files, and routing between engines |
| `test_docling.py` | The Docling engine, image validation and routing. The real-engine tests need 8.5 |
| `test_pdf_text.py` | The lite engine's warning for PDFs whose pages have no text |
| `test_validation.py` | Accepting or rejecting an upload: extension, file header, empty and legacy files |
| `test_uploads.py` | Streaming size limits: an oversized upload is cut off while still arriving |
| `test_naming.py` | Output file names: valid on Windows, no directory tricks, `.md` extension |
| `test_runner.py` | The worker process: timeouts, no orphan children, the concurrency limit, errors without leaks |
| `test_hardening.py` | Request ids, behaviour under load, and the shipped `.env.example` |
| `test_ui.py` | The page's source: layout, scroll areas, security headers, no inline script, the selectable rows and the right-hand action bar |
| `test_markdown_js.py` | The Markdown parser behind the formatted Preview, run under Node |
| `test_scripts.py` | Static checks of the launchers and scripts (line endings, labels, the starter zip) |
| `test_run_tests_script.py` | This runner: the stages, the printed commands, the refusals |
| `test_release_tag.py` | `release-tag.sh` against throwaway git repositories and a local "remote" |
| `test_pre_commit_config.py` | The lint hooks: every check present, fast ones on commit and Docker ones on push, nothing rewrites files, tools pinned; `lint-docker.sh` with a fake `docker` |
| `test_require_ci.py` | `require-ci-green.sh` against a fake `gh` |
| `test_workflows.py` | The CI and CD workflows: pinned actions, least privilege, no credentials, tags only after tests |

`conftest.py` holds what the tests share (for example a fake worker, and a guard so tests never
load Docling by accident). The sample documents are in `tests/fixtures/`, and `uv run python
tests/make_fixtures.py` regenerates them.

### 8.8 How the tests avoid the real world

Tests that touch GitHub, git, `uv` or a clock use stand-ins, so they are fast and safe:

- a **fake `gh`** and a **fake `uv`**: small scripts that answer from a list;
- a **throwaway git repository** with a local bare repository as its "remote" (never GitHub);
- a **fake worker** and a fake `resource` module for the process and memory tests;
- **generated files**: small PDFs built in the test, so each page layout is exact.

The part of the UI that builds the page (`app.js`) has no automated test in a browser: `test_ui.py`
checks its source. After a UI change, check it by eye (8.10).

### 8.9 Before you push

```bash
scripts/run-tests.sh lint unit ui pdf
```

Then add what your change touched:

| You changed | Also run |
|---|---|
| `engines/docling_engine.py` or anything Docling uses | `scripts/run-tests.sh docling` |
| `Dockerfile`, `compose.yaml`, the launchers or how the app starts | `scripts/run-tests.sh image` |
| `.github/workflows/*`, `Dockerfile`, `compose.yaml` | `scripts/run-tests.sh hooks` (needs Docker), and `unit` (it runs `test_workflows.py`) |
| anything in `static/` | the browser check in 8.10 |

Merging after this does not publish anything; a release is a separate, deliberate step ([4.4](#44-publishing-a-release)).

This is what CI does: **lint**, **test-linux** (`unit`, with Pandoc installed) and **image-smoke**
(`image`) run on every push and pull request; CD runs the image test again before publishing.

### 8.10 Checking the page by eye

The browser behaviour has no automated test, so after a change to `static/`:

```bash
uv run uvicorn docmd.main:create_app --factory --port 8080     # then open http://localhost:8080
```

Drop in two or three files from `tests/fixtures/` and check that:

1. the newest file is at the top of the list;
2. clicking a converted row shows its raw Markdown, and the row is highlighted;
3. **Preview** switches to the formatted view and back, and choosing another file starts raw again;
4. **Copy Markdown** and **Download** act on the chosen file, and the left and right panes scroll
   on their own;
5. **Clear list** empties both panes and disables the three buttons.

### 8.11 Common problems

| Problem | Cause and fix |
|---|---|
| `uv: command not found` | Install uv ([docs.astral.sh/uv](https://docs.astral.sh/uv/)), then `uv sync`. |
| `unit` is green but the number skipped is high | Read the `SKIPPED` lines (8.6) and install what they name. |
| `docling` says `NOT RUN` | The models are missing: `scripts/run-tests.sh docling --download-models`. |
| `ui` says `NOT RUN: node is not installed` | `brew install node`. |
| `image` says Docker is not running | Open Docker Desktop and wait for the engine, then retry. |
| `image` fails with a port error | Something is using port 18080. Set `DOCMD_CITEST_PORT=18081` and run again. |
| Passes on your Mac but fails on CI | Look for something your machine provides by default: a git default branch name, an installed tool, a time zone. The failure's `E` lines say which. |
| `ruff format --check` fails | Run `uv run ruff format .` and commit the result. |

## 9. Git hooks: lint before commit and push

The lint rules live in one file, `.pre-commit-config.yaml`, run by the
[pre-commit](https://pre-commit.com) framework. Git runs them on your computer, and CI runs the
same file over the whole tree, so there is one definition and no second copy to keep in step.

| Stage | When | Checks | Needs |
|---|---|---|---|
| commit | `git commit` | `ruff check`, `ruff format --check`, `uv lock --check`, `shellcheck`, `gitleaks` on the staged changes (about a second or two once installed) | `uv`; the `shellcheck` and `gitleaks` tools are fetched by the hooks (the first run needs network and takes a minute or two) |
| push | `git push` | `hadolint`, `actionlint`, `docker compose config` | Docker running |
| manual | CI only, or by hand | `gitleaks` over every commit in the repository | the full git history (`git fetch --unshallow` in a shallow clone) |

None of the hooks changes a file. A failed `ruff format --check` tells you to run
`uv run ruff format .` yourself, and line endings are never rewritten (the `.bat` files must stay
CRLF).

### 9.1 Turning them on (once per clone)

Hooks are not copied by `git clone`, so each person runs this once:

```bash
uvx pre-commit install        # installs the commit and push hooks into .git/hooks
```

Run the checks by hand, any time:

```bash
uvx pre-commit run --all-files                          # commit-stage checks
uvx pre-commit run --all-files --hook-stage pre-push    # Docker checks
```

To scan for secrets anywhere in the history (what CI does):

```bash
uvx pre-commit run --all-files --hook-stage manual
```

### 9.2 When a hook blocks you

Read its message, fix the problem and commit again. To skip one hook for a single push, for example
because Docker is not running: `SKIP=hadolint git push`. To skip all hooks once: `git commit
--no-verify` or `git push --no-verify`.

### 9.3 Why CI still runs them

Hooks are advisory. They are skipped with `--no-verify`, they do not exist in a fresh clone until
installed, and they do not run for edits made on github.com or by Dependabot. The CI job
**Lint and format** therefore runs `pre-commit run --all-files` for both stages, using the same
config, and CD requires CI to be green. Locally the hooks give the fast feedback; CI is the check
that cannot be bypassed.

### 9.4 Secret scanning (gitleaks)

- **On commit** gitleaks scans only what is staged, so a secret is stopped before it enters
  history. This hook ignores the file list, so `--all-files` does **not** make it scan the whole
  tree: that is why the history scan is a separate `manual`-stage hook.
- **In CI** the lint job fetches the full history (`fetch-depth: 0`) and runs the `manual` stage:
  every commit is scanned, so a secret that was committed and later deleted is still found.
- **Output is redacted**, so a finding never prints the secret into the log.
- **If it finds something real:** the secret is already in git (and, once pushed, on GitHub), so
  deleting the line is not enough. **Rotate the credential first**, then remove it from history if
  needed.
- **If it is a false positive** (a made-up value in a test, say): add the finding's fingerprint,
  printed in the output, to a `.gitleaksignore` file in the repository root, with a comment saying
  why. Do not skip the hook to get past it.
- **Limits:** hooks can be bypassed (`--no-verify`) and CI runs only after a push, so CI reports a
  leak but cannot prevent one. The local hook is what stops it before the push.

### 9.5 Changing a rule or a tool version

Edit `.pre-commit-config.yaml` (or the pinned image tags at the top of `scripts/lint-docker.sh`)
and nothing else; CI picks it up. External tools are pinned to a release (`rev:`); to update them,
change the pin and run the checks. `tests/test_pre_commit_config.py` guards the structure.
