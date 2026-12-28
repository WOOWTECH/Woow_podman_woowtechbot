#!/usr/bin/env python3
"""Fake Odoo MCP endpoint for the runner real-host test (test branch only).

Listens on ADDR:PORT with a throwaway self-signed certificate, so the add-on's read-only MCP gateway
(which only trusts public CAs) can never complete a request: the point is that nothing ever reaches a
real Odoo service. Every connection attempt is logged as one JSON line (time, peer, TLS result, request
line when the handshake succeeds), and every finished request gets a 503 JSON-RPC error.

usage: fake-odoo.py ADDR PORT CERT KEY LOG
"""
import json
import socket
import ssl
import sys
import threading
import time

addr, port, cert, key, log_path = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(cert, key)
lock = threading.Lock()


def log(entry):
    entry['t'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    with lock, open(log_path, 'a') as f:
        f.write(json.dumps(entry) + '\n')


def handle(conn, peer):
    entry = {'peer': peer[0]}
    conn.settimeout(10)
    try:
        tls = ctx.wrap_socket(conn, server_side=True)
    except Exception as error:  # the gateway refuses the self-signed certificate: expected
        entry['tls'] = 'failed: ' + str(error)[:160]
        log(entry)
        conn.close()
        return
    entry['tls'] = 'ok'
    try:
        data = tls.recv(4096).decode('latin-1')
        entry['request'] = data.split('\r\n', 1)[0][:200]
        body = b'{"jsonrpc":"2.0","id":null,"error":{"code":-32000,"message":"fake Odoo endpoint"}}'
        tls.sendall(b'HTTP/1.1 503 Service Unavailable\r\ncontent-type: application/json\r\ncontent-length: '
                    + str(len(body)).encode() + b'\r\nconnection: close\r\n\r\n' + body)
    except Exception as error:
        entry['error'] = str(error)[:160]
    log(entry)
    try:
        tls.close()
    except Exception:
        pass


server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind((addr, port))
server.listen(16)
log({'event': 'listening', 'addr': addr, 'port': port})
while True:
    conn, peer = server.accept()
    threading.Thread(target=handle, args=(conn, peer), daemon=True).start()
