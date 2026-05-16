"""
client.py — File MCP Client (Interactive Shell)
================================================
Connects to the File MCP Server and provides an interactive REPL for
sending file operation commands.

Usage:
    python client.py [--host HOST] [--port PORT]

Interactive commands (all paths are relative to the server's sandbox):
    copy  <src> <dst>     Copy a file or directory
    move  <src> <dst>     Move/rename a file or directory
    del   <path>          Delete a file or directory
    list  [path]          List directory contents (default: root ".")
    ping                  Check server liveness
    help                  Show this help
    exit / quit           Disconnect and exit
"""

import argparse
import io
import json
import logging
import re
import shlex
import socket
import sys

# Force UTF-8 output so Unicode characters display correctly in any Windows terminal
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from protocol import (
    CMD_COPY, CMD_DELETE, CMD_LIST, CMD_MOVE, CMD_PING, CMD_CREATE,
    CMD_RENAME, CMD_APPEND, CMD_FIND,
    STATUS_OK, STATUS_NAMES,
    decode_frame, encode_frame,
)

# ── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s  [CLIENT] %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("client")

# ── ANSI colours (Windows-safe via colorama-free approach) ───────────────────
def _c(code, text):
    return f"\033[{code}m{text}\033[0m"

GREEN  = lambda t: _c("92", t)
RED    = lambda t: _c("91", t)
YELLOW = lambda t: _c("93", t)
CYAN   = lambda t: _c("96", t)
BOLD   = lambda t: _c("1",  t)


# ─────────────────────────────────────────────────────────────────────────────
# Low-level send/receive
# ─────────────────────────────────────────────────────────────────────────────

def send_command(sock: socket.socket, cmd_code: int, payload: dict) -> tuple[int, dict]:
    """Send a command frame and receive the response."""
    frame = encode_frame(cmd_code, payload)
    log.debug(f"Sending frame: code=0x{cmd_code:02X} payload={payload}")
    sock.sendall(frame)
    status, response = decode_frame(sock)
    log.debug(f"Response: status=0x{status:02X} body={response}")
    return status, response


# ─────────────────────────────────────────────────────────────────────────────
# Result printer
# ─────────────────────────────────────────────────────────────────────────────

def print_result(status: int, response: dict):
    status_name = STATUS_NAMES.get(status, f"0x{status:02X}")
    ok = (status == STATUS_OK)
    label = GREEN(f"[{status_name}]") if ok else RED(f"[{status_name}]")

    if "message" in response:
        print(f"  {label}  {response['message']}")
    elif "entries" in response:
        entries = response["entries"]
        path    = response.get("path", ".")
        print(f"  {label}  Listing of '{CYAN(path)}' — {len(entries)} item(s):")
        for e in entries:
            t    = "[DIR] " if e["type"] == "dir" else "[FILE]"
            size = f"  ({e['size']:,} bytes)" if e.get("size") is not None else ""
            print(f"    {t}  {e['name']}{YELLOW(size)}")
    elif "matches" in response:
        matches = response["matches"]
        query = response.get("query", "")
        print(f"  {label}  Search results for '{YELLOW(query)}' — {len(matches)} match(es):")
        for m in matches:
            t = "[DIR] " if m["type"] == "dir" else "[FILE]"
            print(f"    {t}  {m['path']}")
    else:
        print(f"  {label}  {json.dumps(response, indent=2)}")


# ─────────────────────────────────────────────────────────────────────────────
# Command dispatchers
# ─────────────────────────────────────────────────────────────────────────────

HELP_TEXT = f"""
{BOLD('File MCP Client — Command Reference')}
{'─'*44}
  {CYAN('create')} <path> [content] Create a new text file
  {CYAN('append')} <path> [--top | --bottom | --line N] <content> Add text
  {CYAN('find')}   <query>       Search for files by name
  {CYAN('copy')}   [-f|--force] <src> <dst>   Copy file/dir inside server sandbox
  {CYAN('rename')} [-f|--force] <src> <dst>   Rename file/dir inside server sandbox
  {CYAN('move')}   [-f|--force] <src> <dst>   Move/rename file/dir inside server sandbox
  {CYAN('del')}   <path>        Delete file/dir inside server sandbox
  {CYAN('list')}  [path]        List directory (default: sandbox root)
  {CYAN('ping')}                Check server liveness
  {CYAN('help')}                Show this help message
  {CYAN('exit')} / {CYAN('quit')}        Disconnect and exit

Paths are relative to the server's --sandbox directory.
Use forward slashes or backslashes; they are normalised on the server.
"""


