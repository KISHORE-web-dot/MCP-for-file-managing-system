"""
test_client.py — Automated end-to-end test
============================================
Runs a scripted sequence of commands against a running server and
prints a pass/fail report.

Usage (server must already be running):
    python test_client.py [--host HOST] [--port PORT]
"""

import argparse
import io
import socket
import sys
import os

# Force UTF-8 output so Unicode symbols work in any Windows terminal
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# Enable ANSI on Windows
if sys.platform == "win32":
    os.system("")

from protocol import (
    CMD_COPY, CMD_DELETE, CMD_LIST, CMD_MOVE, CMD_PING, CMD_CREATE,
    CMD_RENAME, CMD_APPEND, CMD_FIND,
    STATUS_OK, STATUS_NOT_FOUND, STATUS_EXISTS,
    STATUS_NAMES, decode_frame, encode_frame,
)


def send(sock, code, payload):
    sock.sendall(encode_frame(code, payload))
    return decode_frame(sock)


# ── ANSI helpers ──────────────────────────────────────────────────────────────
def green(t):  return f"\033[92m{t}\033[0m"
def red(t):    return f"\033[91m{t}\033[0m"
def yellow(t): return f"\033[93m{t}\033[0m"
def cyan(t):   return f"\033[96m{t}\033[0m"
def bold(t):   return f"\033[1m{t}\033[0m"

PASS = green("  [PASS]")
FAIL = red  ("  [FAIL]")


