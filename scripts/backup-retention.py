#!/usr/bin/env python3
"""Preview scheduled backup directories eligible for future retention cleanup.

Deletion is disabled pending a fix for concurrent directory replacement.
"""
import argparse
import datetime as dt
import hashlib
from pathlib import Path
import re
import stat

NAME = re.compile(r'^backup-(\d{8}-\d{6})(?:-\d+)?$')
REQUIRED = {'data.tar', 'manifest.txt', 'woowtechbot.env', 'SHA256SUMS'}


def verified(item):
    try:
        lines = (item / 'SHA256SUMS').read_text('ascii').splitlines()
        expected = {}
        for line in lines:
            match = re.fullmatch(r'([0-9a-f]{64})  (data\.tar|manifest\.txt|woowtechbot\.env)', line)
            if not match or match.group(2) in expected:
                return False
            expected[match.group(2)] = match.group(1)
        if set(expected) != REQUIRED - {'SHA256SUMS'}:
            return False
        for name, digest in expected.items():
            h = hashlib.sha256()
            with (item / name).open('rb') as f:
                for block in iter(lambda: f.read(1024 * 1024), b''):
                    h.update(block)
            if h.hexdigest() != digest:
                return False
        return True
    except (OSError, UnicodeError):
        return False


def eligible(root, keep=7, min_days=7, now=None):
    if root.is_symlink() or not root.is_dir():
        raise ValueError('scheduled backup root is missing or a symlink')
    if root.name != 'scheduled':
        raise ValueError('retention only operates in the scheduled directory')
    if keep < 7 or min_days < 7:
        raise ValueError('at least 7 backups and 7 days are required')
    now = now or dt.datetime.now(dt.timezone.utc)
    entries = []
    for item in root.iterdir():
        match = NAME.fullmatch(item.name)
        if not match or item.is_symlink() or not item.is_dir():
            continue
        try:
            created = dt.datetime.strptime(match.group(1), '%Y%m%d-%H%M%S').replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
        if created > now:
            continue
        children = list(item.iterdir())
        if {p.name for p in children} != REQUIRED:
            continue
        if any(p.is_symlink() or not stat.S_ISREG(p.lstat().st_mode) for p in children):
            continue
        if not verified(item):
            continue
        entries.append((created, item.name, item))
    entries.sort(reverse=True)
    cutoff = now - dt.timedelta(days=min_days)
    return [item for created, _, item in entries[keep:] if created < cutoff]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--apply', action='store_true', help='disabled until concurrent replacement is handled safely')
    args = parser.parse_args()
    if args.apply:
        parser.error('automatic deletion is disabled until concurrent directory replacement is handled safely; preview is still available')
    root = args.root
    for item in eligible(root):
        print('would remove ' + item.name, flush=True)


if __name__ == '__main__':
    main()
