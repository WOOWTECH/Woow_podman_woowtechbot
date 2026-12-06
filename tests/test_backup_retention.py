#!/usr/bin/env python3
"""Retention must preserve manual, recent, corrupt and unsafe backups."""
import hashlib
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
import subprocess
import sys

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'backup-retention.py'
spec = importlib.util.spec_from_file_location('backup_retention', SCRIPT)
retention = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retention)


class Retention(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'scheduled'
        self.root.mkdir()
        self.now = datetime(2026, 11, 30, tzinfo=timezone.utc)

    def tearDown(self):
        self.tmp.cleanup()

    def backup(self, days):
        name = 'backup-' + (self.now - timedelta(days=days)).strftime('%Y%m%d-%H%M%S')
        path = self.root / name
        path.mkdir()
        lines = []
        for file in ('data.tar', 'manifest.txt', 'woowtechbot.env'):
            data = (file + name).encode()
            (path / file).write_bytes(data)
            lines.append(f'{hashlib.sha256(data).hexdigest()}  {file}\n')
        (path / 'SHA256SUMS').write_text(''.join(lines))
        return path

    def test_preserves_seven_and_everything_recent(self):
        for day in range(12):
            self.backup(day)
        selected = retention.eligible(self.root, now=self.now)
        self.assertEqual({p.name for p in selected}, {
            'backup-' + (self.now - timedelta(days=i)).strftime('%Y%m%d-%H%M%S') for i in range(8, 12)
        })

    def test_corrupt_incomplete_symlinks_and_foreign_files_never_selected(self):
        for day in range(7):
            self.backup(day)
        corrupt = self.backup(20)
        (corrupt / 'data.tar').write_text('corrupt')
        extra = self.backup(21)
        (extra / 'unexpected').touch()
        symlink = self.root / 'backup-20200101-000000'
        symlink.symlink_to(corrupt, target_is_directory=True)
        self.assertEqual(retention.eligible(self.root, now=self.now), [])

    def test_rejects_general_root_and_unsafe_policy(self):
        with self.assertRaises(ValueError):
            retention.eligible(self.root.parent, now=self.now)
        with self.assertRaises(ValueError):
            retention.eligible(self.root, keep=1, now=self.now)
        with self.assertRaises(ValueError):
            retention.eligible(self.root, min_days=1, now=self.now)

    def test_apply_is_blocked_and_preserves_all_backups(self):
        real_now = datetime.now(timezone.utc)
        self.now = real_now
        survivors = [self.backup(day) for day in range(7)]
        old = self.backup(20)
        damaged = self.backup(21)
        (damaged / 'manifest.txt').write_text('damaged')
        manual = self.root.parent / 'backup-20200101-000000'
        manual.mkdir()
        result = subprocess.run([sys.executable, str(SCRIPT), str(self.root), '--apply'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('automatic deletion is disabled', result.stderr)
        self.assertTrue(old.exists())
        self.assertTrue(damaged.exists())
        self.assertTrue(manual.exists())
        self.assertTrue(all(p.exists() for p in survivors))


if __name__ == '__main__':
    unittest.main()
