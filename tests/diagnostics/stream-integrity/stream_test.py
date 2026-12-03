#!/usr/bin/env python3
"""Bounded local pipe -> TCP integrity and two-phase receipt fault harness."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import struct
import threading
import time

MAGIC = b'SYN1'
HEADER = struct.Struct('!4sQ32s')
PREPARED = b'PREPARED:'
COMMIT = b'COMMIT:'
COMMITTED = b'COMMITTED:'
REJECT = b'REJECT'
CHUNK = 16 * 1024
TIMEOUT = 10.0
# Repeating bytes are intentional synthetic fixtures; sha256 covers every byte.
BLOCK = bytes(range(256)) * (CHUNK // 256)


def pieces(n: int):
    while n:
        b = BLOCK[:min(n, CHUNK)]
        yield b
        n -= len(b)


def digest(n: int) -> bytes:
    h = hashlib.sha256()
    for b in pieces(n):
        h.update(b)
    return h.digest()


def recv_exact(sock: socket.socket, length: int) -> bytes:
    out = bytearray()
    while len(out) < length:
        b = sock.recv(length - len(out))
        if not b:
            raise EOFError(f'expected {length} bytes, received {len(out)}')
        out.extend(b)
    return bytes(out)


def write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        if not n:
            raise OSError('pipe write returned zero')
        view = view[n:]


def receiver(listener: socket.socket, state: dict, fault: str, slow_delay: float) -> None:
    try:
        conn, _ = listener.accept()
        with conn:
            conn.settimeout(TIMEOUT)
            magic, length, expected = HEADER.unpack(recv_exact(conn, HEADER.size))
            if magic != MAGIC:
                raise ValueError('bad header')
            h = hashlib.sha256()
            received = 0
            while received < length:
                b = conn.recv(min(CHUNK, length - received))
                if not b:
                    state.update(receiver='rejected', reason='truncated', received=received)
                    conn.sendall(REJECT)
                    return
                h.update(b)
                received += len(b)
                if slow_delay:
                    time.sleep(slow_delay)
            actual = h.digest()
            state.update(received=received, actual_sha256=actual.hex())
            if actual != expected:
                state.update(receiver='rejected', reason='hash_mismatch')
                conn.sendall(REJECT)
                return
            state['receiver'] = 'prepared'
            token = actual.hex().encode('ascii')
            if fault == 'drop_prepared':
                return
            conn.sendall(PREPARED + token)
            try:
                confirmation = recv_exact(conn, len(COMMIT) + len(token))
            except (EOFError, OSError):
                state['reason'] = 'commit_not_received'
                return
            if confirmation != COMMIT + token:
                state.update(receiver='rejected', reason='invalid_commit')
                return
            # This is in-memory simulated state, not durable storage.
            state['receiver'] = 'committed'
            reply = COMMITTED + token
            if fault == 'drop_final':
                return
            if fault == 'partial_final':
                conn.sendall(reply[:len(reply) // 2])
                return
            conn.sendall(reply)
    except Exception as exc:
        state.update(receiver='error', reason=f'{type(exc).__name__}: {exc}')
    finally:
        listener.close()


def run_case(name: str, size: int, fault: str = '', slow_delay: float = 0.0) -> dict:
    expected = digest(size)
    state: dict = {'receiver': 'waiting'}
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.settimeout(TIMEOUT)
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    address = listener.getsockname()
    worker = threading.Thread(target=receiver, args=(listener, state, fault, slow_delay), daemon=True)
    worker.start()
    rfd, wfd = os.pipe()
    producer_state: dict = {}

    def produce():
        try:
            amount = size // 2 if fault == 'truncate' else size
            for b in pieces(amount):
                write_all(wfd, b)
            producer_state['status'] = 'finished'
        except BrokenPipeError:
            producer_state['status'] = 'consumer_closed'
        except OSError as exc:
            producer_state['status'] = f'error: {exc}'
        finally:
            os.close(wfd)

    producer = threading.Thread(target=produce, daemon=True)
    producer.start()
    sender = 'error'
    reason = ''
    sent = 0
    started = time.monotonic()
    try:
        with socket.create_connection(address, timeout=TIMEOUT) as conn:
            conn.settimeout(TIMEOUT)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 32 * 1024)
            claimed = bytes([expected[0] ^ 1]) + expected[1:] if fault == 'wrong_hash' else expected
            conn.sendall(HEADER.pack(MAGIC, size, claimed))
            while True:
                b = os.read(rfd, CHUNK)
                if not b:
                    break
                conn.sendall(b)
                sent += len(b)
            if fault == 'truncate':
                conn.shutdown(socket.SHUT_WR)
            try:
                # Read a fixed-length token; reject has its own fixed short frame.
                prefix = recv_exact(conn, len(REJECT))
                if prefix == REJECT:
                    sender, reason = 'rejected', 'receiver_rejected'
                else:
                    prepared = prefix + recv_exact(conn, len(PREPARED) + 64 - len(prefix))
                    if prepared != PREPARED + expected.hex().encode('ascii'):
                        sender, reason = 'error', 'invalid_prepared'
                    elif fault == 'drop_commit':
                        conn.shutdown(socket.SHUT_WR)
                        sender, reason = 'not_confirmed', 'commit_not_sent'
                    else:
                        conn.sendall(COMMIT + expected.hex().encode('ascii'))
                        try:
                            if fault == 'client_partial_final':
                                part = recv_exact(conn, len(COMMITTED))
                                state['client_final_bytes_read'] = len(part)
                                sender, reason = 'unknown', 'final_receipt_not_fully_read'
                            else:
                                final = recv_exact(conn, len(COMMITTED) + 64)
                                if final == COMMITTED + expected.hex().encode('ascii'):
                                    sender, reason = 'success', 'final_receipt_verified'
                                else:
                                    sender, reason = 'unknown', 'invalid_final_receipt'
                        except (EOFError, OSError) as exc:
                            sender, reason = 'unknown', f'final_receipt_incomplete: {type(exc).__name__}'
            except (EOFError, OSError) as exc:
                sender, reason = 'not_confirmed', f'prepared_incomplete: {type(exc).__name__}'
    except (EOFError, OSError) as exc:
        sender, reason = 'error', f'transport: {type(exc).__name__}: {exc}'
    finally:
        os.close(rfd)
        producer.join(TIMEOUT + 1)
        worker.join(TIMEOUT + 1)
    if producer.is_alive() or worker.is_alive():
        raise RuntimeError('worker did not terminate within timeout')
    return {'case': name, 'fault': fault or 'none', 'declared_bytes': size,
            'sent_bytes': sent, 'expected_sha256': expected.hex(), 'sender': sender,
            'sender_reason': reason, 'producer': producer_state.get('status'),
            **state, 'elapsed_seconds': round(time.monotonic() - started, 4)}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--size-mib', type=int, default=2, choices=range(1, 17), metavar='1..16',
                   help='synthetic payload size per case (default 2 MiB, max 16 MiB)')
    args = p.parse_args()
    size = args.size_mib * 1024 * 1024
    scenarios = [
        ('normal', '', 0, 'success', 'committed', None),
        ('slow_reader', '', 0.001, 'success', 'committed', None),
        ('truncated_pipe', 'truncate', 0, 'rejected', 'rejected', 'truncated'),
        ('wrong_sha256', 'wrong_hash', 0, 'rejected', 'rejected', 'hash_mismatch'),
        ('prepared_receipt_lost', 'drop_prepared', 0, 'not_confirmed', 'prepared', None),
        ('commit_lost', 'drop_commit', 0, 'not_confirmed', 'prepared', 'commit_not_received'),
        ('final_receipt_lost', 'drop_final', 0, 'unknown', 'committed', None),
        ('final_receipt_partial', 'partial_final', 0, 'unknown', 'committed', None),
        ('client_did_not_read_final', 'client_partial_final', 0, 'unknown', 'committed', None),
    ]
    all_ok = True
    for name, fault, delay, expected_sender, expected_receiver, expected_reason in scenarios:
        result = run_case(name, size, fault, delay)
        passed = (result['sender'] == expected_sender and result['receiver'] == expected_receiver
                  and (expected_reason is None or result.get('reason') == expected_reason)
                  and result['producer'] == 'finished')
        if result['receiver'] in ('prepared', 'committed'):
            passed = passed and result.get('actual_sha256') == result['expected_sha256'] and result.get('received') == size
        if fault == 'client_partial_final':
            passed = passed and result.get('client_final_bytes_read') == len(COMMITTED)
        if fault == 'truncate':
            passed = passed and result.get('received') == size // 2 and result['sent_bytes'] == size // 2
        result['passed'] = passed
        all_ok &= passed
        print(json.dumps(result, ensure_ascii=False), flush=True)
    print(json.dumps({'summary': 'PASS' if all_ok else 'FAIL', 'cases': len(scenarios),
                      'chunk_bytes': CHUNK, 'max_payload_bytes_per_case': size}), flush=True)
    return 0 if all_ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
