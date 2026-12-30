# Set up Home Assistant OS

## Clean install on Proxmox

Run this from a Mac or Linux workstation with Node.js 22.4 or newer, SSH access
as root on the x86-64 Proxmox node, and access to its guest network. The installer
uses `pve`, `local-lvm`, `vmbr0`, 2 vCPUs, 4 GiB RAM, and a 32 GiB boot disk by
default. Pick an unused VM ID. Proxmox checks it cluster-wide before the download.
The guest needs DHCP on its primary interface and internet access to initialize
Home Assistant and install apps.

```sh
./setup run homeassistant --recipe install-haos --apply -- --vmid 106 --name haos-new
```

The installer downloads the current stable **PC VM** image on the Proxmox node,
verifies its published SHA-256 digest, creates and starts the UEFI guest, and
prints its Home Assistant URL. It prompts privately for the new owner password
before provisioning. Use `--owner-name` and `--username` to customize the owner,
or `--password-file` to run unattended with an owner password in a private file.
Run `--help` for storage, bridge, resource, release, and timeout overrides.
Use a trusted LAN for first boot and account creation over HTTP. On a Proxmox
install, Home Assistant skips the browser login screen for clients on the
VM's primary private IPv4 subnet. Those clients open the dashboard as the
owner. Home Assistant offers its password provider to clients outside that
subnet. Use `--no-trusted-web-login` to skip this configuration.

