# Maintaining packages and recipes

Each package has a manifest at `packages/<name>/package.json`. Add scripts and
assets to the owning package directory. Names must match directory names. Aliases
are unique across the catalog. Use explicit workflow recipes for intentional
profiles.

## Native methods and built-in configuration

An `install` object maps OS names to one preferred manager method:

```json
"install": {
  "ubuntu": {"manager": "apt", "package": "docker.io"},
  "macos": {"manager": "brew", "package": "docker", "options": ["--cask"]}
}
```

Supported managers: `apt`, `brew`, `snap`, `pip`, `npm`, `go`. Options are restricted
to `--cask` for Brew and `--classic`/`--edge` for Snap. Setup uses the active or
managed virtual environment for pip. Other managers must already exist. OS mappings are explicit, with no
Ubuntu inheritance for derivatives. Validate changed package names against the
relevant upstream registry.

`configure` maps OS names to built-in identifiers: `git-aliases`, `vim-filetypes`,
`tmux-plugins`. These are narrow, repeatable operations in
`setup_tool/configuration.py`. Native install methods and built-in configuration
win over script defaults; `--recipe` explicitly selects a script alternative.

## Script recipes

Add a named entry under `recipes`:

```json
"recipes": {
  "configure-share": {
    "action": "configure",
    "os": ["ubuntu", "debian"],
    "script": "packages/example/scripts/configure.sh",
    "interpreter": "bash",
    "description": "Configure a named share",
    "effects": "Adds a dedicated share and restarts its service; preserves other shares.",
    "requires": ["python3", "sudo"],
    "parameters": {
      "SHARE_PATH": {"description": "Absolute directory to share", "required": true}
    }
  }
},
"defaults": {"configure": {"ubuntu": "configure-share", "debian": "configure-share"}}
```

Actions are `install`, `configure`, `run`, or `remove`. Only install/configure may
have defaults. `run` and `remove` always require explicit selection. Defaults must
point to a recipe supporting the same action and OS. Multiple alternatives without
a default are an error, never an invitation to run every recipe.

Set `"requires_venv": true` on recipes that install Python packages with
`"$SETUP_PYTHON" -m pip` or import those packages. Like native pip methods,
these recipes use the active virtual environment or a per-version environment
under `~/.venvs/`. Only execution may create it. The runner sets `SETUP_PYTHON`,
`VIRTUAL_ENV` and `PATH` for the child process and runs Python recipes with
the selected interpreter. Other recipes use the CLI interpreter.
`SETUP_CLI_PYTHON` always identifies the interpreter that launched setup.
The macOS PyYAML recipe uses it to query the user's site directory and
verify the import after installing with isolated pip.

Scripts must resolve inside their owning package directory or its matching
`setup_<name>/` workflow directory. Interpreters are `bash` (with
`-e -o pipefail`), `sh` (with `-e`), `python3` (the CLI interpreter), and `node`.
Package-directory scripts run from their script directory. Existing
`setup_<name>/` scripts retain the caller's working directory for relative
inputs and outputs. SSH recipes declare the OS of the computer running the CLI.

A parameter may have a `default` string and/or `required: true`. The CLI validates
keys, rejects unknown or duplicate values, and passes declared values as
`SETUP_<NAME>`. Use those values as data and quote them inside scripts. Reserved
runtime variables are `SETUP_REPO_ROOT`, `SETUP_PYTHON`, `SETUP_CLI_PYTHON`
and `SETUP_OS`.

Optional `arguments` metadata documents native script inputs. Use `prefix`
to select a fixed subcommand when the script exposes several operations:

```json
"arguments": {"prefix": ["restore"], "minimum": 1, "usage": "ARCHIVE [OPTIONS]"}
```

Arguments after `--` pass unchanged after the fixed prefix. The minimum counts
only caller-supplied arguments. Combined setup uses
`--install-arg=VALUE` or `--configure-arg=VALUE` instead. Never interpret arguments
with `eval` or `shell=True`. Scripts retaining Bash 4 features must declare
`bash_min_version: 4`; macOS's bundled Bash may be older.

Required inputs and the complete action selection are checked before any phase
runs. Command prerequisites are rechecked immediately before execution. For
combined setup, configuration prerequisites are deferred until after installation
because the package may supply them. Do not promise atomic rollback across phases.

A `references` array can link related source files or assets, but executable
scripts belong in `recipes`. References are not executed implicitly. `notes`
should explain release restrictions, pinned versions, remaining manual steps,
and prerequisites that cannot be checked mechanically.

## Maintenance checks

Run the test suite with a Python interpreter that has PyYAML available for
the Home Assistant migration tests. `./setup install pyyaml --apply` installs
it for Ubuntu's system Python or for the Python running setup on macOS.

```sh
./setup validate
python3 -m unittest discover -s tests -v
./setup docs > docs/packages.md
./setup docs --check
```

Tests must not install software. Use fixture executables, temporary configurations,
and mocked downloads. The suite previews every catalog recipe without allowing
subprocesses, parses shell/Python code, checks migration destinations and complete script
coverage, and exercises phase ordering and failure handling with temporary scripts.

The historical relocation map is `docs/recipe-migration.json`. Keep its destination
paths current when moving files; its old paths exist only in Git history. Preserve sibling helper
files (such as account-monitor tests and IINA's repository list). New implementation
work belongs under the package. Do not reintroduce the removed legacy folder or
root compatibility links; use commits `6f4f6d1` and `4d99aa9` for historical inspection.
