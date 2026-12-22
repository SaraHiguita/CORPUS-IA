"""Encrypted, streamed backup container. Nothing is ever written to disk in plaintext.

Outer layer (``.cbk`` file)::

    header  = MAGIC(8) || key_fingerprint(8) || nonce_prefix(8) || chunk_size(4, BE)
    chunk_i = length(4, BE) || AES-256-GCM(plaintext_i)
              nonce = nonce_prefix || i (4, BE)
              AAD   = header || i (4, BE) || final (1)

Every chunk is authenticated together with its position and with the header, so reordering,
dropping, duplicating or editing chunks fails. The last chunk carries ``final = 1``: a file cut
short (no final chunk) or with bytes after it is rejected.

Inner layer (the decrypted stream) is a sequence of records::

    'F' name_len(2, BE) name(utf-8)   start of an entry
    'D' len(4, BE) zlib(block)        data block of the current entry (<= 1 MiB before compression)
    'E' sha256(32)                    end of the entry; digest of its plaintext
    'Z'                               end of the archive
"""

from __future__ import annotations

import hashlib
import os
import struct
import zlib
from collections.abc import Iterator
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"CRPBAK01"
CHUNK = 1 << 20
MAX_NAME = 512
_MAX_CHUNK_CT = CHUNK + 16


class ContainerError(Exception):
    """The container is malformed, truncated, tampered with or encrypted with another key."""


def fingerprint(key: bytes) -> str:
    return hashlib.sha256(b"corpus-backup-key-fingerprint" + key).hexdigest()[:16]


class EncryptedWriter:
    def __init__(self, out: BinaryIO, key: bytes, chunk_size: int = CHUNK):
        self._out, self._aes, self._size = out, AESGCM(key), chunk_size
        self._header = MAGIC + bytes.fromhex(fingerprint(key)) + os.urandom(8) + struct.pack(">I", chunk_size)
        self._buf = bytearray()
        self._counter = 0
        self._closed = False
        out.write(self._header)

    def write(self, data: bytes) -> None:
        self._buf += data
        while len(self._buf) >= self._size:
            self._emit(bytes(self._buf[:self._size]), final=False)
            del self._buf[:self._size]

    def close(self) -> None:
        if not self._closed:
            self._emit(bytes(self._buf), final=True)
            self._buf.clear()
            self._closed = True

    def _emit(self, plain: bytes, final: bool) -> None:
        if self._counter >= 0xFFFFFFFF:
            raise ContainerError("container too large")
        ctr = struct.pack(">I", self._counter)
        ct = self._aes.encrypt(self._header[16:24] + ctr, plain, self._header + ctr + (b"\x01" if final else b"\x00"))
        self._out.write(struct.pack(">I", len(ct)) + ct)
        self._counter += 1


def _read_exact(f: BinaryIO, n: int) -> bytes:
    data = f.read(n)
    if len(data) != n:
        raise ContainerError("truncated container")
    return data


def read_header(f: BinaryIO) -> tuple[bytes, str]:
    header = _read_exact(f, 28)
    if header[:8] != MAGIC:
        raise ContainerError("not a CORPUS AI backup")
    return header, header[8:16].hex()


def decrypt_stream(f: BinaryIO, key: bytes) -> Iterator[bytes]:
    header, fp = read_header(f)
    if fp != fingerprint(key):
        raise ContainerError("backup encrypted with a different key")
    aes = AESGCM(key)
    counter = 0
    while True:
        raw_len = f.read(4)
        if len(raw_len) != 4:
            raise ContainerError("truncated container (no final chunk)")
        (n,) = struct.unpack(">I", raw_len)
        if n < 16 or n > _MAX_CHUNK_CT:
            raise ContainerError("invalid chunk length")
        ct = _read_exact(f, n)
        ctr = struct.pack(">I", counter)
        plain = None
        for final in (b"\x00", b"\x01"):
            try:
                plain = aes.decrypt(header[16:24] + ctr, ct, header + ctr + final)
            except InvalidTag:   # wrong final-flag guess or tampering: decided after both tries
                continue
            break
        if plain is None:
            raise ContainerError("chunk authentication failed")
        yield plain
        counter += 1
        if final == b"\x01":
            if f.read(1):
                raise ContainerError("data after the final chunk")
            return


