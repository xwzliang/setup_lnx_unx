"""Install Plezy series and Windows game launch automations on Home Assistant."""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
KEY = "/config/.ssh/media_ed25519"
DEFAULT_CONFIG = HERE / "media.json"
EVENT_ENTITY = "event.xiaomi_cn_1180424385_hub1_virtual_event_e_4_1"
TTS_ENTITY = "notify.xiaomi_cn_795725149_lx06_play_text_a_5_1"

WIN_INSTALL = r"""set -e
umask 077
entry="$1"
key_body="$2"
helper="$HOME/.local/share/ha-media/win.ps1"
auth="$HOME/.ssh/authorized_keys"
mkdir -p "$(dirname "$helper")" "$HOME/.ssh"
chmod 700 "$HOME/.ssh"
if [ -f "$auth" ] && ! awk -v body="$key_body" -v entry="$entry" '$0 != entry { for (i=1; i<=NF; i++) if ($i == body) exit 1 }' "$auth"; then
  echo "This media key already has a different command. Review authorized_keys." >&2
  exit 1
fi
tmp="$(mktemp)"
cat > "$tmp"
if [ ! -f "$helper" ] || ! cmp -s "$tmp" "$helper"; then
  mv "$tmp" "$helper"
else
  rm -f "$tmp"
fi
if [ ! -f "$auth" ] || ! grep -Fqx -- "$entry" "$auth"; then
  if [ -s "$auth" ] && [ "$(tail -c1 "$auth" | wc -l)" -eq 0 ]; then
    printf '\n' >> "$auth"
  fi
  printf '%s\n' "$entry" >> "$auth"
fi
"""


def execute(host, argv, payload=""):
    cmd = [*SSH, "--", host, shlex.join(argv)] if host else argv
    return subprocess.run(cmd, input=payload, text=True, check=True, stdout=subprocess.PIPE).stdout


def ha_python(host, source, payload=""):
    argv = ["sudo", "-n", "--preserve-env=SUPERVISOR_TOKEN", "python3", "-c", source]
    return execute(host, ["bash", "-lc", "exec " + shlex.join(argv)], payload)


def _check_text(value, label, max_len=120):
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_len or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ValueError(f"{label} must be a single line (1-{max_len} characters).")
    return cleaned


def load_media_config(path):
    if not path.is_file():
        raise SystemExit(
            f"Missing media config at {path}. Copy {HERE / 'media.example.json'} to {path} and customize it."
        )
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("media config must be a JSON object.")
    series = raw.get("series")
    game = raw.get("game")
    if not isinstance(series, dict) or not isinstance(game, dict):
        raise ValueError("media config must contain 'series' and 'game' objects.")
    series_name = _check_text(series.get("name"), "series.name")
    series_event = _check_text(series.get("event"), "series.event", 80)
    game_name = _check_text(game.get("name"), "game.name", 80)
    if not re.fullmatch(r"[A-Za-z0-9._-]+", game_name):
        raise ValueError("game.name must contain only letters, digits, '.', '_', or '-'.")
    game_event = _check_text(game.get("event"), "game.event", 80)
    if series_event == game_event:
        raise ValueError("series.event and game.event must be different.")
    return {
        "series": {"name": series_name, "event": series_event},
        "game": {"name": game_name, "event": game_event},
    }


