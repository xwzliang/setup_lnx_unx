"""Use consistent Finder file references across the iMac's mixed SMB volumes."""

from pathlib import Path
import re
from tempfile import TemporaryDirectory


HOSTS = ("imac._smb._tcp.local", "imac.local", "imac")
COMMENT = (
    "# Keep Finder references valid when the iMac shares HFS+ and exFAT\n"
    "# volumes on one SMB session. Use client-side IDs from the first mount.\n"
)


def configure(text):
    # Edit only the matching sections. Re-serializing the whole file would
    # discard comments and can change the case of other SMB preferences.
    newline = "\r\n" if "\r\n" in text else "\n"
    sections = re.split(r"(?m)(?=^[ \t]*\[)", text)
    missing = list(HOSTS)
    for index, section in enumerate(sections):
        header = re.match(r"[ \t]*\[([^\]\r\n]+)\]", section)
        if not header or header[1] not in HOSTS:
            continue
        if header[1] in missing:
            missing.remove(header[1])
        section, count = re.subn(
            r"(?m)^([ \t]*file_ids_off[ \t]*=[ \t]*)[^ \t\r\n#;]*", r"\g<1>yes", section
        )
        if not count:
            first, _, rest = section.partition("\n")
            section = first.rstrip("\r") + newline + "file_ids_off=yes" + newline + rest
        sections[index] = section

    result = "".join(sections)
    if missing:
        if not result:
            result = COMMENT
        elif not result.endswith(newline * 2):
            result += newline if result.endswith(newline) else newline * 2
        result += newline.join(f"[{host}]{newline}file_ids_off=yes{newline}" for host in missing)
    return result


def main():
    path = (Path.home() / "Library/Preferences/nsmb.conf").resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    original = path.read_bytes() if path.exists() else b""
    updated = configure(original.decode("utf-8", "surrogateescape")).encode("utf-8", "surrogateescape")
    if updated == original:
        print("iMac SMB file IDs are already configured.")
        return
    with TemporaryDirectory(dir=path.parent) as temporary:
        pending = Path(temporary) / path.name
        pending.write_bytes(updated)
        pending.chmod(path.stat().st_mode & 0o777 if path.exists() else 0o600)
        pending.replace(path)
    print("Configured iMac SMB file IDs. Existing shares stay mounted until you reconnect.")


if __name__ == "__main__":
    main()