The clean profile completes normal Home Assistant onboarding, adds the MCP
Server integration, and installs Terminal & SSH, Advanced SSH & Web Terminal,
and Node-RED. It starts fresh Node-RED through Home Assistant ingress and
leaves direct port 1880 disabled. Home Assistant 2026.11+ includes Marketplace.
Enter the SwitchBot Cloud credentials and pair the mobile app from the web UI.
See [SwitchBot Cloud](https://www.home-assistant.io/integrations/switchbot_cloud/)
and [Marketplace](https://www.home-assistant.io/integrations/marketplace/).

The clean installer sets the country to China (`CN`), the currency to CNY,
the time zone to `Asia/Shanghai`, the language to English, and the units to
metric. These defaults work on a fresh machine without an existing Home
Assistant server. Override individual defaults with `--settings-file`. For
example, use a JSON file containing
`{"country":"SG","currency":"SGD","time_zone":"Asia/Singapore"}`.
The file can also set the home location using `latitude`, `longitude`, and
`location_name`. The clean install starts with one owner account and a fresh
device registry, history, and Node-RED workspace.

Use `provision` to create the VM and stop at the welcome screen, including when
you plan to restore a backup.

```sh
./setup install homeassistant --apply -- --vmid 106 --name haos-new
```

Use `configure` for an already booted, fresh Home Assistant OS instance.
After an interrupted configuration, rerun with `--resume` and the same owner
username and password. It skips installed apps and completed onboarding steps.
If the country is still unset, it applies the regional defaults. For a VM that
already has a country, use `--settings-file` to change general settings.
If the guest agent cannot report its address, get the IP from the Proxmox VM
console and use the same `configure` command with the URL shown there. New HAOS
installations can use port 80, while older ones can use port 8123.

```sh
./setup configure homeassistant --apply -- --target http://192.168.1.50
```

### Add SSH access and Xiaomi Home

The installer configures and starts Advanced SSH using a public key from the
machine running it. It checks `~/.ssh/id_ed25519.pub`, `id_ecdsa.pub`, and
`id_rsa.pub` in that order, or uses the sole `.pub` file in `~/.ssh` when none
of those exist. Override the choice with `--ssh-public-key` or skip SSH setup
with `--no-ssh`. `--ssh-user` sets the login name for a fresh app. The installer
adds the public key alongside any existing keys and enables the app on boot.

Pass `--xiaomi-home` to acknowledge the Marketplace's first-use notice and
install Xiaomi's official integration. Set `--xiaomi-browser` to a local Chrome
or Chromium executable to open the add-integration screen. The separate
browser profile routes Xiaomi's fixed `homeassistant.local:8123` callback to the
target VM's HTTP address and port. Its mapping is scoped to that window, which
lets a second Home Assistant instance keep using `homeassistant.local` on the
LAN. Review Xiaomi's terms, authorize the account, and choose the homes to
import in that browser window. See [Xiaomi Home's setup guide](https://github.com/XiaoMi/ha_xiaomi_home).

Both options work with `install`. For an existing VM, use `configure --resume`
with its address and owner account. Pass its VM ID to also configure LAN login.
The installer verifies that the address belongs to that VM and restarts its
Home Assistant Core after validating the change.

```sh
./setup configure homeassistant --apply -- --resume \
  --vmid 106 --target http://192.168.1.50 --xiaomi-home \
  --xiaomi-browser '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
```

Run the installer tests with `node --test tests/test_homeassistant_install.mjs`.
They use fixtures for Proxmox and Home Assistant.

## Manage live automations from Git

Use [manage_automations.py](manage_automations.py) to edit and deploy the
automation definitions on the `ha` SSH host. The encrypted
[`automation-config.age`](automations/automation-config.age) is the source
of truth. It includes `automations.yaml`, the Xiaomi Home auto-refresh
package, and the Mac mini display package. Plaintext YAML is editable in
`automations/worktree/`, which Git ignores. Keep edits here and use the Home Assistant
UI to view automations, run them, or change their runtime enabled state.

The workstation needs Python 3.8+, OpenSSH, and [age](https://age-encryption.org/).
The HAOS SSH login needs Python with PyYAML, passwordless `sudo`, and the
existing Supervisor token environment. The default local age identity is
`~/.local/share/homeassistant-automations/identity.txt`. Back up that file
privately. On a new workstation, restore the identity or pass its path with
`--identity`. The corresponding public recipient is in Git.

```sh
./setup run homeassistant --recipe manage-automations --apply -- checkout
# Edit setup_homeassistant/automations/worktree/automations.yaml
./setup run homeassistant --recipe manage-automations --apply -- diff
./setup run homeassistant --recipe manage-automations --apply -- seal
./setup run homeassistant --recipe manage-automations --apply -- deploy
git add setup_homeassistant/automations/automation-config.age
git commit -m 'chore(homeassistant): update automation definitions'
```

`diff` prints the private working changes. `seal` encrypts them for Git.
`deploy` applies that encrypted version to `ha`. It backs up any replaced
YAML under `/config/.automation-deploy-backups/`, runs `ha core check`, and
reloads the affected integrations.
A validation or reload error triggers rollback. Identical files require no
reload. Use `status` to compare the encrypted version with `ha`, and `check`
to validate the current Home Assistant configuration.

After pulling a changed bundle, use `checkout --replace` to refresh your
working copy once you have set aside any edits. Use `capture --replace` only
when you intend to adopt live definitions as the new Git version, such as
after recovering a change made in the UI. Keep existing automation IDs when
editing definitions so Home Assistant can associate them with the same
entities and traces.

The Xiaomi package uses the existing auto-refresh helper and administrator
token on `ha`. Set that helper up on replacement installs using its
[package instructions](../packages/xiaomi-home-auto-refresh/README.md).

The Mac mini package defines the two shell commands that connect and
disconnect the iMac display. On the first deployment, the manager moves any
matching legacy definitions out of `configuration.yaml` in the same
transaction. If they differ, reconcile the definitions before deployment.
On a replacement install, enable `homeassistant.packages` with
`!include_dir_named packages` and install the Xiaomi helper before deploying
the bundle. The display commands need an SSH identity readable by Home
Assistant Core and authorized on the Mac mini. Use the host, identity path,
and Node project path in the decrypted `packages/macmini_display.yaml`. The
Mac mini needs `npm` and the `my_appium` checkout with its Python virtual
environment and `display:connect` and `display:disconnect` scripts. The
imported commands preserve the old SSH options. To require host key
verification, provision a trusted
`known_hosts` file before changing the options in the package.

Scripts, scenes, integrations, and automation runtime state are covered by
the full Supervisor backup workflow below.

## Switch stereo speakers between two Mac minis

The `stereo-speakers` recipe installs `script.stereo_to_macminim2` and
`script.stereo_to_macminim4`. Use them as actions in automations or tap the
corresponding dashboard button. The Macs handle Bluetooth audio directly.
The Home Assistant host does not need a Bluetooth adapter for this workflow.

Run this from macOS with Python 3.8+ and key-based SSH to `ha` and each
remote Mac. Both Apple silicon Macs need Remote Login, Xcode Command Line
Tools, and Homebrew at `/opt/homebrew`. Their local hostnames and SSH aliases
must be `macminim2` and `macminim4`. Home Assistant Core needs to resolve
both .local names and reach port 22. Use the HAOS SSH and package layout
described above with passwordless sudo, PyYAML and the Supervisor environment.

Pair 立体声组合 once on each Mac. Look up its address under System Information
→ Bluetooth on each machine. The two members of the group may have different
addresses. Replace both sample values below. Add `--ha-host HOST` for a
different SSH alias.

```sh
./setup configure homeassistant --recipe stereo-speakers -- \
  --m2-address 00:11:22:33:44:55 --m4-address 00:11:22:33:44:66
./setup configure homeassistant --recipe stereo-speakers --apply -- \
  --m2-address 00:11:22:33:44:55 --m4-address 00:11:22:33:44:66
```

To also include a Windows PC (`win.local` with OpenSSH using Git Bash and
built-in PowerShell 5.1) and install the `switch_speaker` Xiaomi virtual event
automation that toggles between `win` and `macminim2`, add
`--win-address ADDRESS` (and optionally `--win-host HOST`, defaulting to
`win`). Setup installs `~/.local/share/ha-stereo/win.ps1` with a restricted
`ha-stereo` key, adds `/config/packages/stereo_win.yaml` defining
`script.stereo_to_win`, `script.stereo_toggle_m2_win`, and automation
`stereo_switch_speaker_m2_win`, and reloads `automation` alongside
`shell_command` and `script`. The Windows helper uses `BluetoothSetServiceState`
to connect and `IOCTL_BTH_DISCONNECT_DEVICE` to drop both A2DP and AVRCP
without disabling the A2DP service driver.

Setup installs blueutil and switchaudio-osx as needed. It copies blueutil
into a locally signed `~/Applications/Stereo Bluetooth.app` so macOS can
grant Bluetooth access independently of SSH. Allow its Bluetooth prompt on
each Mac when first used. Keep both users logged in and both Macs reachable.
The app is a snapshot of the installed binary. To refresh it after a Homebrew
upgrade, move the app aside and rerun setup.

Home Assistant keeps a dedicated key and pinned host keys in
`/config/.ssh/stereo*`. Each Mac restricts that key to the paired address
and the status, connect and disconnect operations in
`~/.local/share/ha-stereo/mac.py`. To change a paired address, remove only
the matching restricted `ha-stereo` entry from that Mac's authorized keys
before rerunning setup. The recipe manages `/config/stereo_switch.py` and
`/config/packages/stereo.yaml` separately from the encrypted automation bundle.
It checks Core and reloads shell commands and scripts when files change.

For an optional sidebar page, create a dashboard named 立体声组合 with URL
`stereo-speakers`. In the new dashboard's raw configuration editor, paste
the [two-button configuration](../packages/homeassistant/stereo/dashboard.json).
The recipe leaves existing dashboards alone. A switch checks the destination, disconnects the previous Mac and verifies
the new default audio output. If the target has no SSH response, the switch
exits with status 2 and Home Assistant asks the XiaoAI speaker
(`notify.xiaomi_cn_795725149_lx06_play_text_a_5_1`) to announce that the target
machine is offline without disconnecting the active host. If connecting fails,
it attempts to reconnect the previous host. Check Home Assistant notifications
for errors.

When updating or reloading automations, both
`setup_homeassistant/automation_remote.py` and the stereo deployer snapshot live
`automation.*` `on`/`off` states before calling `automation.reload` and restore
any automation whose state flipped (for example, entries with `initial_state`
in `automations.yaml`). Before editing automation YAML, sync live enabled/disabled
states from Home Assistant first so manual toggles are not lost.

## Play a series on macminim2 and launch a game on Windows

The `media-launch` recipe installs two Xiaomi virtual-event automations
listening on `event.xiaomi_cn_1180424385_hub1_virtual_event_e_4_1`:

- `media_play_series` (default event `play_series`): runs `plezy play <series>`
  on `macminim2` via a dedicated restricted SSH key (`/config/.ssh/media_ed25519`).
- `media_start_game` (default event `start_game`): launches
  `C:\Users\broliang\git\setup_windows\game.cmd <game>` in the logged-in
  Windows desktop session on `win` via an interactive scheduled task
  (`HaMediaLaunchGame`).

Copy the example config to the gitignored local file and customize the series
name, game alias, or virtual event names:

```sh
cp packages/homeassistant/media/media.example.json \
  packages/homeassistant/media/media.json
./setup configure homeassistant --recipe media-launch
./setup configure homeassistant --recipe media-launch --apply
```

Run from macOS with key-based SSH to `ha`, `macminim2`, and `win` (plus
`stereo-speakers` configured, `plezy` at `~/.local/bin/plezy` on `macminim2`,
and `C:\Users\broliang\git\setup_windows\game.cmd` on `win`). Both scripts
first call `stereo_switch.py ensure <host>` to connect the Bluetooth stereo
speaker to the target machine if it is not already connected (skipping offline
peers so a sleeping Mac mini M4 does not block switching). If the target host
has no SSH response, the script exits with status 2 and the XiaoAI speaker
(`notify.xiaomi_cn_795725149_lx06_play_text_a_5_1`) announces that the machine
is offline. Deploying uses `setup_homeassistant/automation_remote.py` to
preserve live `automation.*` enabled/disabled states across `automation.reload`.

## Configure Bluetooth passthrough and integration

Use `configure-bluetooth` from a Debian, Ubuntu, or macOS workstation with
OpenSSH access to both the Proxmox host (`pve`) and Home Assistant OS (`ha`).
The Home Assistant SSH login needs passwordless `sudo` and an administrator
long-lived access token at `/config/.home-assistant/token`.

Preview the command first without `--apply`, or run a live read-only check with
`--dry-run`:

```sh
./setup configure homeassistant --recipe configure-bluetooth
./setup configure homeassistant --recipe configure-bluetooth --apply -- --dry-run
```

Apply the USB passthrough and Home Assistant Bluetooth integration setup:

```sh
./setup configure homeassistant --recipe configure-bluetooth --apply
```

By default, the script auto-detects the `ha` VM on `pve` and the connected USB
Bluetooth adapter (class `e0:01:01` or `btusb`), blacklists and unloads `btusb`
on Proxmox so the host does not contend with the guest for the dongle, updates
`usb0` via `qm set`, waits for `hci0` inside Home Assistant OS, configures the
Bluetooth integration through the local Home Assistant API, and deletes stale
broken Bluetooth entries whose adapter is no longer present. Use `--pve-host`,
`--local-proxmox`, `--ha-host`, `--vmid`, `--vm-name`, `--usb-slot`,
`--usb-id VID:PID`, `--usb3`, `--token-file`, `--keep-stale`,
`--keep-host-btusb`, or `--skip-ha` to customize the run.

To automate both Proxmox USB Bluetooth passthrough and the Home Assistant
Bluetooth integration during a fresh install, VM provisioning, or `configure`
run, pass `--bluetooth` (and optionally `--bluetooth-usb VID:PID` or
`--bluetooth-slot usb0`) to `install-haos`, `provision-vm`, or `configure-haos`:

```sh
./setup run homeassistant --recipe install-haos --apply -- --vmid 106 --name haos-new --bluetooth
```

## Set up Home Assistant MCP for Codex

`install` and `configure` enable the MCP Server integration. Add
`--mcp-codex` to either command to also register the new server in Codex
on the workstation running the installer.

```sh
./setup run homeassistant --recipe install-haos --apply -- --vmid 106 --mcp-codex --mcp-name homeassistant-new
```

For an existing instance, run the `mcp` command with its base URL or the
specific MCP URL from Settings → System → AI.

```sh
./setup configure homeassistant --recipe configure-mcp --apply -- --target http://homeassistant.local:8123
```

Have the Codex CLI on your PATH and complete the Home Assistant OAuth
authorization in the browser. The command preserves an existing matching
entry. Use `--mcp-login` to retry OAuth for that entry and `--mcp-name` to
register a second Home Assistant instance under a distinct name. Start a
new Codex session after authorization to load the tools. See the
[Codex instructions in the Home Assistant MCP guide](https://www.home-assistant.io/integrations/mcp_server/#example-codex).

To install the MCP Server integration on an existing instance in the
same run, pass `--mcp-token-file /path/to/private/admin-token` with an
existing Home Assistant administrator access token. The installer uses
that token for the Home Assistant config flow and Codex authenticates
separately with OAuth.

## Check the Home Assistant MCP connection

Copy the endpoint from Settings → System → AI and use an existing Home
Assistant access token valid for that endpoint. See the
[Home Assistant MCP integration guide](https://www.home-assistant.io/integrations/mcp_server/).

```sh
./setup run homeassistant --recipe check-mcp --apply -- http://homeassistant.local:8123/api/mcp
```

The script reads `HA_TOKEN` or prompts for it. For a noninteractive check,
use `--token-stdin` to read an existing token from a private file or secret
store. It negotiates an MCP session and lists the available tools without
invoking them.

## Migrate an existing installation

Use `migrate.py` on your Mac or a Linux workstation with Python 3.8 or newer.
It uses the existing `ha` SSH alias to create a full encrypted Supervisor
backup. On a fresh HAOS installation it uploads the archive and restores the
Home Assistant configuration, integration entries, dashboards, automations,
users, local history, add-ons and their data, and other folders in the backup.
The source SSH add-on must provide Bash, curl, and Supervisor backup access in
its login environment. The destination uses the Home Assistant welcome screen
and needs no account, SSH add-on, or API token of its own.

### Back up the running VM

```sh
./setup run homeassistant --recipe backup --apply
```

The command prints the full archive path. It defaults to SSH alias `ha` and
creates a new private directory under `~/.local/share/homeassistant-migration/`
each time. Use `--source another-ha` or `--output-dir /path/to/private/storage`
to override those defaults. The directory holds `home-assistant.tar`, its
SHA-256 checksum, and `restore-key.txt`. Keep the key in private storage with a
recoverable copy and keep these files out of Git. The source keeps a copy in
its local Home Assistant backup list.

### Restore on the replacement

1. Boot a fresh [Home Assistant OS installation](https://www.home-assistant.io/installation/)
   for the replacement hardware. For Proxmox, use `provision` above with
   enough space for the restored data, and a network bridge
   with access to the add-on repositories. Use the new guest's IP and leave it
   at the welcome screen. Use the same CPU architecture where possible so the
   add-on images remain available. See the [HAOS virtual-machine images](https://www.home-assistant.io/installation/alternative/).
2. Take a final backup if the source changed. Shut down the old VM before
   starting the restore, or isolate the replacement from devices and services
   so two copies of your automations cannot control the same home.
3. Pass the printed archive path and the new machine's welcome-screen URL.
   Use a trusted LAN for the default HTTP welcome screen, or HTTPS with a
   trusted certificate.

   ```sh
   ./setup run homeassistant --recipe restore --apply -- \
     /path/to/home-assistant.tar --target http://192.168.1.50
   ```

   The script reads the key beside its own archives. When the key is stored
   separately, pass `--key-file /path/to/key.txt` with only the key in the file.
   It prompts if a protected archive has no accompanying key. Both commands
   default to an hour for long operations. Use `--timeout` in seconds to adjust.
4. Sign in with your existing Home Assistant account. Check **Settings → System
   → Repairs** and the add-ons after Core restarts. Reattach any USB radios or
   Proxmox passthrough devices. Reconfigure host networking, DHCP reservations,
   external databases, or other outside services where applicable.

If the target goes offline during the restore, the script waits for it to come
back and reports whether Home Assistant confirmed the job or only its restored
UI is reachable. If the script reports an error, check the replacement's
Supervisor logs from its console with `ha supervisor logs` before retrying. An
existing matching upload can be reused while the target is still at the welcome
screen. You can also upload the same archive and enter its key from the welcome
screen. See [Home Assistant's backup and restore guide](https://www.home-assistant.io/common-tasks/general/backups/).
