#!/usr/bin/env python3
"""Render a USB trial entry while preserving the original fallback menu."""
import argparse
from pathlib import Path
import re


def configuration(original, root_partuuid):
    if not re.fullmatch(r'[0-9a-f]{8}-02', root_partuuid):
        raise ValueError('Invalid USB root partition identity')
    anchor = "set root='(hd0,msdos1)'"
    if original.count(anchor) != 1 or 'usb-trial' in original or 'set default="0"' not in original:
        raise ValueError('Unexpected or already modified original GRUB configuration')
    # The minimal installed GRUB lacks test/load_env/save_env modules.
    # Linux disarms this default before health checks; no GRUB writes required.
    result = original.replace('set default="0"', 'set default="usb-trial"')
    return result + f'''
menuentry "ImmortalWrt USB trial (SSD rollback)" --id usb-trial {{
    linux /boot/usb-trial/vmlinuz root=PARTUUID={root_partuuid} rootwait=60 panic=30 setup_usb_trial=1 console=tty0 console=ttyS0,115200n8 noinitrd
}}
'''


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('original', type=Path)
    p.add_argument('root_partuuid')
    p.add_argument('output', type=Path)
    a = p.parse_args()
    a.output.write_text(configuration(a.original.read_text(), a.root_partuuid))
