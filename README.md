# docmd

Turn documents into Markdown, on your own computer.

Drop in PDF, Word, PowerPoint, Excel, HTML, CSV, JSON, XML or text files and get clean
Markdown back. docmd runs privately on your machine: **your documents never leave it** and
nothing is sent to any outside service.

## Get started (about 10 minutes)

You need a Windows 10/11 PC or a Mac (Apple silicon or Intel), and an internet connection the
first time.

**1. Install Docker Desktop** (free for personal use and small businesses). It is the
program docmd runs inside. Open it once and accept its terms.

- Windows and Mac: <https://www.docker.com/products/docker-desktop>
- Windows only: if Docker complains that *virtualization* is off, it must be switched on in
  the computer's firmware settings. See the [Windows steps](docs/RUNBOOK.md#22-windows-11-step-by-step).

**2. Download docmd.** Open the
[latest release](https://github.com/nebupm/docmd/releases/latest) and download
**`docmd-<version>-starter.zip`**. The same file works on Windows and Mac.

The release page also offers **`docmd-<version>-starter-full.zip`**. Choose that one if you need to convert
scanned PDFs or images (see *Scanned documents* below); otherwise use the first.

**3. Unzip it** into a folder of your own, for example `C:\docmd` or `~/docmd`.
On Windows, right-click the zip and choose **Extract All** (do not run it from inside the zip).

**4. Start it.**

| Windows | Mac |
|---|---|
| Double-click **Start docmd** | Double-click **Start docmd.command** |

The first start downloads docmd and takes a few minutes. Your browser then opens docmd at
<http://localhost:8080>. If Windows says "Windows protected your PC", choose **More info**,
then **Run anyway**. If your Mac says the file is from an unidentified developer,
right-click it, choose **Open**, then **Open**. Each only happens once.

**5. Convert.** Drop your documents onto the page. Click a file to preview its Markdown,
then **Download** it, or use **Download all as zip**.

**When you are finished,** double-click **Stop docmd** (or leave it running; it does nothing
while idle).

## Good to know

- **Where do my files go?** Nowhere. Conversion happens inside the container on your
  computer, and nothing is sent out. Details: [Runbook, privacy and security](docs/RUNBOOK.md#6-privacy-and-security).
- **Scanned documents.** The standard version reads text-based files. To also read scanned
  PDFs and images (OCR), download `docmd-<version>-starter-full.zip` instead, or in a folder you
  already have open the `.env` file, change `DOCMD_VARIANT=lite` to
  `full` and `DOCMD_IMAGE_TAG=<version>-lite` to `<version>-full`, and start docmd again. It
  downloads about 4 GB once and needs Docker to be given about 6 GB of memory.
- **Updating.** The download stays on the version it came with. To update, download the
  newest starter zip from the [releases page](https://github.com/nebupm/docmd/releases) and
  use it in place of the old folder.
- **Other people.** docmd only listens on your own computer. Sharing it on a network needs
  extra steps (see the Runbook).

## If something goes wrong

| What you see | What to do |
|---|---|
| "Docker isn't running" | Open Docker Desktop, wait until it says the engine is running, then start docmd again. |
| "docmd could not be downloaded" | Check you are online, then try again. |
| "Another program is using the port" | Open `.env` in a text editor, change `DOCMD_PORT=8080` to `8081`, save, start again, and use <http://localhost:8081>. |
| A file fails to convert | Note the **Reference** code shown next to it and send it to whoever looks after docmd. |

More detail: [troubleshooting in the Runbook](docs/RUNBOOK.md#38-troubleshooting).

## For whoever looks after docmd

The **[Runbook](docs/RUNBOOK.md)** has everything technical: deployment routes (offline
bundle, registry), settings, logs, updating and rolling back, security, the CI/CD pipelines
that publish the images, and running from source. Design and plan: [docs/DESIGN.md](docs/DESIGN.md),
[docs/PLAN.md](docs/PLAN.md).

The container images are on Docker Hub as
[`deneasta/docmd`](https://hub.docker.com/r/deneasta/docmd) (tags `lite`, `full`,
`<version>-lite`, `<version>-full`, for both Intel/AMD and Apple silicon).

How to run the image yourself with Docker Compose: [Runbook, section 2.4](docs/RUNBOOK.md#24-route-b-deploy-from-the-registry).
