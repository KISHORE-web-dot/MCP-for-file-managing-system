"""
server.py — File MCP Server
============================
Listens for client connections and executes file operations requested
through the CFOP v1.0 protocol.

Usage:
    python server.py [--host HOST] [--port PORT] [--sandbox DIR]

Options:
    --host     Bind address (default: 0.0.0.0)
    --port     TCP port     (default: 9000)
    --sandbox  Root directory the server is allowed to operate in.
               All paths sent by clients are resolved relative to this
               directory, preventing path-traversal attacks.
               (default: ./server_files)
"""

import argparse
import logging
import os
import shutil
import socket
import threading
from pathlib import Path

from protocol import (
    CMD_COPY, CMD_DELETE, CMD_LIST, CMD_MOVE, CMD_PING, CMD_CREATE,
    CMD_RENAME, CMD_APPEND, CMD_FIND,
    STATUS_EXISTS, STATUS_GENERAL_ERR, STATUS_INVALID_CMD,
    STATUS_NOT_FOUND, STATUS_OK, STATUS_PERMISSION,
    CMD_NAMES, STATUS_NAMES,
    decode_frame, encode_frame,
)

# ── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  [SERVER] %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("server")


# ─────────────────────────────────────────────────────────────────────────────
# Path safety helper
# ─────────────────────────────────────────────────────────────────────────────

def safe_resolve(sandbox: Path, user_path: str) -> Path | None:
    """
    Resolve *user_path* inside *sandbox*.
    Returns the absolute Path if it is within the sandbox, else None.
    """
    try:
        resolved = (sandbox / user_path).resolve()
        sandbox_resolved = sandbox.resolve()
        if resolved == sandbox_resolved or sandbox_resolved in resolved.parents:
            return resolved
    except Exception:
        pass
    return None


# ─────────────────────────────────────────────────────────────────────────────
# File operation handlers
# ─────────────────────────────────────────────────────────────────────────────

def handle_copy(sandbox: Path, payload: dict) -> tuple[int, dict]:
    src_raw = payload.get("src", "")
    dst_raw = payload.get("dst", "")
    force = payload.get("force", False)

    src = safe_resolve(sandbox, src_raw)
    dst = safe_resolve(sandbox, dst_raw)

    if not src or not dst:
        return STATUS_PERMISSION, {"message": "Path traversal attempt detected."}
    if not src.exists():
        return STATUS_NOT_FOUND, {"message": f"Source not found: {src_raw}"}

    # If destination is an existing directory, copy INTO it
    if dst.is_dir():
        dst = dst / src.name
        # Keep dst_raw roughly accurate for the success/error messages
        dst_raw = f"{dst_raw}/{src.name}".strip("/")

    if dst.exists() and not force:
        return STATUS_EXISTS, {"message": f"Destination already exists: {dst_raw}"}

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(str(src), str(dst))
        else:
            shutil.copy2(str(src), str(dst))
        return STATUS_OK, {"message": f"Copied '{src_raw}' → '{dst_raw}'"}
    except PermissionError as e:
        return STATUS_PERMISSION, {"message": str(e)}
    except Exception as e:
        return STATUS_GENERAL_ERR, {"message": str(e)}


def handle_move(sandbox: Path, payload: dict) -> tuple[int, dict]:
    src_raw = payload.get("src", "")
    dst_raw = payload.get("dst", "")
    force = payload.get("force", False)

    src = safe_resolve(sandbox, src_raw)
    dst = safe_resolve(sandbox, dst_raw)

    if not src or not dst:
        return STATUS_PERMISSION, {"message": "Path traversal attempt detected."}
    if not src.exists():
        return STATUS_NOT_FOUND, {"message": f"Source not found: {src_raw}"}
        
    # If destination is an existing directory, move INTO it
    if dst.is_dir():
        dst = dst / src.name
        dst_raw = f"{dst_raw}/{src.name}".strip("/")

    if dst.exists() and not force:
        return STATUS_EXISTS, {"message": f"Destination already exists: {dst_raw}"}

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return STATUS_OK, {"message": f"Moved '{src_raw}' → '{dst_raw}'"}
    except PermissionError as e:
        return STATUS_PERMISSION, {"message": str(e)}
    except Exception as e:
        return STATUS_GENERAL_ERR, {"message": str(e)}