def render_media_yaml(cfg):
    series_event = json.dumps(cfg["series"]["event"], ensure_ascii=False)
    game_event = json.dumps(cfg["game"]["event"], ensure_ascii=False)
    return f"""shell_command:
  media_play_series: /usr/local/bin/python3 /config/media_launch.py series
  media_start_game: /usr/local/bin/python3 /config/media_launch.py game

script:
  media_play_series:
    alias: 播放剧集 · Plezy
    icon: mdi:television-play
    sequence:
      - action: shell_command.stereo_ensure_macminim2
        response_variable: speaker_result
      - if: "{{{{ speaker_result.returncode == 2 }}}}"
        then:
          - action: notify.send_message
            target:
              entity_id: {TTS_ENTITY}
            data:
              message: "{{{{ '---\\n[\\\"Mac mini M2 离线，无法播放剧集\\\"]' }}}}"
          - action: persistent_notification.create
            data:
              title: 播放剧集 · Plezy
              message: "{{{{ speaker_result.stderr }}}}"
              notification_id: media_launch_error
          - stop: "{{{{ speaker_result.stderr }}}}"
            error: true
      - if: "{{{{ speaker_result.returncode != 0 }}}}"
        then:
          - action: persistent_notification.create
            data:
              title: 播放剧集 · 蓝牙音箱
              message: "{{{{ speaker_result.stderr }}}}"
              notification_id: stereo_switch_error
      - action: shell_command.media_play_series
        response_variable: result
      - if: "{{{{ result.returncode != 0 }}}}"
        then:
          - if: "{{{{ result.returncode == 2 }}}}"
            then:
              - action: notify.send_message
                target:
                  entity_id: {TTS_ENTITY}
                data:
                  message: "{{{{ '---\\n[\\\"Mac mini M2 离线，无法播放剧集\\\"]' }}}}"
          - action: persistent_notification.create
            data:
              title: 播放剧集 · Plezy
              message: "{{{{ result.stderr }}}}"
              notification_id: media_launch_error
          - stop: "{{{{ result.stderr }}}}"
            error: true
      - action: persistent_notification.dismiss
        data:
          notification_id: media_launch_error
  media_start_game:
    alias: 启动游戏 · Windows
    icon: mdi:controller
    sequence:
      - action: shell_command.stereo_ensure_win
        response_variable: speaker_result
      - if: "{{{{ speaker_result.returncode == 2 }}}}"
        then:
          - action: notify.send_message
            target:
              entity_id: {TTS_ENTITY}
            data:
              message: "{{{{ '---\\n[\\\"Windows 离线，无法启动游戏\\\"]' }}}}"
          - action: persistent_notification.create
            data:
              title: 启动游戏 · Windows
              message: "{{{{ speaker_result.stderr }}}}"
              notification_id: media_launch_error
          - stop: "{{{{ speaker_result.stderr }}}}"
            error: true
      - if: "{{{{ speaker_result.returncode != 0 }}}}"
        then:
          - action: persistent_notification.create
            data:
              title: 启动游戏 · 蓝牙音箱
              message: "{{{{ speaker_result.stderr }}}}"
              notification_id: stereo_switch_error
      - action: shell_command.media_start_game
        response_variable: result
      - if: "{{{{ result.returncode != 0 }}}}"
        then:
          - if: "{{{{ result.returncode == 2 }}}}"
            then:
              - action: notify.send_message
                target:
                  entity_id: {TTS_ENTITY}
                data:
                  message: "{{{{ '---\\n[\\\"Windows 离线，无法启动游戏\\\"]' }}}}"
          - action: persistent_notification.create
            data:
              title: 启动游戏 · Windows
              message: "{{{{ result.stderr }}}}"
              notification_id: media_launch_error
          - stop: "{{{{ result.stderr }}}}"
            error: true
      - action: persistent_notification.dismiss
        data:
          notification_id: media_launch_error

automation:
  - id: media_play_series
    alias: 播放剧集 · Plezy
    description: Run plezy play on macminim2 when the configured virtual event fires.
    mode: single
    triggers:
      - trigger: state
        entity_id:
          - {EVENT_ENTITY}
        not_to:
          - unknown
          - unavailable
    conditions:
      - condition: state
        entity_id: {EVENT_ENTITY}
        state:
          - {series_event}
        attribute: 事件名称
    actions:
      - action: script.media_play_series
  - id: media_start_game
    alias: 启动游戏 · Windows
    description: Run game.cmd on win when the configured virtual event fires.
    mode: single
    triggers:
      - trigger: state
        entity_id:
          - {EVENT_ENTITY}
        not_to:
          - unknown
          - unavailable
    conditions:
      - condition: state
        entity_id: {EVENT_ENTITY}
        state:
          - {game_event}
        attribute: 事件名称
    actions:
      - action: script.media_start_game
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ha-host", default="ha")
    parser.add_argument("--mac-host", default="macminim2")
    parser.add_argument("--win-host", default="win")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()

    cfg = load_media_config(args.config)
    local = execute(None, ["scutil", "--get", "LocalHostName"]).strip().lower()
    key = ha_python(args.ha_host, """
