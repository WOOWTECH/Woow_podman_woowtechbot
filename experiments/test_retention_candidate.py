#!/usr/bin/env python3
import datetime as dt
import hashlib
import multiprocessing as mp
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest

import retention_candidate as candidate

HERE = Path(__file__).resolve().parent
NOW = dt.datetime(2026, 12, 6, tzinfo=dt.timezone.utc)

def make_backup(root, day):
    name = 'backup-' + (NOW - dt.timedelta(days=day)).strftime('%Y%m%d-%H%M%S')
    p = root / name; p.mkdir()
    lines = []
    for n in ('data.tar', 'manifest.txt', 'woowtechbot.env'):
        data = (n + name).encode(); (p / n).write_bytes(data)
        lines.append(f'{hashlib.sha256(data).hexdigest()}  {n}\n')
    (p / 'SHA256SUMS').write_text(''.join(lines))
    return p

def worker(root, name, mode, conn):
    def hook(stage):
        if stage == mode:
            conn.send(stage)
            conn.recv()
    try:
        candidate.delete_fixture(Path(root), name, now=NOW, hook=hook)
        conn.send('ok')
    except Exception as error:
        conn.send(type(error).__name__ + ': ' + str(error))
    finally: conn.close()

class RetentionCandidate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=HERE / 'fixtures')
        self.parent = Path(self.tmp.name)
        (self.parent / '.fixture-only').write_text('synthetic only\n')
        self.root = self.parent / 'scheduled'; self.root.mkdir()
        self.recent = [make_backup(self.root, i) for i in range(7)]
        self.old = make_backup(self.root, 20)
    def tearDown(self): self.tmp.cleanup()
    def delete(self, hook=lambda _:None): candidate.delete_fixture(self.root, self.old.name, now=NOW, hook=hook)
    def q(self): return self.root / '.retention-quarantine'

    def test_clean_success_only_old(self):
        self.delete()
        self.assertFalse(self.old.exists()); self.assertEqual(list(self.q().iterdir()), [])
        self.assertTrue(all(p.is_dir() for p in self.recent))

    def test_same_name_replaced_after_validation(self):
        original = self.root / 'original-moved'
        def hook(stage):
            if stage == 'verified':
                self.old.rename(original); self.old.mkdir(); (self.old / 'replacement').write_text('keep')
        with self.assertRaises((candidate.Unsafe, OSError)): self.delete(hook)
        self.assertEqual((self.old / 'replacement').read_text(), 'keep')
        self.assertTrue((original / 'data.tar').exists())
        self.assertTrue(any(self.q().glob('*.json')))

    def test_symlink_and_hardlink_inputs_not_deleted(self):
        external = self.parent / 'external'; external.write_text('keep')
        (self.old / 'data.tar').unlink(); (self.old / 'data.tar').symlink_to(external)
        with self.assertRaises((candidate.Unsafe, OSError)): self.delete()
        self.assertEqual(external.read_text(), 'keep')
        (self.old / 'data.tar').unlink(); os.link(external, self.old / 'data.tar')
        with self.assertRaises((candidate.Unsafe, OSError)): self.delete()
        self.assertEqual(external.read_text(), 'keep')

    def test_file_replaced_after_validation_detected(self):
        def hook(stage):
            if stage == 'quarantined':
                d = next(self.q().glob('*.dir'))
                (d / 'data.tar').rename(d / 'original')
                (d / 'data.tar').write_text('replacement')
        with self.assertRaises((candidate.Unsafe, OSError)): self.delete(hook)
        d = next(self.q().glob('*.dir'))
        self.assertEqual((d / 'data.tar').read_text(), 'replacement')
        self.assertTrue((d / 'original').exists())

    def test_quarantine_replacement_after_move_never_deleted(self):
        def hook(stage):
            if stage == 'moved':
                d = next(self.q().glob('*.dir')); d.rename(self.root / 'held-original')
                d.mkdir(); (d / 'replacement').write_text('keep')
        with self.assertRaises((candidate.Unsafe, OSError)): self.delete(hook)
        self.assertEqual((next(self.q().glob('*.dir')) / 'replacement').read_text(), 'keep')
        self.assertTrue((self.root / 'held-original' / 'data.tar').exists())

    def test_kill_at_transaction_boundaries_requires_review(self):
        for stage in ('prepared', 'moved', 'quarantined', 'deleting', 'unlinked:SHA256SUMS', 'unlinked:data.tar', 'unlinked:manifest.txt', 'unlinked:woowtechbot.env', 'removed'):
            with self.subTest(stage=stage):
                # Separate synthetic root per kill; never retry the interrupted operation.
                with tempfile.TemporaryDirectory(dir=HERE / 'fixtures') as t:
                    parent=Path(t); (parent/'.fixture-only').write_text('synthetic only\n')
                    root=parent/'scheduled'; root.mkdir()
                    recent=[make_backup(root,i) for i in range(7)]; old=make_backup(root,20)
                    a,b=mp.Pipe(); p=mp.Process(target=worker,args=(str(root),old.name,stage,b)); p.start(); b.close()
                    self.assertTrue(a.poll(10), stage); self.assertEqual(a.recv(),stage)
                    os.kill(p.pid,signal.SIGKILL); p.join(10); self.assertEqual(p.exitcode,-signal.SIGKILL)
                    self.assertTrue(all(x.exists() for x in recent))
                    self.assertTrue(list((root/'.retention-quarantine').glob('*.json')))
                    with self.assertRaisesRegex(candidate.Unsafe,'pending transaction'):
                        candidate.delete_fixture(root,old.name,now=NOW)
                    if stage == 'prepared': self.assertTrue((old/'data.tar').exists())
                    if stage in ('moved','quarantined','deleting'):
                        self.assertTrue((next((root/'.retention-quarantine').glob('*.dir'))/'data.tar').exists())
                    if stage == 'unlinked:SHA256SUMS':
                        d=next((root/'.retention-quarantine').glob('*.dir'))
                        self.assertFalse((d/'SHA256SUMS').exists()); self.assertTrue((d/'data.tar').exists())
                    if stage == 'removed': self.assertFalse(list((root/'.retention-quarantine').glob('*.dir')))
                    a.close()

    def test_cooperative_lock_serializes_workers(self):
        a,b=mp.Pipe(); p=mp.Process(target=worker,args=(str(self.root),self.old.name,'verified',b)); p.start(); b.close()
        self.assertTrue(a.poll(10)); self.assertEqual(a.recv(),'verified')
        c,d=mp.Pipe(); p2=mp.Process(target=worker,args=(str(self.root),self.old.name,'never',d)); p2.start(); d.close()
        self.assertFalse(c.poll(.5), 'second worker passed the lock prematurely')
        a.send('continue'); self.assertTrue(a.poll(10)); self.assertEqual(a.recv(),'ok')
        self.assertTrue(c.poll(10)); self.assertTrue(c.recv().startswith('Unsafe: not eligible'))
        p.join(10); p2.join(10); self.assertEqual(p.exitcode,0); self.assertEqual(p2.exitcode,0)
        a.close(); c.close()

    def test_refuses_non_fixture_and_production_apply_still_blocked(self):
        with self.assertRaises(candidate.Unsafe): candidate.delete_fixture(Path('/tmp/scheduled'),self.old.name,now=NOW)
        script=HERE.parent/'scripts'/'backup-retention.py'
        result=subprocess.run([sys.executable,str(script),str(self.root),'--apply'],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0); self.assertIn('automatic deletion is disabled',result.stderr)
        self.assertTrue(self.old.exists())

    def test_replacement_during_selection_is_detected_with_pinned_inode(self):
        import shutil
        def hook(stage):
            if stage=='opened':
                self.old.rename(self.root/'original-moved')
                shutil.copytree(self.root/'original-moved',self.old)
        with self.assertRaisesRegex(candidate.Unsafe,'target replaced'):
            self.delete(hook)
        self.assertTrue((self.old/'data.tar').exists())
        self.assertTrue((self.root/'original-moved'/'data.tar').exists())

    def test_noreplace_preserves_both_directory_entries(self):
        source=self.parent/'source'; target=self.parent/'target'
        source.mkdir(); target.mkdir()
        fd=os.open(self.parent,os.O_RDONLY | os.O_DIRECTORY)
        try:
            with self.assertRaises(FileExistsError): candidate.rename_noreplace(fd,'source',fd,'target')
        finally: os.close(fd)
        self.assertTrue(source.exists()); self.assertTrue(target.exists())

    def test_valid_hardlinked_file_fails_snapshot(self):
        f=self.old/'data.tar'; shared=self.parent/'shared'; os.link(f,shared)
        with self.assertRaisesRegex(candidate.Unsafe,'hard-linked'): self.delete()
        self.assertEqual(shared.read_bytes(),f.read_bytes())

    def test_quarantine_symlink_refused(self):
        outside=self.parent/'outside'; outside.mkdir(); (outside/'protected').write_text('keep')
        (self.root/'.retention-quarantine').symlink_to(outside,target_is_directory=True)
        with self.assertRaises(OSError): self.delete()
        self.assertEqual((outside/'protected').read_text(),'keep')
        self.assertTrue(self.old.exists())

    def test_real_other_process_swaps_selected_directory(self):
        a,b=mp.Pipe(); p=mp.Process(target=worker,args=(str(self.root),self.old.name,'verified',b)); p.start(); b.close()
        self.assertTrue(a.poll(10)); self.assertEqual(a.recv(),'verified')
        original=self.root/'kept-original'; self.old.rename(original)
        self.old.mkdir(); (self.old/'replacement').write_text('keep')
        a.send('continue'); self.assertTrue(a.poll(10)); self.assertTrue(a.recv().startswith('Unsafe:'))
        p.join(10); self.assertEqual((self.old/'replacement').read_text(),'keep')
        self.assertTrue((original/'data.tar').exists()); a.close()

    def test_symlink_swapped_in_after_verification(self):
        outside=self.parent/'outside'; outside.mkdir(); (outside/'protected').write_text('keep')
        def hook(stage):
            if stage=='verified':
                self.old.rename(self.root/'original-moved')
                self.old.symlink_to(outside, target_is_directory=True)
        with self.assertRaises((candidate.Unsafe, OSError)): self.delete(hook)
        self.assertEqual((outside/'protected').read_text(),'keep')
        self.assertTrue((self.root/'original-moved'/'data.tar').exists())

    def test_audit_reports_partial_deletion_and_refuses_replay(self):
        def hook(stage):
            if stage=='unlinked:SHA256SUMS': raise OSError('injected I/O failure')
        with self.assertRaisesRegex(OSError,'injected'): self.delete(hook)
        report=candidate.audit_fixture(self.root)
        self.assertEqual(len(report),1)
        self.assertEqual(report[0]['state'],'deleting')
        self.assertTrue(report[0]['identity_matches_record'])
        self.assertFalse(report[0]['complete_verified'])
        self.assertEqual(report[0]['action'],'manual review')
        with self.assertRaisesRegex(candidate.Unsafe,'pending transaction'): self.delete()

    def test_audit_does_not_trust_truncated_journal(self):
        def hook(stage):
            if stage=='quarantined': raise RuntimeError('interrupted')
        with self.assertRaises(RuntimeError): self.delete(hook)
        j=next(self.q().glob('*.json')); j.write_text('{')
        self.assertEqual(candidate.audit_fixture(self.root)[0]['status'],'invalid journal')
        self.assertTrue(next(self.q().glob('*.dir')).exists())

    def test_explicit_recovery_of_complete_quarantined_copy(self):
        def hook(stage):
            if stage=='quarantined': raise RuntimeError('simulated crash')
        with self.assertRaises(RuntimeError): self.delete(hook)
        txn=next(self.q().glob('*.json')).stem
        self.assertTrue(candidate.audit_fixture(self.root)[0]['complete_verified'])
        self.assertEqual(candidate.recover_fixture(self.root,txn),self.old.name)
        self.assertTrue((self.old/'data.tar').exists()); self.assertEqual(list(self.q().iterdir()),[])
        self.assertTrue(all(p.exists() for p in self.recent))

    def test_recovery_of_prepared_before_rename(self):
        def hook(stage):
            if stage=='prepared': raise RuntimeError('simulated crash')
        with self.assertRaises(RuntimeError): self.delete(hook)
        txn=next(self.q().glob('*.json')).stem
        self.assertEqual(candidate.recover_fixture(self.root,txn),self.old.name)
        self.assertTrue((self.old/'data.tar').exists()); self.assertEqual(list(self.q().iterdir()),[])

    def test_recovery_refuses_partial_or_occupied_destination(self):
        def hook(stage):
            if stage=='unlinked:SHA256SUMS': raise RuntimeError('partial')
        with self.assertRaises(RuntimeError): self.delete(hook)
        txn=next(self.q().glob('*.json')).stem
        with self.assertRaises((candidate.Unsafe,OSError)): candidate.recover_fixture(self.root,txn)
        self.assertFalse(self.old.exists()); self.assertTrue(next(self.q().glob('*.dir')).exists())
        self.assertTrue((self.q()/(txn+'.json')).exists())

    def test_recovery_never_overwrites_new_same_name(self):
        def hook(stage):
            if stage=='quarantined': raise RuntimeError('interrupted')
        with self.assertRaises(RuntimeError): self.delete(hook)
        txn=next(self.q().glob('*.json')).stem
        self.old.mkdir(); (self.old/'replacement').write_text('keep')
        with self.assertRaises(FileExistsError): candidate.recover_fixture(self.root,txn)
        self.assertEqual((self.old/'replacement').read_text(),'keep')
        self.assertTrue((next(self.q().glob('*.dir'))/'data.tar').exists())

    def test_crash_after_recovery_move_leaves_manual_review(self):
        def hook(stage):
            if stage=='quarantined': raise RuntimeError('interrupted')
        with self.assertRaises(RuntimeError): self.delete(hook)
        txn=next(self.q().glob('*.json')).stem
        def crash(stage):
            if stage=='recovery_moved': raise RuntimeError('interrupted recovery')
        with self.assertRaises(RuntimeError): candidate.recover_fixture(self.root,txn,hook=crash)
        self.assertTrue((self.old/'data.tar').exists())
        self.assertEqual(candidate.audit_fixture(self.root)[0]['quarantine'],'missing')
        with self.assertRaisesRegex(candidate.Unsafe,'manual review'): candidate.recover_fixture(self.root,txn)

    def test_real_process_can_swap_file_after_final_inode_check(self):
        a,b=mp.Pipe(); p=mp.Process(target=worker,args=(str(self.root),self.old.name,'before_unlink:SHA256SUMS',b)); p.start(); b.close()
        self.assertTrue(a.poll(10)); self.assertEqual(a.recv(),'before_unlink:SHA256SUMS')
        d=next(self.q().glob('*.dir'))
        (d/'SHA256SUMS').rename(d/'original-sums')
        (d/'SHA256SUMS').write_text('unverified replacement')
        a.send('continue'); self.assertTrue(a.poll(10)); self.assertTrue(a.recv().startswith('Unsafe:'))
        p.join(10)
        self.assertFalse((d/'SHA256SUMS').exists())
        self.assertTrue((d/'original-sums').exists())
        a.close()

    def test_documented_uncooperative_last_moment_swap_is_not_prevented(self):
        # This asserts the known limitation: inode checks + advisory locks cannot
        # make unlink conditional on identity against a non-cooperating same UID.
        def hook(stage):
            if stage == 'before_unlink:SHA256SUMS':
                d=next(self.q().glob('*.dir'))
                (d/'SHA256SUMS').rename(d/'original-sums')
                (d/'SHA256SUMS').write_text('unverified replacement')
        with self.assertRaises(candidate.Unsafe): self.delete(hook)
        d=next(self.q().glob('*.dir'))
        self.assertFalse((d/'SHA256SUMS').exists())
        self.assertTrue((d/'original-sums').exists())

if __name__ == '__main__': unittest.main(verbosity=2)