class ArchiveWriter:
    """Writes named entries into an encrypted container."""

    def __init__(self, out: BinaryIO, key: bytes):
        self._w = EncryptedWriter(out, key)

    def add(self, name: str, blocks: Iterator[bytes]) -> tuple[int, str]:
        """Adds an entry from an iterator of byte blocks. Returns (plaintext size, sha256 hex)."""
        raw = name.encode("utf-8")
        if not raw or len(raw) > MAX_NAME:
            raise ContainerError("invalid entry name")
        self._w.write(b"F" + struct.pack(">H", len(raw)) + raw)
        h, size = hashlib.sha256(), 0
        for block in blocks:
            for i in range(0, len(block), CHUNK):
                part = block[i:i + CHUNK]
                h.update(part)
                size += len(part)
                comp = zlib.compress(part, 6)
                self._w.write(b"D" + struct.pack(">I", len(comp)) + comp)
        digest = h.digest()
        self._w.write(b"E" + digest)
        return size, digest.hex()

    def close(self) -> None:
        self._w.write(b"Z")
        self._w.close()


class _Plain:
    """Byte reader over the decrypted chunk stream."""

    def __init__(self, chunks: Iterator[bytes]):
        self._chunks, self._buf = chunks, bytearray()

    def read(self, n: int) -> bytes:
        while len(self._buf) < n:
            try:
                self._buf += next(self._chunks)
            except StopIteration:
                raise ContainerError("truncated archive") from None
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def at_end(self) -> bool:
        if self._buf:
            return False
        for c in self._chunks:
            if c:
                self._buf += c
                return False
        return True


class Entry:
    def __init__(self, name: str, plain: _Plain):
        self.name, self._p, self._done = name, plain, False
        self.size, self.sha256 = 0, ""

    def blocks(self) -> Iterator[bytes]:
        """Yields the entry's plaintext. The digest is checked when the entry ends."""
        if self._done:
            return
        h = hashlib.sha256()
        while True:
            tag = self._p.read(1)
            if tag == b"D":
                (n,) = struct.unpack(">I", self._p.read(4))
                if n > CHUNK + 1024:
                    raise ContainerError("invalid data block")
                try:
                    d = zlib.decompressobj()
                    block = d.decompress(self._p.read(n), CHUNK + 1)
                except zlib.error as exc:
                    raise ContainerError("corrupt data block") from exc
                if len(block) > CHUNK or d.unconsumed_tail or not d.eof:
                    raise ContainerError("invalid data block")
                h.update(block)
                self.size += len(block)
                yield block
            elif tag == b"E":
                digest = self._p.read(32)
                if digest != h.digest():
                    raise ContainerError(f"digest mismatch in {self.name}")
                self.sha256, self._done = digest.hex(), True
                return
            else:
                raise ContainerError("invalid record")

    def read_all(self, limit: int) -> bytes:
        out = bytearray()
        for b in self.blocks():
            out += b
            if len(out) > limit:
                raise ContainerError(f"entry {self.name} too large")
        return bytes(out)

    def drain(self) -> None:
        for _ in self.blocks():
            pass


def entries(f: BinaryIO, key: bytes) -> Iterator[Entry]:
    """Iterates the entries of a container. Each entry must be consumed (or drained) before the next."""
    p = _Plain(decrypt_stream(f, key))
    while True:
        tag = p.read(1)
        if tag == b"Z":
            if not p.at_end():
                raise ContainerError("data after the end of the archive")
            return
        if tag != b"F":
            raise ContainerError("invalid record")
        (n,) = struct.unpack(">H", p.read(2))
        if not n or n > MAX_NAME:
            raise ContainerError("invalid entry name")
        try:
            name = p.read(n).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ContainerError("invalid entry name") from exc
        e = Entry(name, p)
        yield e
        e.drain()
