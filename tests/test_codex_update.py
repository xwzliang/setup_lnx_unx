"""Exercise the updater with fake Codex/curl; never download or install software."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'packages/codex/scripts/update.sh'


class CodexUpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.log = self.root / 'events'
        self.environment = dict(
            os.environ, PATH=str(self.root) + ':/usr/bin:/bin',
            CODEX_NON_INTERACTIVE='false', FIXTURE_ROOT=str(self.root),
        )
        binary = self.root / 'packages/standalone/version/bin/codex'
        binary.parent.mkdir(parents=True)
        binary.write_text('''#!/bin/sh
printf '%s\\n' "$*" >> "$FIXTURE_ROOT/events"
case "$*" in
    --version)
        if [ -f "$FIXTURE_ROOT/installed" ]; then
            echo codex-cli-new
        else
            echo codex-cli-old
        fi
        ;;
    'app-server daemon update --from-cli --yes')
        [ -f "$FIXTURE_ROOT/installed" ] || exit 91
        [ "${FIXTURE_DAEMON_STATUS:-0}" = 0 ] || exit "$FIXTURE_DAEMON_STATUS"
        touch "$FIXTURE_ROOT/synchronized"
        if [ "${FIXTURE_DAEMON_RUNNING:-true}" = true ]; then
            echo '{"status":"updated","installedVersion":"new","runningVersion":"new"}'
        else
            echo '{"status":"updated","installedVersion":"new","runningVersion":null}'
        fi
        ;;
    *) exit 93 ;;
esac
''')
        binary.chmod(0o755)
        (self.root / 'codex').symlink_to(binary)
        # Match the official installer's noninteractive contract, even when the
        # caller explicitly has prompts enabled and supplies an affirmative input.
        installer = self.root / 'installer'
        installer.write_text('''#!/bin/sh
if [ "${CODEX_NON_INTERACTIVE:-false}" != 1 ]; then
    echo 'Start Codex now? [y/N]'
    exit 94
fi
echo installer >> "$FIXTURE_ROOT/events"
if [ "${FIXTURE_INSTALL_STATUS:-0}" != 0 ]; then
    exit "$FIXTURE_INSTALL_STATUS"
fi
touch "$FIXTURE_ROOT/installed"
''')
        curl = self.root / 'curl'
        curl.write_text('''#!/bin/sh
while [ "$1" != --output ]; do shift; done
cp "$FIXTURE_ROOT/installer" "$2"
exit "${FIXTURE_DOWNLOAD_STATUS:-0}"
''')
        curl.chmod(0o755)

    def run_update(self, **environment):
        return subprocess.run(
            ['bash', str(SCRIPT)], env=dict(self.environment, **environment),
            input='y\n', capture_output=True, text=True, timeout=10,
        )

    def events(self):
        return self.log.read_text().splitlines()

    def test_updates_cli_and_daemon_without_prompts(self):
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.events(), [
            '--version', 'installer', '--version',
            'app-server daemon update --from-cli --yes',
        ])
        self.assertIn('codex-cli-old', result.stdout)
        self.assertIn('codex-cli-new', result.stdout)
        self.assertIn('"runningVersion":"new"', result.stdout)
        self.assertNotIn('Start Codex now?', result.stdout + result.stderr)
        self.assertIn('Update complete.', result.stdout)

    def test_download_failure_does_not_run_installer_or_touch_daemon(self):
        result = self.run_update(FIXTURE_DOWNLOAD_STATUS='22')
        self.assertEqual(result.returncode, 22)
        self.assertEqual(self.events(), ['--version'])
        self.assertNotIn('Update complete.', result.stdout)

    def test_install_failure_does_not_touch_daemon(self):
        result = self.run_update(FIXTURE_INSTALL_STATUS='23')
        self.assertEqual(result.returncode, 23)
        self.assertEqual(self.events(), ['--version', 'installer'])
        self.assertNotIn('Update complete.', result.stdout)

    def test_daemon_update_failure_is_not_reported_as_success(self):
        result = self.run_update(FIXTURE_DAEMON_STATUS='24')
        self.assertEqual(result.returncode, 24)
        self.assertEqual(self.events()[-1], 'app-server daemon update --from-cli --yes')
        self.assertNotIn('Update complete.', result.stdout)

    def test_updates_stopped_daemon_package_without_starting_it(self):
        result = self.run_update(FIXTURE_DAEMON_RUNNING='false')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.events(), [
            '--version', 'installer', '--version',
            'app-server daemon update --from-cli --yes',
        ])
        self.assertIn('"installedVersion":"new"', result.stdout)
        self.assertIn('"runningVersion":null', result.stdout)
        self.assertIn('Update complete.', result.stdout)

    def test_refuses_other_installation(self):
        (self.root / 'codex').unlink()
        (self.root / 'codex').write_text('#!/bin/sh\nexit 99\n')
        (self.root / 'codex').chmod(0o755)
        result = self.run_update()
        self.assertEqual(result.returncode, 1)
        self.assertIn('standalone', result.stderr)
        self.assertFalse(self.log.exists())
