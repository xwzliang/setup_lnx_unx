#!/usr/bin/env python3
"""Add a third extroot partition to a BIOS image, sized to one explicit USB."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess


def add_extroot(mbr, image_bytes, disk_bytes):
    if len(mbr) != 512 or mbr[510:] != b'\x55\xaa':
        raise ValueError('Expected a BIOS MBR image')
    if disk_bytes % 512 or image_bytes % 512:
        raise ValueError('Unaligned image/disk size')
    parts = [struct.unpack_from('<B3sB3sII', mbr, 446 + i*16) for i in range(4)]
    if any(p[2] != 0x83 for p in parts[:2]) or any(p[2] or p[5] for p in parts[2:]):
        raise ValueError('Expected exactly two Linux partitions')
    if any((p[4] + p[5])*512 > image_bytes for p in parts[:2]):
        raise ValueError('Image does not contain its complete partitions')
    start = ((image_bytes // 512 + 2047) // 2048) * 2048
    count = (disk_bytes // 512 - start - 2048) // 8 * 8
    if count < 2 * 1024**3 // 512 or disk_bytes // 512 >= 2**32:
        raise ValueError('Need >=2 GiB for extroot and a disk smaller than 2 TiB')
    result = bytearray(mbr)
    struct.pack_into('<B3sB3sII', result, 478, 0, b'\xfe\xff\xff', 0x83,
                     b'\xfe\xff\xff', start, count)
    return bytes(result), start, count


def compose(base, disk_bytes, plan_path, output):
    os.umask(0o077)
    plan = json.loads(plan_path.read_text())
    with gzip.open(base, 'rb') as source, output.open('wb') as dest:
        while chunk := source.read(1024**2):
            if chunk == bytes(len(chunk)):
                dest.seek(len(chunk), 1)
            else:
                dest.write(chunk)
        image_bytes = dest.tell()
        dest.truncate(disk_bytes)
    output.chmod(0o600)
    with output.open('r+b') as disk:
        mbr, start, count = add_extroot(disk.read(512), image_bytes, disk_bytes)
        disk.seek(0)
        disk.write(mbr)
    # Prefix is the exact payload written to the real USB. The remainder will be
    # formatted directly there, avoiding a 30-GB zero-filled network transfer.
    digest = hashlib.sha256()
    with output.open('rb') as src, gzip.open(output.with_suffix('.prefix.gz'), 'wb', compresslevel=1) as dst:
        remaining = image_bytes
        while remaining:
            chunk = src.read(min(1024**2, remaining))
            digest.update(chunk)
            dst.write(chunk)
            remaining -= len(chunk)
    output.with_suffix('.prefix.gz').chmod(0o600)
    subprocess.run(['mkfs.ext4', '-F', '-q', '-b', '4096', '-U', plan['extroot_uuid'],
                    '-L', 'usb_extroot', '-E', f'offset={start*512},lazy_itable_init=0,lazy_journal_init=0',
                    str(output), str(count//8)], check=True)
    plan.update({'disk_bytes': disk_bytes, 'prefix_bytes': image_bytes,
                 'prefix_sha256': digest.hexdigest(), 'extroot_start': start,
                 'extroot_sectors': count,
                 'root_partuuid': '%08x-02' % struct.unpack_from('<I', mbr, 440)[0]})
    plan_path.write_text(json.dumps(plan, indent=2) + '\n')
    print(f'Prepared sparse VM disk; extroot {count*512/1024**3:.2f} GiB')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('base', type=Path)
    p.add_argument('disk_bytes', type=int)
    p.add_argument('plan', type=Path)
    p.add_argument('output', type=Path)
    a = p.parse_args()
    compose(a.base, a.disk_bytes, a.plan, a.output)