import pathlib, subprocess, os
os.umask(0o077)
key = pathlib.Path('/config/.ssh/media_ed25519')
key.parent.mkdir(exist_ok=True)
if not key.exists():
    subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-C','ha-media','-f',str(key)],check=True)
print(subprocess.check_output(['ssh-keygen','-y','-f',str(key)],text=True).strip())
""").strip()
    if not re.fullmatch(r"ssh-ed25519 [a-zA-Z0-9+/=]+( ha-media)?", key):
        raise SystemExit("Unexpected SSH public key response")

    ssh_conf = [f"""IdentityFile {KEY}
IdentitiesOnly yes
BatchMode yes
ConnectTimeout 5
StrictHostKeyChecking yes
UserKnownHostsFile /config/.ssh/media_hosts
"""]
    hosts = []

    mac_conn = None if local == args.mac_host.lower() else args.mac_host
    print(f"Preparing {args.mac_host} …", flush=True)
    mac_local = execute(mac_conn, ["scutil", "--get", "LocalHostName"]).strip().lower()
    mac_user = execute(mac_conn, ["id", "-un"]).strip()
    if not re.fullmatch(r"[a-zA-Z0-9._-]+", mac_user):
        raise SystemExit("Unexpected Mac account name")
    mac_pin = execute(mac_conn, ["cat", "/etc/ssh/ssh_host_ed25519_key.pub"]).split()
    if mac_pin[0] != "ssh-ed25519":
        raise SystemExit("Expected an Ed25519 SSH host key")
    execute(mac_conn, ["/usr/bin/python3", "-c", (HERE / "install_mac.py").read_text(), key],
            (HERE / "mac.py").read_text())
    hosts.append(f"{mac_local}.local ssh-ed25519 {mac_pin[1]}\n")
    ssh_conf.append(f"Host {args.mac_host}\n  HostName {mac_local}.local\n  User {mac_user}\n")

    print(f"Preparing {args.win_host} …", flush=True)
    if execute(args.win_host, ["hostname"]).strip().lower() != "win":
        raise SystemExit(f"Unexpected Windows host for {args.win_host}")
    win_user = execute(args.win_host, ["id", "-un"]).strip()
    if not re.fullmatch(r"[a-zA-Z0-9._-]+", win_user):
        raise SystemExit("Unexpected Windows account name")
    win_home = execute(args.win_host, ["cygpath", "-m", execute(args.win_host, ["printenv", "HOME"]).strip()]).strip()
    win_pin = execute(args.win_host, ["cat", "/c/ProgramData/ssh/ssh_host_ed25519_key.pub"]).split()
    if win_pin[0] != "ssh-ed25519":
        raise SystemExit("Expected an Ed25519 SSH host key")
    helper_win = f"{win_home}/.local/share/ha-media/win.ps1"
    command = (
        f"powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass "
        f"-File {shlex.quote(helper_win)}"
    )
    entry = f'restrict,command="{command}" {key}'
    execute(args.win_host, ["sh", "-c", WIN_INSTALL, "install-win", entry, key.split()[1]],
            (HERE / "win.ps1").read_text())
    hosts.append(f"win.local ssh-ed25519 {win_pin[1]}\n")
    ssh_conf.append(f"Host {args.win_host}\n  HostName win.local\n  User {win_user}\n  AddressFamily inet\n")

    deployed_cfg = {
        "series": {**cfg["series"], "host": args.mac_host},
        "game": {**cfg["game"], "host": args.win_host},
    }
    files = {
        ".ssh/media.conf": "".join(ssh_conf),
        ".ssh/media_hosts": "".join(hosts),
        "media_config.json": json.dumps(deployed_cfg, ensure_ascii=False, indent=2) + "\n",
        "media_launch.py": (HERE / "media_launch.py").read_text(encoding="utf-8"),
        "packages/media.yaml": render_media_yaml(cfg),
    }
    worker = (HERE.parents[2] / "setup_homeassistant/automation_remote.py").read_text(encoding="utf-8")
    deploy = (HERE / "deploy.py").read_text(encoding="utf-8")
    print(ha_python(args.ha_host, deploy, json.dumps([worker, files])).strip())


if __name__ == "__main__":
    main()