def handle_delete(sandbox: Path, payload: dict) -> tuple[int, dict]:
    path_raw = payload.get("path", "")
    path = safe_resolve(sandbox, path_raw)

    if not path:
        return STATUS_PERMISSION, {"message": "Path traversal attempt detected."}
    if not path.exists():
        return STATUS_NOT_FOUND, {"message": f"Path not found: {path_raw}"}

    try:
        if path.is_dir():
            shutil.rmtree(str(path))
        else:
            path.unlink()
        return STATUS_OK, {"message": f"Deleted '{path_raw}'"}
    except PermissionError as e:
        return STATUS_PERMISSION, {"message": str(e)}
    except Exception as e:
        return STATUS_GENERAL_ERR, {"message": str(e)}


def handle_list(sandbox: Path, payload: dict) -> tuple[int, dict]:
    path_raw = payload.get("path", ".")
    path = safe_resolve(sandbox, path_raw)

    if not path:
        return STATUS_PERMISSION, {"message": "Path traversal attempt detected."}
    if not path.exists():
        return STATUS_NOT_FOUND, {"message": f"Path not found: {path_raw}"}
    if not path.is_dir():
        return STATUS_GENERAL_ERR, {"message": f"Not a directory: {path_raw}"}

    try:
        entries = []
        for entry in sorted(path.iterdir()):
            entries.append({
                "name": entry.name,
                "type": "dir" if entry.is_dir() else "file",
                "size": entry.stat().st_size if entry.is_file() else None,
            })
        return STATUS_OK, {"path": path_raw, "entries": entries}
    except PermissionError as e:
        return STATUS_PERMISSION, {"message": str(e)}
    except Exception as e:
        return STATUS_GENERAL_ERR, {"message": str(e)}


def handle_ping(_sandbox, _payload) -> tuple[int, dict]:
    return STATUS_OK, {"message": "PONG"}


def handle_rename(sandbox: Path, payload: dict) -> tuple[int, dict]:
    src_raw = payload.get("src", "")
    dst_raw = payload.get("dst", "")
    force = payload.get("force", False)

    src = safe_resolve(sandbox, src_raw)
    dst = safe_resolve(sandbox, dst_raw)

    if not src or not dst:
        return STATUS_PERMISSION, {"message": "Path traversal attempt detected."}
    if not src.exists():
        return STATUS_NOT_FOUND, {"message": f"Source not found: {src_raw}"}
        
    # If destination is an existing directory, move INTO it
    if dst.is_dir():
        dst = dst / src.name
        dst_raw = f"{dst_raw}/{src.name}".strip("/")

    if dst.exists() and not force:
        return STATUS_EXISTS, {"message": f"Destination already exists: {dst_raw}"}

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return STATUS_OK, {"message": f"Renamed '{src_raw}' → '{dst_raw}'"}
    except PermissionError as e:
        return STATUS_PERMISSION, {"message": str(e)}
    except Exception as e:
        return STATUS_GENERAL_ERR, {"message": str(e)}


def handle_append(sandbox: Path, payload: dict) -> tuple[int, dict]:
    path_raw = payload.get("path", "")
    content = payload.get("content", "")
    if not content.endswith("\n"):
        content += "\n"
    position = payload.get("position", "bottom")
    line_num = payload.get("line", 0)

    path = safe_resolve(sandbox, path_raw)

    if not path:
        return STATUS_PERMISSION, {"message": "Path traversal attempt detected."}
    if not path.exists():
        return STATUS_NOT_FOUND, {"message": f"Path not found: {path_raw}"}

    try:
        if position == "bottom":
            with open(path, "r+", encoding="utf-8") as f:
                existing = f.read()
                if existing and not existing.endswith("\n"):
                    f.write("\n")
                f.write(content)
            return STATUS_OK, {"message": f"Appended at the bottom of '{path_raw}'"}
            
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
            
        if position == "top":
            lines.insert(0, content)
            msg = f"Appended at the header of '{path_raw}'"
        elif position == "line":
            try:
                line_num = int(line_num)
            except (TypeError, ValueError):
                return STATUS_GENERAL_ERR, {"message": "Line number must be a number"}

            if line_num < 1:
                return STATUS_GENERAL_ERR, {"message": "Line number must be 1 or greater"}

            idx = min(len(lines), line_num)
            if idx > 0 and not lines[idx - 1].endswith("\n"):
                lines[idx - 1] += "\n"
            lines.insert(idx, content)
            msg = f"Appended after line {line_num} of '{path_raw}'"
        else:
            return STATUS_GENERAL_ERR, {"message": "Invalid position modifier"}
            
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(lines)
            
        return STATUS_OK, {"message": msg}
    except PermissionError as e:
        return STATUS_PERMISSION, {"message": str(e)}
    except Exception as e:
        return STATUS_GENERAL_ERR, {"message": str(e)}


