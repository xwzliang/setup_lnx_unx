# OpenCode with a Home GPU gateway

Run these commands in the setup repository on the machine where OpenCode
will edit files and run tools. Prompts, file context and tool results go to the
inference server. Only connect to a trusted server. Keep one key per device.

The recipes support Ubuntu, Debian and macOS on x86-64 or ARM64. Use Python
3.9+, curl and, for remote enrollment, OpenSSH scp. You need access to the
gateway's HTTPS port and either the SSH export or a local copy. The installer
verifies the SHA-256 of the matching [OpenCode 2.6.4 release](https://github.com/anomalyco/opencode/releases/tag/v2.6.4).
It requires no root privileges.

## Install and enroll

Set `source_dir` to the export directory supplied by your gateway operator.
It must contain `opencode.json`, `ca.pem` and `laptop-gpu.key`. A local absolute
directory works too. Set `--set KEY_FILE=workstation.key` for a different
device filename. Never pass the key contents to the setup CLI.

```sh
source_dir='user@gpu-host:/absolute/path/to/export'
./setup setup opencode --set GPU_SOURCE="$source_dir"
./setup setup opencode --set GPU_SOURCE="$source_dir" --apply
export PATH="$HOME/.local/bin:$PATH"
opencode --version
./setup run opencode --recipe check --apply
```

The first setup command previews the steps. The second installs the CLI,
copies just the three files with scp or from the local directory, and checks
authenticated health and model discovery with certificate verification.
The check trusts only the supplied CA and requires the gateway address
in the certificate's subject alternative names. This also works with the
original gateway certificates without key identifiers on Python 3.13.
Verify the server SSH host key on first use. SSH can prompt for your password
for each file. The configuration step fails if the HTTPS service is unavailable
or its models differ from the export.

For a pre-downloaded official archive, add
`--set OPENCODE_ARCHIVE=/absolute/path/to/archive` to the installation or
combined command. The same checksum check applies. Repeat installations reuse
a verified binary. To install the CLI alone, use `./setup install opencode --apply`.

## Use and test

Keep `$HOME/.local/bin` first on PATH in future shells, or use the absolute
launcher path below. Close existing OpenCode processes after enrollment or key
rotation. Use a new standalone process to avoid stale background settings.

```sh
"$HOME/.local/bin/opencode" models --standalone
./setup run opencode --recipe check --apply -- --chat
cd /path/to/your/project
"$HOME/.local/bin/opencode" --standalone
```

The basic check lists the gateway routes without allocating the GPU.
The optional chat check sends a small Python question from an empty directory
to the configured default model. It expects 42. This can trigger a movie pause
and take several minutes on a cold GPU. Use `/models` in OpenCode to select
a different Home GPU route. Your ordinary `opencode` command uses the same
provider when it resolves to the installed launcher.

## Manual copy and key rotation

For explicit control over copying, use a private temporary directory and
import the same files with the local source option. The following example uses
a subshell to keep the cleanup trap local.

```sh
(
  set -e
  umask 077
  tmp=$(mktemp -d)
  trap 'rm -f "$tmp/opencode.json" "$tmp/ca.pem" "$tmp/laptop-gpu.key" && rmdir "$tmp"' EXIT
  scp "$source_dir/opencode.json" "$source_dir/ca.pem" "$source_dir/laptop-gpu.key" "$tmp/"
  ./setup setup opencode --set GPU_SOURCE="$tmp" --apply
)
```

To import a new key or CA without reinstalling the binary, use the updated
trusted export and rerun the check.

```sh
./setup configure opencode --set GPU_SOURCE="$source_dir" --set KEY_FILE=workstation.key --apply
./setup run opencode --recipe check --apply
```

## Files and scope

- The executable is under `~/.local/lib/setup_lnx_unx/`. The launcher at
  `~/.local/bin/opencode` sets `HOME_GPU_API_KEY` and `NODE_EXTRA_CA_CERTS`
  for the OpenCode process and its children. It disables automatic updates
  for this pinned client. No shell startup file or system trust store changes.
- Under `~/.config/opencode` (or `$XDG_CONFIG_HOME/opencode`), the recipe
  merges the `home` provider into `opencode.json` and selects the exported
  model. It keeps unrelated settings and saves a private backup of changed
  JSON. It refuses conflicting launchers, JSONC and unrelated providers named
  `home`. The launcher reads `home-gpu/api.key` and `home-gpu/ca.pem`, both
  mode 0600. The JSON contains an environment reference.
- If discovery returns HTTP 401, obtain a current device key. For certificate
  errors, verify the CA and the address in the export. Keep TLS checks enabled.
  For stale clients, check `command -v opencode` and try `--standalone`.
