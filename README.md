# File MCP — Remote File Handling via Custom Socket Protocol

A minimal **client–server** system that lets a remote client execute
file operations (copy, move, delete, list) on the server's filesystem
through a compact binary-over-TCP protocol called **CFOP v1.0**.

---

## Project Structure

```
file MCP/
├── protocol.py        ← Shared protocol codec (framing, constants)
├── server.py          ← Multi-threaded TCP server
├── client.py          ← Interactive REPL client
├── test_client.py     ← Automated end-to-end test suite
└── server_files/      ← Server sandbox (all operations confined here)
    └── sample.txt     ← Seed file for testing
```

---

## CFOP v1.0 — Custom File Operation Protocol

### Frame Layout (big-endian, 10-byte fixed header)

```
┌────────────┬─────────┬──────────┬─────────────────┬─────────────────┐
│  Magic (4) │ Ver (1) │ Code (1) │ Payload Len (4) │  Payload (JSON) │
└────────────┴─────────┴──────────┴─────────────────┴─────────────────┘
  0xCF0A0001   0x01      cmd/status  uint32 BE          UTF-8 JSON
```

### Command Codes (Client → Server)

| Code | Name   | Required JSON fields   |
|------|--------|------------------------|
| 0x01 | COPY   | `src`, `dst`           |
| 0x02 | MOVE   | `src`, `dst`           |
| 0x03 | DELETE | `path`                 |
| 0x04 | LIST   | `path` (optional, `.`) |
| 0x05 | PING   | *(empty)*              |
| 0x06 | CREATE | `path`, `content`      |
| 0x07 | RENAME | `src`, `dst`           |
| 0x08 | APPEND | `path`, `content` (opt: `position`, `line`) |
| 0x09 | FIND   | `query`                |

### Status Codes (Server → Client)

| Code | Name              | Meaning                       |
|------|-------------------|-------------------------------|
| 0x00 | OK                | Operation succeeded           |
| 0x01 | ERR_NOT_FOUND     | Source/path does not exist    |
| 0x02 | ERR_PERMISSION    | Access denied / traversal blocked |
| 0x03 | ERR_EXISTS        | Destination already exists    |
| 0x04 | ERR_INVALID_CMD   | Unknown command code          |
| 0x05 | ERR_GENERAL       | Other error                   |

---

## Quick Start

### 1 — Terminal A: Start the Server

```powershell
cd "c:\Users\Kisho\OneDrive\Documents\file MCP"
python server.py
```

Optional flags:

```
--host     Bind address       (default: 0.0.0.0)
--port     TCP port           (default: 9000)
--sandbox  Allowed root dir   (default: ./server_files)
```

### 2 — Terminal B: Launch the Interactive Client

```powershell
cd "c:\Users\Kisho\OneDrive\Documents\file MCP"
python client.py
```

#### Client Shell Commands

```
mcp> ping                          # liveness check
mcp> list                          # list sandbox root
mcp> list subdir                   # list a subdirectory
mcp> create newfile.txt Hello!     # create text file
mcp> append newfile.txt --bottom Last!  # append at bottom
mcp> append newfile.txt --top Start!    # insert at line 1
mcp> append newfile.txt --line 2 Mid!   # insert after line 2
mcp> rename newfile.txt cool.txt   # rename item
mcp> find txt                      # search for files
mcp> copy sample.txt backup.txt    # copy a file
mcp> move backup.txt archive/old.txt   # move (creates dirs)
mcp> del archive/old.txt           # delete a file
mcp> del archive                   # delete a directory (recursive)
mcp> help
mcp> exit
```

### 3 — Terminal B (alternative): Run Automated Tests

```powershell
python test_client.py
```

Runs 10 scripted tests:

| # | Test | Expected |
|---|------|----------|
| T01 | PING | OK |
| T02 | LIST root | OK |
| T03 | COPY sample.txt → sample_copy.txt | OK |
| T04 | COPY again (duplicate) | ERR_EXISTS |
| T05 | MOVE sample_copy.txt → moved/sample_moved.txt | OK |
| T06 | LIST moved/ | OK |
| T07 | DELETE moved/sample_moved.txt | OK |
| T08 | DELETE (missing file) | ERR_NOT_FOUND |
| T09 | Path-traversal attempt `../../…` | ERR_NOT_FOUND / ERR_PERMISSION |
| T10 | DELETE moved/ directory | OK |

---

## Security

All paths sent by the client are resolved relative to the server's
`--sandbox` directory. Any path that would escape the sandbox (e.g.,
`../../etc/passwd`) is rejected with `ERR_PERMISSION` — no operation
is ever performed outside the sandbox root.

---

## Extending the Protocol

To add a new command:

1. **`protocol.py`** — assign a new `CMD_*` constant.
2. **`server.py`** — write a `handle_<cmd>` function and add it to `DISPATCH`.
3. **`client.py`** — add a branch in `dispatch()` for the new verb.
