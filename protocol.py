"""
protocol.py — Shared communication protocol definitions
=========================================================
Custom Binary-over-TCP Protocol (CFOP v1.0)
--------------------------------------------
Frame layout (big-endian):
  [4 bytes: magic  0xCF0PA001]
  [1 byte : version            ]
  [1 byte : command/status code]
  [4 bytes: payload length     ]
  [N bytes: payload (JSON)     ]

Commands (client → server):
  0x01  COPY    {src, dst}
  0x02  MOVE    {src, dst}
  0x03  DELETE  {path}
  0x04  LIST    {path}
  0x05  PING    {}
  0x06  CREATE  {path, content}
  0x07  RENAME  {src, dst}
  0x08  APPEND  {path, content, position, line}
  0x09  FIND    {query}

Status codes (server → client):
  0x00  OK
  0x01  ERR_NOT_FOUND
  0x02  ERR_PERMISSION
  0x03  ERR_EXISTS
  0x04  ERR_INVALID_CMD
  0x05  ERR_GENERAL
"""

import json
import struct

# ── Magic & version ──────────────────────────────────────────────────────────
MAGIC   = 0xCF0A0001          # 4-byte protocol magic number
VERSION = 0x01

HEADER_FMT  = "!IB BH"       # magic(4) | version(1) | code(1) | pad(2) – wait, let's keep it simpler
# Actual header: magic(4) + version(1) + code(1) + payload_len(4) = 10 bytes
HEADER_FMT  = "!IBBI"        # big-endian: uint32 magic, uint8 version, uint8 code, uint32 payload_len
HEADER_SIZE = struct.calcsize(HEADER_FMT)   # 10 bytes

# ── Command codes ────────────────────────────────────────────────────────────
CMD_COPY   = 0x01
CMD_MOVE   = 0x02
CMD_DELETE = 0x03
CMD_LIST   = 0x04
CMD_PING   = 0x05
CMD_CREATE = 0x06
CMD_RENAME = 0x07
CMD_APPEND = 0x08
CMD_FIND   = 0x09

CMD_NAMES = {
    CMD_COPY:   "COPY",
    CMD_MOVE:   "MOVE",
    CMD_DELETE: "DELETE",
    CMD_LIST:   "LIST",
    CMD_PING:   "PING",
    CMD_CREATE: "CREATE",
    CMD_RENAME: "RENAME",
    CMD_APPEND: "APPEND",
    CMD_FIND:   "FIND",
}

# ── Status codes ─────────────────────────────────────────────────────────────
STATUS_OK          = 0x00
STATUS_NOT_FOUND   = 0x01
STATUS_PERMISSION  = 0x02
STATUS_EXISTS      = 0x03
STATUS_INVALID_CMD = 0x04
STATUS_GENERAL_ERR = 0x05

STATUS_NAMES = {
    STATUS_OK:          "OK",
    STATUS_NOT_FOUND:   "ERR_NOT_FOUND",
    STATUS_PERMISSION:  "ERR_PERMISSION",
    STATUS_EXISTS:      "ERR_EXISTS",
    STATUS_INVALID_CMD: "ERR_INVALID_CMD",
    STATUS_GENERAL_ERR: "ERR_GENERAL",
}


# ── Framing helpers ──────────────────────────────────────────────────────────

def encode_frame(code: int, payload: dict) -> bytes:
    """Encode a protocol frame ready for transmission."""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    header = struct.pack(HEADER_FMT, MAGIC, VERSION, code, len(body))
    return header + body


def decode_frame(sock) -> tuple[int, dict]:
    """
    Read exactly one frame from *sock*.
    Returns (code, payload_dict).
    Raises ConnectionError on premature close, ValueError on bad magic/version.
    """
    raw_header = _recv_exactly(sock, HEADER_SIZE)
    magic, version, code, payload_len = struct.unpack(HEADER_FMT, raw_header)

    if magic != MAGIC:
        raise ValueError(f"Bad magic: 0x{magic:08X} (expected 0x{MAGIC:08X})")
    if version != VERSION:
        raise ValueError(f"Unsupported version: {version}")

    raw_body = _recv_exactly(sock, payload_len) if payload_len else b"{}"
    payload  = json.loads(raw_body.decode("utf-8"))
    return code, payload


def _recv_exactly(sock, n: int) -> bytes:
    """Receive exactly *n* bytes from *sock* or raise ConnectionError."""
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Connection closed prematurely.")
        buf.extend(chunk)
    return bytes(buf)
