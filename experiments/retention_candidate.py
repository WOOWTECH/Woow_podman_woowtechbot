"""Fixture-only retention experiment. NOT connected to PR19 or a production CLI.

Safety contract: every writer/renamer/deleter of the root, quarantine and lock
must hold the same flock for the entire operation. Same-uid hostile writers can
bypass it; inode checks reduce accidents, they do not make unlink conditional.
Interrupted transactions are retained for manual inspection, never replayed.
"""
import ctypes
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import uuid

FIXTURES = (Path(__file__).resolve().parent / 'fixtures').resolve()
REQUIRED = {'data.tar', 'manifest.txt', 'woowtechbot.env', 'SHA256SUMS'}
NAME = re.compile(r'backup-(\d{8}-\d{6})(?:-\d+)?\Z')
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
FILE = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
libc = ctypes.CDLL(None, use_errno=True)
libc.renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
libc.renameat2.restype = ctypes.c_int

class Unsafe(RuntimeError):
    pass

def rename_noreplace(srcfd, src, dstfd, dst):
    if libc.renameat2(srcfd, os.fsencode(src), dstfd, os.fsencode(dst), 1):
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))

def identity(st):
    return (st.st_dev, st.st_ino)

def fingerprint(st):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

def entry_is(fd, name, opened):
    st = os.stat(name, dir_fd=fd, follow_symlinks=False)
    return stat.S_ISDIR(st.st_mode) and identity(st) == identity(os.fstat(opened))

def ensure_fixture(root):
    root = Path(root)
    if not root.is_absolute() or root.name != 'scheduled' or root.is_symlink():
        raise Unsafe('fixture root must be an absolute scheduled directory')
    if root.resolve() != root or root.parent.parent != FIXTURES:
        raise Unsafe('only direct synthetic fixture roots are allowed')
    marker = root.parent / '.fixture-only'
    if marker.is_symlink() or not marker.is_file() or marker.read_text() != 'synthetic only\n':
        raise Unsafe('missing synthetic fixture marker')
    return root

def snapshot(directory):
    """Open every regular file without following links, validate hash and identity.

    FDs stay open until the operation finishes, preventing inode recycling. Caller
    closes them. Hash validation alone cannot defeat in-place hostile mutation.
    """
    if set(os.listdir(directory)) != REQUIRED:
        raise Unsafe('unexpected or missing files')
    handles = {}
    try:
        for name in sorted(REQUIRED):
            fd = os.open(name, FILE, dir_fd=directory)
            handles[name] = fd
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_dev != os.fstat(directory).st_dev:
                raise Unsafe('non-regular, hard-linked or cross-device entry')
        with os.fdopen(os.dup(handles['SHA256SUMS']), 'rb') as stream:
            lines = stream.read(4097)
        if len(lines) > 4096:
            raise Unsafe('oversized checksum file')
        expected = {}
        for line in lines.decode('ascii').splitlines():
            m = re.fullmatch(r'([0-9a-f]{64})  (data\.tar|manifest\.txt|woowtechbot\.env)', line)
            if not m or m[2] in expected:
                raise Unsafe('invalid checksum list')
            expected[m[2]] = m[1]
        if set(expected) != REQUIRED - {'SHA256SUMS'}:
            raise Unsafe('missing checksum')
        versions = {name: fingerprint(os.fstat(fd)) for name, fd in handles.items()}
        for name, digest in expected.items():
            h = hashlib.sha256()
            with os.fdopen(os.dup(handles[name]), 'rb') as f:
                for block in iter(lambda: f.read(1024 * 1024), b''):
                    h.update(block)
            if h.hexdigest() != digest:
                raise Unsafe('checksum mismatch')
        check_snapshot(directory, handles, versions)
        return handles, versions
    except BaseException:
        for fd in handles.values(): os.close(fd)
        raise

def check_snapshot(directory, handles, versions):
    if set(os.listdir(directory)) != REQUIRED:
        raise Unsafe('directory changed')
    for name, fd in handles.items():
        if fingerprint(os.fstat(fd)) != versions[name] or fingerprint(os.stat(name, dir_fd=directory, follow_symlinks=False)) != versions[name]:
            raise Unsafe('file identity or metadata changed')

def journal(qfd, txn, record, initial=False):
    data = (json.dumps(record, sort_keys=True) + '\n').encode()
    # Unique journal file and durable rewrites. An incomplete JSON is still a
    # blocking leftover; recovery never trusts it as authority to delete.
    flags = os.O_WRONLY | os.O_CLOEXEC | os.O_NOFOLLOW | (os.O_CREAT | os.O_EXCL if initial else os.O_TRUNC)
    fd = os.open(txn + '.json', flags, 0o600, dir_fd=qfd)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
    finally:
        pass
    os.fsync(qfd)