def run_tests(sock):
    results = []

    def check(desc, status, expected_status, response):
        ok = (status == expected_status)
        tag = PASS if ok else FAIL
        results.append(ok)
        exp = STATUS_NAMES.get(expected_status, hex(expected_status))
        got = STATUS_NAMES.get(status,          hex(status))
        msg = response.get("message", "")
        print(f"{tag}  {desc}")
        if not ok:
            print(f"       expected={exp}, got={got}  msg={msg}")
        else:
            print(f"       {yellow(msg or str(response))}")

    print(bold("\n=== File MCP — Automated Test Suite ===\n"))

    # ── T01: Ping ─────────────────────────────────────────────────────────────
    s, r = send(sock, CMD_PING, {})
    check("T01 PING", s, STATUS_OK, r)

    # ── T01b: Create a file ───────────────────────────────────────────────────
    s, r = send(sock, CMD_CREATE, {"path": "created_file.txt", "content": "Hello MCP!"})
    check("T01b CREATE created_file.txt", s, STATUS_OK, r)

    # ── T01c: Append to bottom ────────────────────────────────────────────────
    s, r = send(sock, CMD_APPEND, {"path": "created_file.txt", "content": "Bottom line", "position": "bottom"})
    check("T01c APPEND bottom", s, STATUS_OK, r)

    # ── T01c2: Append to top ──────────────────────────────────────────────────
    s, r = send(sock, CMD_APPEND, {"path": "created_file.txt", "content": "Header line", "position": "top"})
    check("T01c2 APPEND top", s, STATUS_OK, r)

    # ── T01c3: Append to specific line ────────────────────────────────────────
    s, r = send(sock, CMD_APPEND, {"path": "created_file.txt", "content": "Middle line", "position": "line", "line": 2})
    check("T01c3 APPEND line 2", s, STATUS_OK, r)

    # ── T01d: Rename the file ─────────────────────────────────────────────────
    s, r = send(sock, CMD_RENAME, {"src": "created_file.txt", "dst": "renamed_file.txt"})
    check("T01d RENAME created_file.txt -> renamed_file.txt", s, STATUS_OK, r)

    # ── T01e: Find files ──────────────────────────────────────────────────────
    s, r = send(sock, CMD_FIND, {"query": "txt"})
    check("T01e FIND txt", s, STATUS_OK, r)
    if s == STATUS_OK:
        print(f"       matches={[m['path'] for m in r.get('matches', [])]}")

    # ── T02: List root ────────────────────────────────────────────────────────
    s, r = send(sock, CMD_LIST, {"path": "."})
    check("T02 LIST root", s, STATUS_OK, r)
    if s == STATUS_OK:
        print(f"       entries={[e['name'] for e in r.get('entries', [])]}")

    # ── T03: Copy existing sample file ────────────────────────────────────────
    s, r = send(sock, CMD_COPY, {"src": "sample.txt", "dst": "sample_copy.txt"})
    check("T03 COPY sample.txt → sample_copy.txt", s, STATUS_OK, r)

    # ── T04: Copy again (should fail with EXISTS) ─────────────────────────────
    s, r = send(sock, CMD_COPY, {"src": "sample.txt", "dst": "sample_copy.txt"})
    check("T04 COPY (duplicate, expect EXISTS)", s, STATUS_EXISTS, r)

    # ── T04b: Copy again with force (should succeed) ──────────────────────────
    s, r = send(sock, CMD_COPY, {"src": "sample.txt", "dst": "sample_copy.txt", "force": True})
    check("T04b COPY (force, expect OK)", s, STATUS_OK, r)

    # ── T05: Move the copy ────────────────────────────────────────────────────
    s, r = send(sock, CMD_MOVE, {"src": "sample_copy.txt", "dst": "moved/sample_moved.txt"})
    check("T05 MOVE sample_copy.txt → moved/sample_moved.txt", s, STATUS_OK, r)

    # ── T06: List moved/ ──────────────────────────────────────────────────────
    s, r = send(sock, CMD_LIST, {"path": "moved"})
    check("T06 LIST moved/", s, STATUS_OK, r)
    if s == STATUS_OK:
        print(f"       entries={[e['name'] for e in r.get('entries', [])]}")

    # ── T07: Delete moved file ────────────────────────────────────────────────
    s, r = send(sock, CMD_DELETE, {"path": "moved/sample_moved.txt"})
    check("T07 DELETE moved/sample_moved.txt", s, STATUS_OK, r)

    # ── T08: Delete again (should fail NOT_FOUND) ─────────────────────────────
    s, r = send(sock, CMD_DELETE, {"path": "moved/sample_moved.txt"})
    check("T08 DELETE (missing, expect NOT_FOUND)", s, STATUS_NOT_FOUND, r)

    # ── T09: Path traversal attempt ───────────────────────────────────────────
    s, r = send(sock, CMD_DELETE, {"path": "../../important_system_file.txt"})
    expected = "ERR_NOT_FOUND or ERR_PERMISSION"
    from protocol import STATUS_PERMISSION
    ok = s in (STATUS_NOT_FOUND, STATUS_PERMISSION)
    tag = PASS if ok else FAIL
    results.append(ok)
    print(f"{tag}  T09 PATH-TRAVERSAL blocked ({STATUS_NAMES.get(s, hex(s))})")

    # ── T10: Delete moved/ directory ─────────────────────────────────────────
    s, r = send(sock, CMD_DELETE, {"path": "moved"})
    check("T10 DELETE moved/ (empty dir)", s, STATUS_OK, r)

    # ── T11: Delete created file ──────────────────────────────────────────────
    s, r = send(sock, CMD_DELETE, {"path": "renamed_file.txt"})
    check("T11 DELETE renamed_file.txt", s, STATUS_OK, r)

    # ── Summary ───────────────────────────────────────────────────────────────
    total   = len(results)
    passed  = sum(results)
    failed  = total - passed
    colour  = green if failed == 0 else red
    print(f"\n{bold('─'*42)}")
    print(colour(f"  Result: {passed}/{total} tests passed" + (f"  ({failed} FAILED)" if failed else "  ✔ All good!")))
    print(f"{bold('─'*42)}\n")

    return failed == 0


def main():
    if sys.platform == "win32":
        os.system("")

    parser = argparse.ArgumentParser(description="File MCP automated test")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=9000, type=int)
    args = parser.parse_args()

    print(f"Connecting to {args.host}:{args.port} …")
    try:
        sock = socket.create_connection((args.host, args.port), timeout=5)
        sock.settimeout(None)
    except (ConnectionRefusedError, TimeoutError) as e:
        print(red(f"  Cannot connect: {e}"))
        sys.exit(1)

    with sock:
        success = run_tests(sock)

    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