def dispatch(sock: socket.socket, tokens: list[str]) -> bool:
    """
    Parse *tokens* and send the appropriate command.
    Returns False when the user wants to quit.
    """
    if not tokens:
        return True

    verb = tokens[0].lower()

    if verb in ("exit", "quit"):
        print("  Bye!")
        return False

    if verb == "help":
        print(HELP_TEXT)
        return True

    if verb == "ping":
        status, resp = send_command(sock, CMD_PING, {})
        print_result(status, resp)
        return True

    if verb == "copy":
        force = False
        args = tokens[1:]
        if "--force" in args:
            force = True
            args.remove("--force")
        elif "-f" in args:
            force = True
            args.remove("-f")
        if len(args) < 2:
            print(RED("  Usage: copy [-f|--force] <src> <dst>"))
            return True
        status, resp = send_command(sock, CMD_COPY, {"src": args[0], "dst": args[1], "force": force})
        print_result(status, resp)
        return True

    if verb == "move":
        force = False
        args = tokens[1:]
        if "--force" in args:
            force = True
            args.remove("--force")
        elif "-f" in args:
            force = True
            args.remove("-f")
        if len(args) < 2:
            print(RED("  Usage: move [-f|--force] <src> <dst>"))
            return True
        status, resp = send_command(sock, CMD_MOVE, {"src": args[0], "dst": args[1], "force": force})
        print_result(status, resp)
        return True

    if verb in ("del", "delete", "rm"):
        if len(tokens) < 2:
            print(RED("  Usage: del <path>"))
            return True
        status, resp = send_command(sock, CMD_DELETE, {"path": tokens[1]})
        print_result(status, resp)
        return True

    if verb == "list":
        path = tokens[1] if len(tokens) > 1 else "."
        status, resp = send_command(sock, CMD_LIST, {"path": path})
        print_result(status, resp)
        return True

    if verb == "create":
        if len(tokens) < 2:
            print(RED("  Usage: create <path> [content...]"))
            return True
        path = tokens[1]
        content = " ".join(tokens[2:]) if len(tokens) > 2 else ""
        status, resp = send_command(sock, CMD_CREATE, {"path": path, "content": content})
        print_result(status, resp)
        return True

    if verb == "append":
        if len(tokens) < 3:
            print(RED("  Usage: append <path> [--top | --bottom | --line N] <content...>"))
            return True
            
        path = tokens[1]
        position = "bottom"
        line = 0
        content_idx = 2
        
        if tokens[2] == "--top":
            position = "top"
            content_idx = 3
        elif tokens[2] == "--bottom":
            position = "bottom"
            content_idx = 3
        elif tokens[2] == "--line":
            if len(tokens) < 5:
                print(RED("  Usage: append <path> --line N <content...>"))
                return True
            position = "line"
            try:
                line = int(tokens[3])
            except ValueError:
                print(RED("  Line must be a number."))
                return True
            content_idx = 4
        else:
            line_match = re.fullmatch(r"--line=?(\d+)", tokens[2])
            if line_match:
                position = "line"
                line = int(line_match.group(1))
                content_idx = 3
            
        content = " ".join(tokens[content_idx:])
        if not content:
            print(RED("  Usage: append <path> [--top | --bottom | --line N] <content...>"))
            return True
            
        status, resp = send_command(sock, CMD_APPEND, {
            "path": path, 
            "content": content, 
            "position": position, 
            "line": line
        })
        print_result(status, resp)
        return True

    if verb == "rename":
        force = False
        args = tokens[1:]
        if "--force" in args:
            force = True
            args.remove("--force")
        elif "-f" in args:
            force = True
            args.remove("-f")
        if len(args) < 2:
            print(RED("  Usage: rename [-f|--force] <src> <dst>"))
            return True
        status, resp = send_command(sock, CMD_RENAME, {"src": args[0], "dst": args[1], "force": force})
        print_result(status, resp)
        return True

    if verb == "find":
        if len(tokens) < 2:
            print(RED("  Usage: find <query>"))
            return True
        status, resp = send_command(sock, CMD_FIND, {"query": tokens[1]})
        print_result(status, resp)
        return True

    print(RED(f"  Unknown command: '{verb}'.  Type 'help' for usage."))
    return True


# ─────────────────────────────────────────────────────────────────────────────
# REPL
# ─────────────────────────────────────────────────────────────────────────────

BANNER = """
+--------------------------------------------------+
|          File MCP Client  (CFOP v1.0)            |
|  Type 'help' for commands,  'exit' to quit.      |
+--------------------------------------------------+
"""

def repl(sock: socket.socket, host: str, port: int):
    print(CYAN(BANNER))
    print(f"  Connected to {BOLD(host)}:{BOLD(str(port))}\n")

    while True:
        try:
            line = input(BOLD("mcp> ")).strip()
        except (EOFError, KeyboardInterrupt):
            print("\n  Interrupted. Bye!")
            break

        if not line:
            continue

        try:
            tokens = shlex.split(line)
        except ValueError as e:
            print(RED(f"  Parse error: {e}"))
            continue

        try:
            if not dispatch(sock, tokens):
                break
        except ConnectionError as e:
            print(RED(f"  Connection lost: {e}"))
            break
        except Exception as e:
            print(RED(f"  Error: {e}"))
            log.exception("Unexpected error")


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def main():
    # Enable ANSI escapes on Windows
    if sys.platform == "win32":
        import os
        os.system("")   # triggers VT-processing mode in conhost/Windows Terminal

    parser = argparse.ArgumentParser(description="File MCP Client")
    parser.add_argument("--host", default="127.0.0.1", help="Server address (default: 127.0.0.1)")
    parser.add_argument("--port", default=9000, type=int, help="Server port (default: 9000)")
    args = parser.parse_args()

    print(f"Connecting to {args.host}:{args.port} …")
    try:
        sock = socket.create_connection((args.host, args.port), timeout=5)
        sock.settimeout(None)   # blocking after connect
    except (ConnectionRefusedError, TimeoutError) as e:
        print(RED(f"  Cannot connect: {e}"))
        sys.exit(1)

    with sock:
        repl(sock, args.host, args.port)


if __name__ == "__main__":
    main()
