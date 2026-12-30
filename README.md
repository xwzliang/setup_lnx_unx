# Package setup for Linux and macOS

Search, install, and configure packages from one place. Package manifests live
under `packages/<name>/` and include recipes for dedicated `setup_*/` workflows.
The CLI uses `python3` on your PATH and requires Python 3.8+ with its standard
library. On older Macs where `python` is 2.7 and `python3` is 3.8.2, run
`./setup` directly. No alias or system Python change is needed.

The macOS recipes use the workstation's Python 3.8+ for local setup tasks.
Remote hosts and installed software have their own requirements. In particular,
the current [ComfyUI release](https://github.com/Comfy-Org/ComfyUI/blob/master/pyproject.toml)
requires Python 3.10+ for `./setup install comfyui`.
See [pip packages on older Macs](#pip-packages-on-older-macs) for version selection.

```sh
./setup search zsh
./setup show zsh --os ubuntu
./setup setup zsh --os ubuntu           # preview installation AND configuration
./setup setup zsh --os ubuntu --apply   # execute both on an Ubuntu host
```

Nothing runs without `--apply`. Browse the [package index](docs/packages.md) or
use `./setup show NAME` to see every method, recipe, parameter, and source path.

For a new hypervisor, see [unattended Proxmox VE installation](setup_proxmox/README.md).

## Install and configure together or separately

| Task | Command |
| --- | --- |
| Preview both phases | `./setup setup git --os ubuntu` |
| Install only | `./setup install git --os ubuntu` |
| Configure only | `./setup configure git --os ubuntu` |
| List packages for an OS | `./setup list --os macos` |
| Search names, aliases, descriptions, and source paths | `./setup search chrome` |
| Inspect configuration alternatives | `./setup show keyboard --os ubuntu` |
| Choose a configuration variant | `./setup configure keyboard --recipe xmodmap-setup-win-keyboard --os ubuntu` |
| Inspect a recipe's code | `./setup show zsh --recipe zsh-setup --source` |
| Select an alternative installer | `./setup install docker --recipe docker-setup --os ubuntu` |
| Select an alternative in a combined setup | `./setup setup docker --install-recipe docker-setup --os ubuntu` |
| Preview an explicit workflow | `./setup run mac-server --recipe start-server --os macos` |
| Preview removal | `./setup remove zotero --recipe zotero-uninstall --os ubuntu` |

Append `--apply` when ready to execute. `--dry-run` explicitly selects the default
preview behavior. Previewing does not probe package managers, run scripts, write
configuration, or contact the network.

`setup` plans all available install/configure phases before doing anything. It
uses the package manager method and narrow built-in configuration when available,
otherwise the manifest's default script. Multiple alternatives without a declared
default require a recipe choice. Missing phases are skipped, so a configuration-only
package such as `keyboard` can use `setup` too. Workflows and removal are always
separate, explicitly selected operations.

## Ubuntu 24.04 (Noble)

These previews cover packages whose names or sources changed. Each installer
uses the host's Ubuntu release. Review the effects before adding `--apply`.

```sh
./setup install slock --os ubuntu
./setup install latex --recipe latex-chinese-xelatex-install --os ubuntu
./setup install emacs --recipe emacs-apt-install --os ubuntu
./setup install emacs --recipe emacs-27-install --os ubuntu
./setup install vagrant --os ubuntu
./setup install azure-functions-core-tools --os ubuntu
```

Ubuntu provides `slock` in `suckless-tools` and WenQuanYi Zen Hei in
`fonts-wqy-zenhei`. Emacs defaults to Snap. Choose `emacs-apt-install` for
Ubuntu's `emacs-gtk` or [`emacs-27-install`](#emacs-27-on-ubuntu) for version 27.

Vagrant can add [HashiCorp's APT repository](https://developer.hashicorp.com/vagrant/install)
when APT has no candidate. Azure Functions uses Microsoft's release-specific
feed and Core Tools 4 on amd64. Both need sudo and network access.
The workstation package list leaves Vagrant and hardware-specific Broadcom
Wi-Fi drivers to individual installs. It omits archived Go dep in favor of
Go's built-in modules. Installing zshdb requires Homebrew on Linux.

On Ubuntu, `./setup install docker` preserves an installed Docker CE engine
and otherwise uses Ubuntu's `docker.io`. Preview `./setup install docker-compose`
for the matching Compose plugin. It uses Docker's existing APT repository
for CE or Ubuntu's `docker-compose-v2` for the distribution engine. Run
Compose with `docker compose`. The Python module profile skips Compose on Ubuntu.

Preview GPU setup with `./setup install nvidia --os ubuntu`. It requires
a running local Docker engine, sudo, curl, GnuPG and `ubuntu-drivers-common`.
It keeps a working driver, reuses CUDA when present, and installs the
matching cuDNN 9 runtime if NVIDIA's CUDA APT feed provides it. Missing
drivers use Ubuntu's recommendation and may need a reboot. The installer
can register NVIDIA's container feed and restart Docker to enable the GPU
runtime. It leaves Conda environments alone.

Ubuntu 24.04 manages its system Python through APT. If virtual environment
support is missing, preview `./setup install python3-venv --os ubuntu` and add
`--apply` to install it. The workstation package list includes `python3-venv`.

Preview the [Bitcoin Core source build](https://github.com/bitcoin/bitcoin/blob/master/doc/build-unix.md)
with `./setup install bitcoin --os ubuntu`. It uses Git and sudo to fetch a
stable release and install Ubuntu build dependencies, including Qt 6.
The build runs as your user, installs under `~/.local`, and stops if its
versioned source directory already exists under `~/Downloads/bin`.

## Python virtual environments

On macOS, Ubuntu and Debian, pip installs and recipes marked `requires_venv`
use the virtual environment running `./setup` if one is active. Otherwise
`./setup` creates one on the first `--apply` and reuses it for that Python
major and minor version. Python 3.8 uses `~/.venvs/setup38` and Python 3.12
uses `~/.venvs/setup312`. Previews show the path without creating anything.

Your `python3` needs `venv` and `ensurepip` to create a new environment.
Setup leaves your shell and system Python unchanged. To use an installed
tool outside setup, run it directly, for example `~/.venvs/setup38/bin/black`.
If the selected environment is broken or has a different Python version,
setup stops and preserves it. Repair it or move it aside before retrying.

## Finder access to iMac shares

On macOS with Python 3.8+, both `./setup configure macos-settings --apply` and
`./setup run workstation --recipe setup-ubuntu-mac --apply` include the Finder
fix for the current user. Run setup as your normal login account. To preview
or apply only the SMB setting, use

```sh
./setup configure macos-settings --recipe imac-smb
./setup configure macos-settings --recipe imac-smb --apply
```

When `Entertain` (HFS+) and `DeepLearn` (exFAT) share an SMB session, mounting
the second drive can invalidate Finder's file references on the first. Setup
sets `file_ids_off=yes` in `~/Library/Preferences/nsmb.conf` for
`imac._smb._tcp.local`, `imac.local` and `imac` so the Mac uses client-side IDs
from the first connection. Other servers, including OMV, keep their settings.
No network connection or sudo is needed for this recipe. Existing mounts stay
open. To pick up the change immediately, reconnect the iMac shares after
closing any files in use.

## Pip packages on older Macs

If `python3 --version` reports 3.8.2, the system `python` can stay at 2.7.
Run the following commands directly without activating an environment.

```sh
./setup install numpy                              # preview one package
./setup install numpy --apply                      # install or upgrade it
./setup run workstation --recipe python3-modules-install  # preview the full list
```

Add `--apply` to the last command to install or update the whole profile.
Setup first ensures that the environment has pip 20.3 or newer for
[dependency resolution](https://pip.pypa.io/en/stable/topics/dependency-resolution/).
It asks pip to upgrade the selected packages together, including extras such
as `python-lsp-server[all]`. Pip uses the running interpreter, platform,
configured index and dependency constraints to select compatible releases.
Shared dependencies can limit which versions work together. Previews stay
offline, so version selection happens when you apply.

Two exceptions apply on macOS with Python 3.8.

- [The constraints file](packages/workstation/scripts/install/macos-python38-constraints.txt)
  excludes `trepan3k` 1.5.1 because its wheel tags and source metadata fail
  on this interpreter. Future compatible releases remain eligible.
- The workstation profile skips the legacy `docker-compose` pip package.
  It calls an option [removed in Docker SDK 7](https://github.com/docker/docker-py/releases/tag/7.0.0).
  Use `docker compose` if your Docker installation provides it. The individual
  pip method remains available for environments with their own constraints.

## Package-specific inputs

Machine-specific recipes declare their inputs. For example:

```sh
./setup setup samba --os ubuntu \
  --set SMB_USER=myuser --set SMB_PATH=/srv/share

./setup configure mounts --os ubuntu \
  --set FSTAB_FILE=/absolute/path/to/reviewed-fstab-entries

./setup configure zotero --os ubuntu \
  --set ZOTERO_PROFILE=/absolute/path/to/profile \
  --set ATTACHMENT_DIR=/absolute/path/to/attachments
```

`show` lists required parameters. Missing required values prevent execution of
**both** phases, including installation. Parameters are passed as namespaced
`SETUP_*` environment values, never evaluated as shell text. Passwords are prompted
by the relevant configuration script rather than stored in manifests.

Script arguments go after `--`, preserving the script's native interface:

```sh
./setup configure proxmox-autologin --os debian \
  --recipe setup-proxmox-autologin -- --remote root@pve
```

For `setup`, use repeated `--install-arg=VALUE` and `--configure-arg=VALUE` to select
the receiving phase. These require a script method; package manager methods do
not accept arbitrary extra arguments. Use `./setup show NAME --recipe RECIPE`
to see the selected script and argument usage.

## Operating systems and execution

Discovery defaults to all OSes; actions default to the exact detected host OS.
You may preview another OS but cannot apply it to a mismatched host. Ubuntu,
Debian, and macOS have package methods and script recipes. OpenWrt has explicit
shell workflows. Running the CLI there requires an existing Python 3.8+.
Other distributions are not silently treated as Ubuntu.

Package manager methods install one selected package plus its dependencies.
APT and Snap use `sudo`; Homebrew, npm, and Go use your account. These managers
must already exist. Setup manages the Python virtual environment for pip.
APT, Brew, Snap, npm, and plain pip packages skip installed packages, except
for pip upgrades on macOS with Python 3.8. Pip extras and Go version requests
are resolved by their respective tools.

Custom scripts can install dependencies, fetch plugins, edit system settings,
restart services, or perform the workflow described in their `effects` field.
Bash recipes run with error and pipeline failure handling. Package scripts run in
their own directory. Scripts in dedicated `setup_<name>/` directories use the
caller's working directory.
An error stops later phases; changes already made are not automatically rolled
back. Inputs and OS selection are checked before installation; configuration
executables are checked again after installation because the package may provide
them. Scripts that require root retain their native privilege handling; read the
source or help for specialized administration tasks.

The migration preserves historical installation methods, including some pinned
versions and upstream downloads. These have not been tested with live installations
on every OS or checked for current upstream availability. The new structure makes
those recipes discoverable and maintainable without claiming universal portability.

## Repository layout

```text
setup                           CLI entry point
packages/<name>/package.json     Install methods, configuration, recipes, parameters
packages/<name>/scripts/         Package-owned scripts and sibling assets
setup_tool/                     Planning, validation, execution, manager adapters
tests/                          Offline tests (no real installations)
docs/packages.md                Generated package index
docs/recipe-migration.json       Historical old-path to current-path mapping
```

Use `./setup` and the package-owned files; the legacy folder and root compatibility
links have been removed. The migration checkpoint is commit `6f4f6d1`, and the
original scripts are preserved in `4d99aa9` under `legacy/`.
[Migration details](docs/migration.md) explain the behavioral changes;
[maintaining the catalog](docs/maintaining.md) covers new recipes.

## Test prerequisites and validation

The Home Assistant migration tests need PyYAML. On Ubuntu and macOS,
`./setup run workstation --recipe setup-ubuntu-mac --apply` installs it
automatically. To preview or install just this dependency, use

```sh
./setup install pyyaml
./setup install pyyaml --apply
```

On Ubuntu, setup uses APT and sudo to install `python3-yaml` for
`/usr/bin/python3`. The workstation `system-packages-install` recipe includes
it too. Run the tests with Ubuntu's system Python if your shell selects
another interpreter.

On macOS, `./setup configure macos-settings --apply` also installs PyYAML.
Run setup outside a virtual environment to make it available to the
default `python3`. The macOS recipe uses setup's isolated pip to install
into the invoking Python's user site. It requires Python 3.8+ with `venv`,
`ensurepip` and an enabled user site. If a virtual environment is active,
the recipe installs there instead. Setup skips the download when the YAML
APIs already import. Otherwise it needs access to a Python package index.
Rerun the recipe after switching Python minor versions.

Run the checks with the same Python environment.

```sh
python3 -m unittest discover -s tests -v
./setup validate
./setup docs --check
```

Tests cover every recipe's preview, syntax, migration coverage, parameter and OS
checks, ordered execution using temporary fixtures, and configuration preservation.
No real installer, download, or service-changing workflow is run by these checks.
After a manifest edit, regenerate the index with `./setup docs > docs/packages.md`.

### Emacs 27 on Ubuntu

Preview with `./setup install emacs --recipe emacs-27-install --os ubuntu`.
Append `--apply` to install. The recipe reads `VERSION_ID` from
`/etc/os-release` and requires sudo, APT and network access for a fresh install.

- **Newer than 22.04** builds [GNU Emacs 27.2](https://ftp.gnu.org/gnu/emacs/)
  from a checksum-verified source archive without adding a PPA.
- **22.04** uses an existing APT candidate for `emacs27` or falls back to the
  same build. The [Jammy PPA](https://ppa.launchpadcontent.net/kelleyk/emacs/ubuntu/dists/jammy/main/binary-amd64/)
  only publishes Emacs 28.
- **Older than 22.04** uses `add-apt-repository` from `software-properties-common`
  to enable `ppa:kelleyk/emacs` and checks for `emacs27` before falling back.

The source path installs build dependencies with APT and compiles with GTK 3
and GnuTLS as your user. It installs under `~/.local/opt/emacs-27.2` and adds
`emacs` and `emacsclient` in `~/.local/bin`. Put that directory before
`/usr/bin` on `PATH` to use Emacs 27 by default. The installer leaves system
packages in place and stops if either local command points elsewhere.
Rerunning the recipe reuses the build and adds the standard command names
to an earlier installation. APT does not update this copy.
Emacs 27 warns that a [GTK issue](https://gitlab.gnome.org/GNOME/gtk/issues/221)
can crash a daemon if its X11 display disconnects unexpectedly.

### Emacs knowledge collection

Emacs uses `~/git/my_zettelkasten` for Org notes (`roam/`), bibliographies
(`ebib/`), workspace sessions (`persp/`), and `wiki/`. The Emacs setup recipe
clones `https://github.com/xwzliang/my_zettelkasten.git` when it is absent;
configure GitHub authentication for this private repository first. Existing
checkouts and local edits are preserved. No Dropbox directory or symlink is
required. Credentials belong in `~/.authinfo`, sounds in
`~/.local/share/sounds/`, and the optional wallpaper at `~/Pictures/WallPaper0.JPG`.

## OpenCLI and the Linux clipboard

On Ubuntu and Debian, the following commands preview each operation. Add
`--apply` to the commands you want to run. No extra parameters are required.

```sh
./setup install xclip
./setup install opencli
./setup configure opencli
./setup run opencli --recipe check
```

Installing xclip uses APT and sudo. Clipboard operations need an X11 display.
For the former Linux server package list, preview all nine individual installs
with `for p in git curl vim tmux mosh rename jq fzf xclip; do ./setup install "$p"; done`.
Chrome remains a separate `./setup install google-chrome` recipe on Ubuntu.

[OpenCLI](https://github.com/jackwener/opencli) installs through the active
npm global prefix. Check that its bin directory is on PATH and use the same
Node environment for installation and configuration. The CLI requires Node
20.18.1 or later. Use Node 22.20.0 or later with npm and npx for the current
[skills installer](https://github.com/vercel-labs/skills).

For browser automation, enable OpenCLI's Browser Bridge in the desired
browser profile. Configuration prompts for agent skills, installs or updates
them at user scope and runs browser and daemon diagnostics. Use
`./setup setup opencli` to preview both phases together. The separate
`check` workflow runs both diagnostics even if the browser is disconnected.

## OpenCode with Home GPU inference

Use the [OpenCode setup guide](packages/opencode/README.md) to install the
pinned CLI, import a device credential and verify the gateway over HTTPS.
OpenCode runs tools and edits files on the client machine.

```sh
./setup setup opencode --set GPU_SOURCE=user@gpu-host:/absolute/export --apply
./setup run opencode --recipe check --apply
```

## Update Codex CLI

For an existing standalone Codex installation:

```sh
./setup run codex --recipe update          # preview
./setup run codex --recipe update --apply  # download and apply the update
```

The script checks the active Codex installation and uses the
[official standalone update procedure](https://learn.chatgpt.com/docs/cli).
It skips installer prompts and does not launch the interactive CLI. After updating,
it checks the running app-server version against the updated CLI. If they match,
it skips daemon replacement and restart. Otherwise, it runs
`codex app-server daemon update --from-cli --yes` to copy and pin the daemon to the
updated CLI package, restarting a running managed daemon when needed.
On Linux with pidfd support (kernel 5.3+), if Codex reports an unmanaged legacy
server, the updater verifies the control socket's owning user, exact process
identity, and standalone release
executable before recovering it automatically. It preserves `-c`/`--config`,
`--enable`, and `--disable` startup options, tries a graceful stop, and force-stops
only that verified process if necessary. Recovery runs independently of the old
server, prints a private log path, and starts an updated managed daemon. If package
replacement fails, it still attempts to restore a managed server and reports the
failure. Custom transports, unknown startup options, unverified processes, and
legacy recovery on macOS are rejected before stopping a server.
This may interrupt active or queued work; reconnect existing clients afterward.
It prints both CLI and daemon versions, and fails if the daemon update fails.
To restore the daemon's independent production updates later, run
`codex app-server daemon update --yes`.
It refuses npm/Homebrew installations and prints their respective update commands.
You can also run `bash packages/codex/scripts/update.sh` directly (executes immediately).

## Set up Blender for AI agents on macOS and Ubuntu

Run `./setup setup blender --apply` from the repository root to install Blender
and verify that it can create, reopen, and render a temporary scene in background
mode. To rerun the check on its own, use `./setup configure blender --apply`.

macOS uses Homebrew. Ubuntu uses the official Blender 5.3.0 Linux x86-64 archive,
verifies its SHA-256 checksum, and installs it under `~/.local/opt` with a launcher
at `~/.local/bin/blender`. The Ubuntu installer runs without `sudo` and requires a
Python with `tarfile.data_filter` (available in Python 3.12 and patched older
versions).

On Apple Silicon, older builds such as Blender 5.2.3 can crash during Metal
detection in a sandboxed agent. Run `brew upgrade --cask blender` and repeat the
check. Blender 5.3.0 passed under the Codex sandbox on macOS.
[Blender's Metal startup fix](https://projects.blender.org/blender/blender/commit/19726af88c0380820c1b49e89b265b9d67e793d8).

A shell-capable agent can write a Python script that imports `bpy` to inspect
scenes, edit objects, save projects, and render. Give the agent this command
from the repository root, using absolute paths for the script and input file.

```sh
./setup run blender --recipe python --apply -- \
  --blend "/absolute/path/to/input.blend" "/absolute/path/to/job.py" -- output.blend
```

Omit `--blend` to start with Blender's factory scene. Script arguments follow
Blender's `--` in `sys.argv`. The job runs from the script's directory, so
relative Python output paths resolve there. Python exceptions produce a failed
command. Each job uses a separate background process and leaves any open Blender
window alone. See the [Blender command-line manual](https://docs.blender.org/manual/en/latest/advanced/command_line/arguments.html).

## Infrastructure and router workflows

These commands preview the workflows. For SSH-based recipes, use the OS of the
computer running `./setup`. Add `--apply` before `--` to execute.

| Task | Preview |
| --- | --- |
| Discover OpenWrt, ImmortalWrt and OpenClash operations | `./setup show openwrt` |
| Prepare an ImmortalWrt image | `./setup run openwrt --recipe prepare-image -- --output router.img --builder linux-builder` |
| Build an unattended Proxmox installer | `./setup install proxmox -- --profile profile.json --output proxmox.iso` |
| Install and configure Home Assistant OS | `./setup run homeassistant --recipe install-haos -- --vmid 106` |
| Install and configure OpenMediaVault | `./setup install openmediavault -- --vmid 106` |
| Install a Tailscale gateway | `./setup install tailscale` |
| Install an EasyTier gateway | `./setup install easytier -- gateway@HOST` |

See the [ImmortalWrt install guide](setup_openwrt/IMMORTALWRT_INSTALL.md),
[USB migration guide](setup_openwrt/usb_upgrade/README.md),
[Tailscale gateway guide](setup_tailscale/README.md), and
[EasyTier WireGuard guide](setup_easytier/WIREGUARD.md) for prerequisites and
device-specific inputs.

### Home Assistant OS

Provision and configure a clean Home Assistant OS VM on Proxmox, or move an
existing installation with an encrypted backup. See the
[Home Assistant setup guide](setup_homeassistant/README.md).

### OpenMediaVault

Provision a fresh OpenMediaVault VM on Proxmox with an optional mergerfs
data disk, authenticated Samba, and the large-copy memory fix. See the
[OpenMediaVault setup guide](setup_openmediavault/README.md).

## Antigravity CLI and Linux app

```sh
./setup run agy --recipe update                 # preview CLI update
./setup run agy --recipe update --apply         # use agy's native updater
./setup configure agy --recipe setup-hi-cron    # preview the greeting schedule
./setup configure agy --recipe setup-hi-cron --apply
./setup install antigravity-app                 # preview Linux desktop installation
./setup install antigravity-app --apply         # install for the current user
```

The greeting recipe uses the active `agy` launcher or an existing copy in
`~/.local/bin`. If neither exists, it downloads and runs Google's CLI installer
using `curl` and `bash`. On macOS a per-user LaunchAgent runs in your logged-in
desktop session so `agy` can use your saved account from the login Keychain.
Reapplying the recipe migrates the previous Antigravity cron entries. On Linux,
cron runs `agy` with access to the user's desktop keyring. The keyring must be
accessible at run time.

If the CLI asks for sign-in during interactive setup, complete it and exit
`agy` to continue. Setup checks that `agy models` lists
`gemini-4-hydrogen-low`, then schedules a
one-word `hi` at 05:00, 10:05, and 15:10 in the system timezone, alongside
any existing Codex jobs. Each run writes its response and exit status to
`~/.local/share/agy-hi-cron/latest.log`.

Codex uses the same recipe name. Run
`./setup configure codex --recipe setup-hi-cron --apply` to install its schedule.
The existing `./setup configure codex-cron` form also works.

To stop either greeting schedule, run its command below. Each command removes
that greeting schedule and keeps its runner and logs.

```sh
./setup configure agy --recipe setup-hi-cron --apply -- --remove
./setup configure codex --recipe setup-hi-cron --apply -- --remove
```

The CLI updater uses the active `agy` launcher, including an existing SSH wrapper.
The desktop installer uses the [official Linux archive](https://antigravity.google/docs/getting-started),
pinned to `2.33.0-4731201358004224` for reproducibility, and supports x86_64/aarch64.
It requires Python with `tarfile.data_filter` (Python 3.12+ recommended).
It replaces `~/.local/share/antigravity`, updates `~/bin/antigravity`, and writes
an application-menu entry. Close Antigravity before installing. Launch `antigravity` and sign in
interactively after installation. System dependencies are not installed automatically.

The app installer discovers the executable case-insensitively at any archive depth
and keeps companion files together. Missing or ambiguous executables abort before
replacing the installed app. The download version remains explicitly pinned.

## Install Plezy on iPhone and iPad via WatchBridge

```sh
./setup run plezy --recipe install-ios --apply -- --list-devices
./setup run plezy --recipe install-ios --apply -- --dry-run
./setup run plezy --recipe install-ios --apply
./setup run plezy --recipe install-ios --apply -- --device-class iPhone
./setup run plezy --recipe install-ios --apply -- --device-class iPad
./setup run plezy --recipe install-ios --apply -- --device-name "My iPad" --force-reinstall
```

On macOS, pair your devices over USB or Wi-Fi and save your Apple ID and
signing certificate in WatchBridge. The recipe checks the latest
`xwzliang/plezy` GitHub release for each connected iPhone and iPad. Use
`-- --tag <version>` to pin a release or `-- --ipa <path>` for a local IPA.
Use `--set DEVICE_NAME=...` or `--set DEVICE_UDID=...` to target one device.

Different Plezy releases can share an iOS version and build. After a successful
installation, the recipe saves the IPA’s SHA-256 digest and the signed app’s
device-specific details in `~/.cache/plezy-ipa/installs`. It skips signing and
installation only when that digest matches and Xcode’s `xcrun devicectl`
confirms the same app, build and installation path on the device. Use
`-- --dry-run` to preview decisions without downloading or installing.

Without a receipt or a working device check, the recipe installs normally.
It caches `plezy-ios.ipa` in `~/.cache/plezy-ipa` and verifies the release
digest when published. An expired signing profile recorded by the recipe
triggers reinstallation. Use `-- --force-reinstall` to renew early.
