#!/usr/bin/env python3
"""Replay pre-fail-closed PR19 main solely on an internally-created fixture.

The vulnerable script is loaded from local Git history into memory, never written
as a runnable old production command. Its rmtree is guarded to this fixture.
Exit 1 deliberately reproduces the old bug; it does not test the new candidate.
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile
import types

HERE = pathlib.Path(__file__).resolve().parent
repo = HERE.parent
source = subprocess.check_output(['git', 'show', '28b0e20:scripts/backup-retention.py'], cwd=repo, text=True)
old = types.ModuleType('old_retention')
exec(compile(source, '<historical PR19 retention>', 'exec'), old.__dict__)
with tempfile.TemporaryDirectory(dir=HERE / 'fixtures') as tmp:
    root = pathlib.Path(tmp) / 'scheduled'; root.mkdir()
    chosen = root / 'backup-20200101-000000'; original = root / 'original-moved'
    chosen.mkdir(); (chosen / 'verified').write_text('original')
    def eligible_then_replace(_):
        chosen.rename(original); chosen.mkdir()
        (chosen / 'replacement').write_text('must survive')
        return [chosen]
    real_rmtree = shutil.rmtree
    def fixture_rmtree(path):
        if pathlib.Path(path) != chosen or chosen.is_symlink() or chosen.parent.resolve() != root:
            raise RuntimeError('outside synthetic fixture')
        real_rmtree(path)
    old.eligible = eligible_then_replace
    old.shutil = types.SimpleNamespace(rmtree=fixture_rmtree)
    sys.argv = ['backup-retention.py', str(root), '--apply']
    old.main()
    print(f'replacement_deleted={not chosen.exists()} original_preserved={original.exists()}')
    if not chosen.exists() and original.exists(): raise SystemExit(1)
