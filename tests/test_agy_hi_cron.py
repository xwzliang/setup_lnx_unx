import os
import plistlib
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest


INSTALLER = Path(__file__).resolve().parents[1] / 'packages/agy/scripts/setup_hi_cron.py'
CODEX_INSTALLER = Path(__file__).resolve().parents[1] / 'packages/codex-cron/scripts/workflows/setup_codex_hi_cron.sh'
CODEX_JOB = b'# BEGIN codex-hi-cron\n0 5 * * * codex-greeting\n# END codex-hi-cron\n'


def setup_command(macos):
    entry = f"import setup_hi_cron; setup_hi_cron.main(macos={macos!r})"
    return [sys.executable, '-c', entry]


class GreetingCronTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="agy user's ")
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.crontab = self.home / 'installed'
        self.directory = self.home / '.local/share/agy-hi-cron'
        self.env = dict(os.environ, HOME=str(self.home), PYTHONPATH=str(INSTALLER.parent), PATH=f'{self.home}:/usr/bin:/bin')
        self.executable('crontab', '''
if [ "$1" = -l ]; then
    if [ -f "$HOME/installed" ]; then cat "$HOME/installed"; exit; fi
    echo "crontab: no crontab for tester" >&2; exit 1
fi
if [ "$1" = - ]; then cat > "$HOME/installed"; else cat "$1" > "$HOME/installed"; fi
''')
        self.executable('agy', '''
if [ "$1" = models ]; then echo "${TEST_MODEL:-gemini-4-hydrogen-low}   Gemini 4"; exit; fi
printf '%s\\n' "$@" >> "$HOME/calls"
pwd > "$HOME/workdir"
echo hi
exit "${TEST_RESULT:-0}"
''')

    def executable(self, name, script):
        path = self.home / name
        path.write_text('#!/bin/sh\n' + script)
        path.chmod(0o700)

    def install(self, **env):
        return subprocess.run(setup_command(False), env={**self.env, **env},
                              capture_output=True, text=True)

    def test_preserves_codex_and_runs_once_per_slot(self):
        self.crontab.write_bytes(CODEX_JOB)
        for _ in range(2):
            result = self.install()
            self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.crontab.read_text().splitlines()
        self.assertEqual(lines[:4], [*CODEX_JOB.decode().splitlines(), '# BEGIN agy-hi-cron'])
        self.assertEqual(lines[7:], ['# END agy-hi-cron'])
        jobs = [line.split(' ', 5) for line in lines[4:7]]
        self.assertEqual([' '.join(job[:5]) for job in jobs], ['0 5 * * *', '5 10 * * *', '10 15 * * *'])
        self.assertEqual(len({job[5] for job in jobs}), 1)
        self.assertEqual((self.directory / 'crontab.before-first-install').read_bytes(), CODEX_JOB)
        calls = self.home / 'calls'
        self.assertFalse(calls.exists())
        command = shlex.split(jobs[0][5])
        result = subprocess.run(command, env=dict(self.env, PATH='/usr/bin:/bin', TEST_RESULT='7'))
        self.assertEqual(result.returncode, 7)
        self.assertIn('Exit status: 7', (self.directory / 'latest.log').read_text())
        subprocess.run(command, check=True, env=self.env)
        self.assertEqual(calls.read_text().splitlines(), [
            '--model', 'gemini-4-hydrogen-low', '--print-timeout', '5m', '-p', 'Reply only hi. Do not use tools.'
        ])
        self.assertEqual(Path((self.home / 'workdir').read_text().strip()).resolve(),
                         (self.directory / 'work').resolve())

    def test_new_crontab_and_unavailable_model(self):
        result = self.install(TEST_MODEL='another-model')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.crontab.exists())
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.directory / 'crontab.before-first-install').read_bytes(), b'')

    def test_installs_missing_cli_and_reuses_it_outside_path(self):
        (self.home / 'agy').rename(self.home / 'fake-cli')
        self.executable('curl', '''
[ "$1" = -fsSL ] && [ "$2" = -o ] &&
    [ "$4" = https://antigravity.google/cli/install.sh ] || exit 1
cat > "$3" <<'INSTALLER'
[ "$#" = 2 ] && [ "$1" = -d ] && [ "$2" = "$HOME/.local/bin" ] || exit 1
mkdir -p "$2"
cp "$HOME/fake-cli" "$2/agy"
INSTALLER
''')
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('.local/bin/agy', self.crontab.read_text())
        self.executable('curl', 'exit 1')
        self.assertEqual(self.install().returncode, 0)

    def test_download_failure_preserves_existing_schedule(self):
        (self.home / 'agy').unlink()
        self.executable('curl', 'exit 22')
        self.crontab.write_bytes(CODEX_JOB)
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(self.crontab.read_bytes(), CODEX_JOB)

    def test_reuses_saved_account_for_setup_and_scheduled_run(self):
        # Simulate a CLI that can see its saved profile only in local keyring mode.
        self.executable('agy', '''
[ -z "$SSH_CONNECTION$SSH_CLIENT$SSH_TTY" ] && [ -f "$HOME/saved-profile" ] || {
    echo 'Please sign in to view available models' >&2; exit 1;
}
case "$1" in
    models) echo gemini-4-hydrogen-low ;;
    --model) echo hi ;;
    *) exit 8 ;;
esac
''')
        self.env.update(SSH_CONNECTION='remote', SSH_CLIENT='client', SSH_TTY='tty')
        self.assertNotEqual(self.install().returncode, 0)
        self.assertFalse(self.crontab.exists())
        (self.home / 'saved-profile').touch()
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        job = self.crontab.read_text().splitlines()[1].split(' ', 5)[5]
        subprocess.run(shlex.split(job), env=self.env, check=True)
        self.assertIn('\nhi\n', (self.directory / 'latest.log').read_text())

    def test_macos_migrates_to_login_session_and_removes_both_schedules(self):
        self.executable('launchctl', """
case "$1" in
    print) case "$2" in */local.agy-hi-cron) [ -f "$HOME/loaded" ] || exit 113 ;; esac ;;
    enable) ;;
    bootstrap) [ -z "$FAIL_BOOTSTRAP" ] || exit 5; cp "$3" "$HOME/loaded" ;;
    bootout) rm "$HOME/loaded" ;;
    *) exit 2 ;;
esac
""")
        self.crontab.write_bytes(CODEX_JOB)
        self.assertEqual(self.install().returncode, 0)
        legacy = self.crontab.read_bytes()
        macos = setup_command(True)
        failure = subprocess.run(macos, env=dict(self.env, FAIL_BOOTSTRAP='1'), capture_output=True)
        self.assertNotEqual(failure.returncode, 0)
        self.assertEqual(self.crontab.read_bytes(), legacy)
        for _ in range(2):
            subprocess.run(macos, env=self.env, check=True, capture_output=True)
        self.assertEqual(self.crontab.read_bytes(), CODEX_JOB)
        agent = plistlib.loads((self.home / 'loaded').read_bytes())
        self.assertEqual(agent['StartCalendarInterval'],
                         [{'Hour': 5, 'Minute': 0}, {'Hour': 10, 'Minute': 5}, {'Hour': 15, 'Minute': 10}])
        subprocess.run(agent['ProgramArguments'], env=self.env, check=True)
        self.assertIn('hi', (self.directory / 'latest.log').read_text())
        for _ in range(2):
            subprocess.run([*macos, '--remove'], env=self.env, check=True, capture_output=True)
        self.assertFalse((self.home / 'loaded').exists())
        self.assertFalse((self.home / 'Library/LaunchAgents/local.agy-hi-cron.plist').exists())
        self.assertEqual(self.crontab.read_bytes(), CODEX_JOB)

    def test_read_failure_and_unclosed_marker_preserve_crontab(self):
        before = CODEX_JOB + b'# BEGIN agy-hi-cron\nmanual-job\n'
        self.crontab.write_bytes(before)
        self.assertNotEqual(self.install().returncode, 0)
        self.executable('crontab', 'if [ "$1" = -l ]; then echo denied >&2; exit 1; fi\ncat > "$HOME/installed"')
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(self.crontab.read_bytes(), before)

    def test_either_schedule_can_be_removed_independently(self):
        self.crontab.write_bytes(CODEX_JOB)
        self.assertEqual(self.install().returncode, 0)
        agy_job = self.crontab.read_bytes()[len(CODEX_JOB):]
        legacy = b''.join(
            f'{slot} * * * /bin/sh {self.home}/.local/bin/codex-hi-cron.sh\n'.encode()
            for slot in ('0 5', '5 10', '10 15')
        )
        custom = f'1 5 * * * /bin/sh {self.home}/.local/bin/codex-hi-cron.sh\n'.encode()
        for command, expected in (
            (setup_command(False), CODEX_JOB + legacy + custom),
            (['sh', str(CODEX_INSTALLER)], agy_job + custom),
        ):
            with self.subTest(command=command):
                self.crontab.write_bytes(CODEX_JOB + legacy + agy_job + custom)
                for _ in range(2):
                    subprocess.run([*command, '--remove'], env=self.env, check=True, capture_output=True)
                    self.assertEqual(self.crontab.read_bytes(), expected)
                self.assertTrue((self.directory / 'run.py').exists())

    def test_codex_recipe_operates_on_existing_codex_cron_schedule(self):
        self.executable('codex', '''
case "$1 $2" in
    'login status') echo 'Logged in using ChatGPT' ;;
    'exec --help') echo '--ignore-user-config --ephemeral --skip-git-repo-check --output-last-message' ;;
    *) exit 1 ;;
esac
''')
        setup = Path(__file__).resolve().parents[1] / 'setup'
        configure = [sys.executable, str(setup), 'configure']
        new = [*configure, 'codex', '--recipe', 'setup-hi-cron', '--apply']
        old = [*configure, 'codex-cron', '--apply']
        self.assertEqual(self.install().returncode, 0)
        agy_only = self.crontab.read_bytes()
        subprocess.run(old, env=self.env, check=True, capture_output=True)
        both = self.crontab.read_bytes()
        self.assertIn(b'# BEGIN codex-hi-cron\n', both)
        subprocess.run(new, env=self.env, check=True, capture_output=True)
        self.assertEqual(self.crontab.read_bytes(), both)
        subprocess.run([*new, '--', '--remove'], env=self.env, check=True, capture_output=True)
        self.assertEqual(self.crontab.read_bytes(), agy_only)

    def test_removal_with_no_crontab_or_broken_markers(self):
        for name, command in (
            ('agy', setup_command(False)),
            ('codex', ['sh', str(CODEX_INSTALLER)]),
        ):
            with self.subTest(name=name):
                subprocess.run([*command, '--remove'], env=self.env, check=True, capture_output=True)
                self.assertFalse(self.crontab.exists())
                before = f'# BEGIN {name}-hi-cron\n# BEGIN unrelated\n* * * * * other\n# END {name}-hi-cron\n'.encode()
                self.crontab.write_bytes(before)
                result = subprocess.run([*command, '--remove'], env=self.env, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.crontab.read_bytes(), before)
                self.crontab.unlink()
