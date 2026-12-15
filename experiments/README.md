# PR19 retention: isolated research candidate (2026-12-06)

This directory holds an isolated experiment originally based on `0fa2988`. It is not a release, production tool, or scheduling integration. `scripts/backup-retention.py` and the existing scheduler remain unchanged; `--apply` is still rejected. All experimental operations accept only synthetic `experiments/fixtures/<temporary>/scheduled` roots bearing a marker created by the tests. The guard is an accident-prevention measure, not a security boundary against a same-UID adversary.

## Existing failure and baseline

The historical implementation at `28b0e20` calls `eligible()` then `shutil.rmtree()` using a path. `reproduce.py` loads that historical code into memory, makes a temporary fixture below `experiments/fixtures`, constrains `rmtree` to the single fixture path and swaps it at the selected/path boundary. It reports `replacement_deleted=True original_preserved=True` and deliberately exits 1. This is the old code, not a test failure in 0fa2988; the original report used a simulated scheduling point. The candidate suite includes an actual second-process swap.

## Threat model and guarantees

* **Cooperative same-UID actors:** every writer, backup, restore, reader that depends on a name, retention worker and recovery operator must hold the *same* lock from before selection through mutation, directory sync and completion. Under that precondition the fixture experiment serializes two retention workers, pins source directory and file descriptors, verifies the exact file set and digests, rejects symlinks/hard links and different devices, and uses dirfd-relative operations plus `renameat2(RENAME_NOREPLACE)` to move the target into a quarantine without overwriting an existing entry. A durable journal is written before rename and before deletion. Revalidation checks inode, metadata and directory membership. Each removal is followed by directory `fsync`.
* **Uncooperative same UID:** `flock` is advisory. Another process can replace directories, files, the lock, the journal, or write through existing descriptors, and may call `unlink` itself. An attacker can replace a file *between* the last inode check and `unlink`; `test_documented_uncooperative_last_moment_swap_is_not_prevented` proves the unverified replacement can be deleted. Post-crash `(device,inode)` equality does not prove continuity: inode numbers can be reused, files can be edited, and the journal can be forged by the same UID. Open descriptors protect from inode reuse only while that process holds them. No claim of hostile same-UID safety is made. This remains a deployment blocker if that threat is in scope. A solution needs a stronger authority boundary, immutable snapshots/versioning, or another design that eliminates same-UID mutation of the deletion namespace; an extra stat or advisory lock is insufficient.
* The selector remains the existing PR19 path-based selector; the target is opened before selection and compared afterward. These checks are meaningful only with cooperative writers. PR19's `ql_lock` is a lock-directory protocol, **not** this experiment's `flock`. None of backup, restore, scheduling, or external writers currently take the experimental lock. They do not interoperate. A production proposal needs a single documented lock ordering, lifecycle and ownership/inheritance semantics, plus integration tests with the actual actors and interrupted lock owners.

## Crash and recovery behavior

A journal is created and synced before moving a candidate. A crash or I/O error can leave a prepared journal, a complete quarantined directory, a partially deleted directory, a missing directory after final removal, or an incomplete journal. Any leftover entry blocks new deletion. `audit_fixture()` reports the state without repair and treats a truncated journal and orphan as manual review. It never treats a historical inode match as proof of identity against hostile actors.

`recover_fixture()` is an **explicit fixture-only operation** under the cooperative threat model. It verifies the journal, recorded device/inode, exact file set and checksums, pins FDs, and uses no-overwrite rename to restore a *complete* quarantined directory. A complete original still in place after a `prepared` interruption can have its journal cleared after verification. An occupied source, partial/missing/corrupt copy, invalid journal, or inconsistent inode is left for manual review; partially deleted bytes cannot be reconstructed. A crash after the recovery rename can leave the full copy at the original name and a journal; later recovery may intentionally stop for manual review. There is no automatic replay and no rollback guarantee for a partially deleted backup. Real recovery needs another intact backup and operator validation; do not use this experimental function on real backups.

`fsync`/`renameat2` are Linux/filesystem dependent; tests use SIGKILL and injected exceptions, not power-loss, journal replay, filesystem fault injection, mount namespace attacks, NFS, or actual storage failure. Success cannot prove durability on an arbitrary filesystem. All tests use a local temporary fixture, not the service or a real backup.

## Run inside this independent clone

```bash
PYTHONDONTWRITEBYTECODE=1 python3 experiments/reproduce.py  # exits 1 by design
PYTHONDONTWRITEBYTECODE=1 python3 experiments/test_retention_candidate.py
PYTHONDONTWRITEBYTECODE=1 TMPDIR="$PWD/experiments/fixtures" python3 tests/test_backup_retention.py -v
PYTHONDONTWRITEBYTECODE=1 TMPDIR="$PWD/experiments/fixtures" python3 tests/test_scheduled_backup.py -v
```

Candidate tests cover clean deletion, selection/verification directory swaps, an actual cooperating and noncooperating second process, symlink and hard-link refusal, `RENAME_NOREPLACE` collision, file replacement, nine SIGKILL stages, partial deletion, journal corruption, interrupted recovery, complete-copy restoration, and preserving a replacement destination. The original fail-closed `--apply` and schedule/installer tests remain in place. These tests do not justify enabling retention or the still-blocked scheduled backup.

Checksums establish consistency with the included checksum list, not authenticity against a writer able to change both the files and the checksum list. The journal is experimental and has not been independently reviewed.