def handle_create(sandbox: Path, payload: dict) -> tuple[int, dict]:
    path_raw = payload.get("path", "")
    content = payload.get("content", "")
    path = safe_resolve(sandbox, path_raw)

    if not path:
        return STATUS_PERMISSION, {"message": "Path traversal attempt detected."}

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return STATUS_OK, {"message": f"Created file '{path_raw}'"}
    except PermissionError as e:
        return STATUS_PERMISSION, {"message": str(e)}
    except Exception as e:
        return STATUS_GENERAL_ERR, {"message": str(e)}


def handle_find(sandbox: Path, payload: dict) -> tuple[int, dict]:
    query = payload.get("query", "")
    if not query:
        return STATUS_GENERAL_ERR, {"message": "Query cannot be empty."}
        
    try:
        matches = []
        for path in sandbox.rglob(f"*{query}*"):
            matches.append({
                "path": path.relative_to(sandbox).as_posix(),
                "type": "dir" if path.is_dir() else "file"
            })
        return STATUS_OK, {"query": query, "matches": matches}
    except Exception as e:
        return STATUS_GENERAL_ERR, {"message": str(e)}


DISPATCH = {
    CMD_COPY:   handle_copy,
    CMD_MOVE:   handle_move,
    CMD_DELETE: handle_delete,
    CMD_LIST:   handle_list,
    CMD_PING:   handle_ping,
    CMD_CREATE: handle_create,
    CMD_RENAME: handle_rename,
    CMD_APPEND: handle_append,
    CMD_FIND:   handle_find,
}


# ─────────────────────────────────────────────────────────────────────────────
# Client handler (runs in its own thread)
# ─────────────────────────────────────────────────────────────────────────────

def client_handler(conn: socket.socket, addr: tuple, sandbox: Path):
    peer = f"{addr[0]}:{addr[1]}"
    log.info(f"Client connected  ← {peer}")

    with conn:
        try:
            while True:
                try:
                    cmd_code, payload = decode_frame(conn)
                except ConnectionError:
                    log.info(f"Client disconnected ← {peer}")
                    break
                except ValueError as e:
                    log.warning(f"Bad frame from {peer}: {e}")
                    conn.sendall(encode_frame(STATUS_GENERAL_ERR, {"message": str(e)}))
                    break

                cmd_name = CMD_NAMES.get(cmd_code, f"0x{cmd_code:02X}")
                log.info(f"← {peer}  CMD={cmd_name}  payload={payload}")

                handler = DISPATCH.get(cmd_code)
                if handler is None:
                    status, resp = STATUS_INVALID_CMD, {"message": f"Unknown command: {cmd_name}"}
                else:
                    status, resp = handler(sandbox, payload)

                status_name = STATUS_NAMES.get(status, f"0x{status:02X}")
                log.info(f"→ {peer}  STATUS={status_name}  response={resp}")

                conn.sendall(encode_frame(status, resp))

        except Exception as e:
            log.error(f"Unexpected error for {peer}: {e}", exc_info=True)


# ─────────────────────────────────────────────────────────────────────────────
# Server main
# ─────────────────────────────────────────────────────────────────────────────

def start_server(host: str, port: int, sandbox: Path):
    sandbox.mkdir(parents=True, exist_ok=True)
    log.info(f"Sandbox directory : {sandbox.resolve()}")
    log.info(f"Listening on       {host}:{port}")
    log.info("Press Ctrl+C to stop.\n")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((host, port))
        srv.listen(10)

        try:
            while True:
                conn, addr = srv.accept()
                t = threading.Thread(
                    target=client_handler,
                    args=(conn, addr, sandbox),
                    daemon=True,
                )
                t.start()
        except KeyboardInterrupt:
            log.info("Server shutting down.")


# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="File MCP Server")
    parser.add_argument("--host",    default="0.0.0.0",        help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port",    default=9000, type=int,   help="TCP port (default: 9000)")
    parser.add_argument("--sandbox", default="./server_files", help="Allowed root directory")
    args = parser.parse_args()

    start_server(args.host, args.port, Path(args.sandbox))