def delete_fixture(root, name, *, hook=lambda stage: None, now=None):
    """Delete one selected fixture only. A leftover journal/quarantine blocks retry."""
    root = ensure_fixture(root)
    if not NAME.fullmatch(name): raise Unsafe('invalid backup name')
    # Imports the unchanged PR19 selector; only cooperative, stable roots qualify.
    import importlib.util
    spec = importlib.util.spec_from_file_location('pr19_retention', Path(__file__).resolve().parent.parent / 'scripts/backup-retention.py')
    original = importlib.util.module_from_spec(spec); spec.loader.exec_module(original)
    parent = os.open(root.parent, DIR)
    lockfd = os.open('.retention-fixture.lock', os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    rootfd = qfd = targetfd = None
    handles = {}
    try:
        fcntl.flock(lockfd, fcntl.LOCK_EX)
        rootfd = os.open('scheduled', DIR, dir_fd=parent)
        if not entry_is(parent, 'scheduled', rootfd): raise Unsafe('root replaced')
        try: os.mkdir('.retention-quarantine', 0o700, dir_fd=rootfd); os.fsync(rootfd)
        except FileExistsError: pass
        qfd = os.open('.retention-quarantine', DIR, dir_fd=rootfd)
        if os.fstat(qfd).st_dev != os.fstat(rootfd).st_dev: raise Unsafe('cross-device quarantine')
        if os.listdir(qfd): raise Unsafe('pending transaction requires manual review')
        try:
            targetfd = os.open(name, DIR, dir_fd=rootfd)
        except (FileNotFoundError, NotADirectoryError):
            raise Unsafe('not eligible') from None
        hook('opened')
        if name not in {p.name for p in original.eligible(root, now=now)}: raise Unsafe('not eligible')
        if not entry_is(rootfd, name, targetfd): raise Unsafe('target replaced during selection')
        if os.fstat(targetfd).st_dev != os.fstat(rootfd).st_dev: raise Unsafe('cross-device target')
        handles, versions = snapshot(targetfd)
        hook('verified')
        txn = uuid.uuid4().hex
        record = {'source': name, 'target_inode': list(identity(os.fstat(targetfd))), 'state': 'prepared', 'transaction': txn}
        journal(qfd, txn, record, True)
        hook('prepared')
        if not entry_is(parent, 'scheduled', rootfd) or not entry_is(rootfd, '.retention-quarantine', qfd) or not entry_is(rootfd, name, targetfd):
            raise Unsafe('directory replaced before move')
        rename_noreplace(rootfd, name, qfd, txn + '.dir')
        os.fsync(rootfd); os.fsync(qfd)
        hook('moved')
        if not entry_is(qfd, txn + '.dir', targetfd): raise Unsafe('wrong directory moved; retain for review')
        check_snapshot(targetfd, handles, versions)
        record['state'] = 'quarantined'; journal(qfd, txn, record)
        hook('quarantined')
        record['state'] = 'deleting'; journal(qfd, txn, record)
        hook('deleting')
        remaining = set(REQUIRED)
        for filename in sorted(REQUIRED):
            if not entry_is(qfd, txn + '.dir', targetfd): raise Unsafe('quarantine target replaced')
            if set(os.listdir(targetfd)) != remaining: raise Unsafe('directory changed during deletion')
            for entry in remaining:
                if fingerprint(os.fstat(handles[entry])) != versions[entry] or fingerprint(os.stat(entry, dir_fd=targetfd, follow_symlinks=False)) != versions[entry]:
                    raise Unsafe('file replaced during deletion')
            hook('before_unlink:' + filename)
            os.unlink(filename, dir_fd=targetfd)
            os.fsync(targetfd)
            remaining.remove(filename)
            hook('unlinked:' + filename)
        if not entry_is(qfd, txn + '.dir', targetfd): raise Unsafe('target replaced before rmdir')
        os.rmdir(txn + '.dir', dir_fd=qfd); os.fsync(qfd)
        hook('removed')
        os.unlink(txn + '.json', dir_fd=qfd); os.fsync(qfd)
    finally:
        for fd in handles.values(): os.close(fd)
        for fd in (targetfd, qfd, rootfd, lockfd, parent):
            if fd is not None: os.close(fd)

def audit_fixture(root):
    """Read interrupted fixture transactions under the cooperative lock; never repair.

    A matching dev/inode after a crash is only evidence, not proof of continuity:
    the old open descriptors died with the process and inode numbers can be reused.
    """
    root = ensure_fixture(root)
    parent = os.open(root.parent, DIR)
    lock = rootfd = qfd = None
    try:
        lock = os.open('.retention-fixture.lock', os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)
        fcntl.flock(lock, fcntl.LOCK_EX)
        rootfd = os.open('scheduled', DIR, dir_fd=parent)
        qfd = os.open('.retention-quarantine', DIR, dir_fd=rootfd)
        result = []
        for filename in sorted(os.listdir(qfd)):
            if not re.fullmatch(r'[0-9a-f]{32}\.json', filename):
                if not re.fullmatch(r'[0-9a-f]{32}\.dir', filename):
                    result.append({'entry': filename, 'status': 'unexpected', 'action': 'manual review'})
                continue
            entry = {'entry': filename, 'status': 'invalid journal', 'action': 'manual review'}
            result.append(entry)
            try:
                fd = os.open(filename, FILE, dir_fd=qfd)
                with os.fdopen(fd, 'rb') as f:
                    data = f.read(4097)
                record = json.loads(data)
                txn = filename[:-5]
                if (len(data) > 4096 or record.get('transaction') != txn or
                    not NAME.fullmatch(record.get('source', '')) or
                    record.get('state') not in ('prepared', 'quarantined', 'deleting') or
                    not isinstance(record.get('target_inode'), list) or len(record['target_inode']) != 2):
                    continue
                entry.update({'status': 'pending', 'state': record['state'], 'source': record['source']})
                try:
                    dfd = os.open(txn + '.dir', DIR, dir_fd=qfd)
                except FileNotFoundError:
                    entry['quarantine'] = 'missing'
                    continue
                try:
                    entry['quarantine'] = 'present'
                    entry['identity_matches_record'] = list(identity(os.fstat(dfd))) == record['target_inode']
                    try:
                        handles, _ = snapshot(dfd)
                    except (OSError, UnicodeError, Unsafe):
                        entry['complete_verified'] = False
                    else:
                        for h in handles.values(): os.close(h)
                        entry['complete_verified'] = True
                finally: os.close(dfd)
            except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
                continue
        # Orphaned directories are intentionally visible even without a valid journal.
        known = {x['entry'][:-5] for x in result if x['entry'].endswith('.json')}
        for name in sorted(os.listdir(qfd)):
            if re.fullmatch(r'[0-9a-f]{32}\.dir', name) and name[:-4] not in known:
                result.append({'entry': name, 'status': 'orphaned directory', 'action': 'manual review'})
        return result
    finally:
        for fd in (qfd, rootfd, lock, parent):
            if fd is not None: os.close(fd)

def recover_fixture(root, txn, *, hook=lambda stage: None):
    """Explicit fixture-only recovery under the cooperative-writer contract.

    Restore a complete, digest-verified quarantined directory to its unoccupied
    original name, or clear a prepared journal when the unchanged source is still
    present. A partial/missing/ambiguous backup is never reconstructed or deleted.
    This assumes cooperating writers; dev/inode across a crash is not proof against
    same-UID tampering or inode reuse. No CLI, scheduler, or PR19 --apply uses it.
    """
    root = ensure_fixture(root)
    if not re.fullmatch(r'[0-9a-f]{32}', txn): raise Unsafe('invalid transaction')
    parent = os.open(root.parent, DIR)
    lock = rootfd = qfd = targetfd = None
    handles = {}
    try:
        lock = os.open('.retention-fixture.lock', os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=parent)
        fcntl.flock(lock, fcntl.LOCK_EX)
        rootfd = os.open('scheduled', DIR, dir_fd=parent)
        qfd = os.open('.retention-quarantine', DIR, dir_fd=rootfd)
        fd = os.open(txn + '.json', FILE, dir_fd=qfd)
        with os.fdopen(fd, 'rb') as f: data = f.read(4097)
        try:
            record = json.loads(data)
            name = record['source']
            if (len(data) > 4096 or record['transaction'] != txn or not NAME.fullmatch(name) or
                record['state'] not in ('prepared', 'quarantined', 'deleting') or
                not isinstance(record['target_inode'], list) or len(record['target_inode']) != 2):
                raise Unsafe('invalid journal')
        except (KeyError, TypeError, ValueError) as error:
            raise Unsafe('invalid journal') from error
        try:
            targetfd = os.open(txn + '.dir', DIR, dir_fd=qfd)
            quarantined = True
        except FileNotFoundError:
            if record['state'] != 'prepared': raise Unsafe('missing quarantine; manual review') from None
            targetfd = os.open(name, DIR, dir_fd=rootfd)
            quarantined = False
        if list(identity(os.fstat(targetfd))) != record['target_inode']:
            raise Unsafe('recorded inode differs; manual review')
        handles, versions = snapshot(targetfd)
        hook('recovery_verified')
        if not entry_is(parent, 'scheduled', rootfd) or not entry_is(rootfd, '.retention-quarantine', qfd):
            raise Unsafe('root or quarantine replaced')
        if quarantined:
            if not entry_is(qfd, txn + '.dir', targetfd): raise Unsafe('quarantine target replaced')
            check_snapshot(targetfd, handles, versions)
            rename_noreplace(qfd, txn + '.dir', rootfd, name)
            os.fsync(qfd); os.fsync(rootfd)
            hook('recovery_moved')
            if not entry_is(rootfd, name, targetfd): raise Unsafe('restored target replaced')
        elif not entry_is(rootfd, name, targetfd):
            raise Unsafe('prepared source replaced')
        check_snapshot(targetfd, handles, versions)
        os.unlink(txn + '.json', dir_fd=qfd); os.fsync(qfd)
        return name
    finally:
        for fd in handles.values(): os.close(fd)
        for fd in (targetfd, qfd, rootfd, lock, parent):
            if fd is not None: os.close(fd)
