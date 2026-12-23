"""USB NFC reader (PN532 clone): a Spotify playlist or album tag opens Music and starts playing.

The cheap PN532 boards enumerate as a USB serial port (CH340, CP210x, FTDI, and similar)
with the mode switch on UART / HSU. This talks the PN532 frame protocol in plain Python
(no libnfc, nothing to compile on the Pi) and reads the NDEF message off a Type 2 tag
(NTAG / Ultralight, what a Spotify sticker is) or an NDEF MIFARE Classic card.

Only a Spotify **playlist** or **album** does anything (``TAG_KINDS``). A track, artist, empty
tag or any other chip is ignored: no toast, no navigation. Nor does any tag when the config
doesn't allow Open Music. The same tag left sitting on the reader plays once.

Linux only. On run-dev (Windows) the thread never starts; tests call ``accept`` and ``poll``.
``CARTHING_NFC=0`` switches it off. ``CARTHING_NFC_PORT=/dev/ttyUSB0`` pins the port.
"""

from __future__ import annotations

import errno
import logging
import os
import select
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from stonepi_display.spotify import normalize_uri, uri_kind

logger = logging.getLogger("carthing.nfc")

# USB-serial chips on the usual PN532 clones. The service probes GetFirmwareVersion
# and only keeps a port that answers as a PN532 (IC 0x32), so a stray dongle is let go.
TTY_VENDORS = {
    v.strip().lower()
    for v in os.environ.get("CARTHING_NFC_VENDORS", "1a86,10c4,0403,067b,0483").split(",")
    if v.strip()
}
RESCAN_S = 3.0
POLL_PAUSE_S = 0.25
READ_FAILS = 4  # then ignore that chip until it leaves, so a bad card doesn't spin
# One empty poll is not "the tag left": InList sometimes misses a card that's still there,
# and treating that as a lift would start it again.
EMPTY_BEFORE_FORGET = 3
BAUDS = (115200, 9600)  # Elechouse HSU default, then the slower clones

WAKE = bytes([0x55, 0x55, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
PN532_IC = 0x32
CLASSIC_SAK = {0x08, 0x09, 0x18, 0x28, 0x38}
# NFC Forum key A for NDEF data sectors. Only one: a failed authentication halts the card,
# so a second key on the same sector would fail without re-selecting it.
CLASSIC_NDEF_KEY = bytes.fromhex("D3F7D3F7D3F7")

# NFC Forum URI record identifier codes. Index is the first payload byte.
URI_PREFIX = (
    "",
    "http://www.",
    "https://www.",
    "http://",
    "https://",
    "tel:",
    "mailto:",
    "ftp://anonymous:anonymous@",
    "ftp://ftp.",
    "ftps://",
    "sftp://",
    "smb://",
    "nfs://",
    "ftp://",
    "dav://",
    "news:",
    "telnet://",
    "imap:",
    "rtsp://",
    "urn:",
    "pop:",
    "sip:",
    "sips:",
    "tftp:",
    "btspp://",
    "btl2cap://",
    "btgoep://",
    "tcpobex://",
    "irdaobex://",
    "file://",
    "urn:epc:id:",
    "urn:epc:tag:",
    "urn:epc:pat:",
    "urn:epc:raw:",
    "urn:epc:",
    "urn:nfc:",
)


class NfcError(Exception):
    """The reader or the tag didn't answer. The loop drops the port or retries the tag."""


def frame_for(data: bytes) -> bytes:
    """One host frame: preamble, length, the TFI+command bytes, checksum, postamble."""
    length = len(data)
    if length > 250:
        raise NfcError("frame too long")
    checksum = (-sum(data)) & 0xFF
    return bytes([0x00, 0x00, 0xFF, length, (-length) & 0xFF]) + data + bytes([checksum, 0x00])


class Parser:
    """Pulls ACK / NACK / error / data frames out of a byte stream. Bad checksums resync."""

    def __init__(self) -> None:
        self.buf = bytearray()

    def feed(self, data: bytes) -> list[Any]:
        self.buf += data
        out: list[Any] = []
        while True:
            item = self._one()
            if item is None:
                break
            out.append(item)
        return out

    def _one(self) -> Any:
        buf = self.buf
        start = buf.find(b"\x00\x00\xff")
        if start < 0:
            if len(buf) > 2:
                del buf[:-2]
            return None
        if start:
            del buf[:start]
        if len(buf) < 6:
            return None
        # ACK is 00 00 FF 00 FF 00. NACK is 00 00 FF FF 00 00 (not an extended-length frame).
        if buf[3] == 0x00 and buf[4] == 0xFF:
            del buf[:6]
            return "ack"
        if buf[3] == 0xFF and buf[4] == 0x00 and buf[5] == 0x00:
            del buf[:6]
            return "nack"
        if buf[3] == 0xFF:
            if len(buf) < 8:
                return None
            length = (buf[4] << 8) | buf[5]
            if ((buf[4] + buf[5] + buf[6]) & 0xFF) != 0 or length == 0 or length > 512:
                del buf[:3]
                return self._one()
            header = 7
        else:
            length = buf[3]
            if ((length + buf[4]) & 0xFF) != 0:
                del buf[:3]
                return self._one()
            header = 5
        total = header + length + 2
        if len(buf) < total:
            return None
        body = bytes(buf[header:header + length])
        if ((sum(body) + buf[header + length]) & 0xFF) != 0:
            del buf[:3]
            return self._one()
        del buf[:total]
        if body == b"\x7f":
            return "err"
        return body


def _spotify_loose(raw: str) -> str:
    """Fold the scheme, host and kind. The 22-character id stays as written (it is case-sensitive)."""
    text = raw.strip().replace("spotify://", "spotify:")
    folded = text.lower()
    if folded.startswith("spotify:"):
        parts = text.split(":")
        if len(parts) >= 3:
            return f"spotify:{parts[1].lower()}:{parts[2]}"
        return folded
    marker = "open.spotify.com"
    at = folded.find(marker)
    if at < 0:
        return text
    pieces = []
    for piece in text[at + len(marker):].split("/"):
        base = piece.split("?", 1)[0]
        pieces.append(piece if len(base) == 22 and base.isalnum() else piece.lower())
    return text[:at].lower() + marker + "/".join(pieces)


TAG_KINDS = ("playlist", "album")


def tag_uri(*chunks: str) -> str:
    """The first Spotify playlist or album in these strings, or "" for anything else."""
    import re

    finder = re.compile(
        r"https?://open\.spotify\.com/[^\s\"'<>]+|spotify:(?:playlist|album|artist|show|track|episode):[A-Za-z0-9]{22}",
        re.I,
    )
    for chunk in chunks:
        text = str(chunk or "")
        candidates = [text.strip()]
        candidates.extend(match.group(0).rstrip(").,]>\"'") for match in finder.finditer(text))
        for raw in candidates:
            uri = normalize_uri(_spotify_loose(raw))
            if uri_kind(uri) in TAG_KINDS:
                return uri
    return ""


def ndef_message(mem: bytes) -> bytes:
    """The NDEF message inside a Type 2 user-memory image (TLV), or b""."""
    i = 0
    while i < len(mem):
        kind = mem[i]
        if kind == 0x00:
            i += 1
            continue
        if kind == 0xFE or i + 1 >= len(mem):
            break
        length = mem[i + 1]
        i += 2
        if length == 0xFF:
            if i + 2 > len(mem):
                break
            length = (mem[i] << 8) | mem[i + 1]
            i += 2
        if i + length > len(mem):
            break
        if kind == 0x03:
            return bytes(mem[i:i + length])
        i += length
    return b""


def ndef_texts(message: bytes) -> list[str]:
    """URI and text records. A Smart Poster is walked the same way."""
    out: list[str] = []
    i = 0
    while i + 3 <= len(message):
        header = message[i]
        i += 1
        type_len = message[i]
        i += 1
        if header & 0x10:
            payload_len = message[i]
            i += 1
        else:
            if i + 4 > len(message):
                break
            payload_len = int.from_bytes(message[i:i + 4], "big")
            i += 4
        id_len = 0
        if header & 0x08:
            if i >= len(message):
                break
            id_len = message[i]
            i += 1
        if i + type_len + id_len + payload_len > len(message):
            break
        kind = bytes(message[i:i + type_len])
        i += type_len + id_len
        payload = bytes(message[i:i + payload_len])
        i += payload_len
        tnf = header & 0x07
        if tnf == 0x01 and kind == b"U" and payload:
            prefix = URI_PREFIX[payload[0]] if payload[0] < len(URI_PREFIX) else ""
            out.append(prefix + payload[1:].decode("utf-8", "replace"))
        elif tnf == 0x01 and kind == b"T" and payload:
            lang = payload[0] & 0x3F
            out.append(payload[1 + lang:].decode("utf-16" if payload[0] & 0x80 else "utf-8", "replace"))
        elif tnf == 0x01 and kind == b"Sp":
            out.extend(ndef_texts(payload))
        elif tnf == 0x03 and kind:
            out.append(kind.decode("utf-8", "replace"))
        if header & 0x40:
            break
    return out


def texts_from_memory(mem: bytes) -> list[str]:
    """NDEF records, plus the raw bytes so a URL written straight onto the tag still counts."""
    texts = ndef_texts(ndef_message(mem)) if mem else []
    if mem:
        texts.append(mem.decode("latin1", "ignore"))
    return texts


class Pn532:
    """The few commands the reader needs. ``transact`` sends a host frame body and returns the reply body."""

    def __init__(self, transact: Callable[[bytes, float], bytes]):
        self._tx = transact

    def command(self, code: int, params: bytes = b"", timeout: float = 0.8) -> bytes:
        body = self._tx(bytes([0xD4, code]) + params, timeout)
        if len(body) < 2 or body[0] != 0xD5 or body[1] != ((code + 1) & 0xFF):
            raise NfcError("bad reply")
        return body[2:]

    def is_pn532(self) -> bool:
        try:
            data = self.command(0x02, timeout=0.4)
        except NfcError:
            return False
        return bool(data) and data[0] == PN532_IC

    def setup(self) -> None:
        try:
            self.command(0x14, bytes([0x01, 0x14, 0x01]), timeout=0.4)  # normal SAM, IRQ on
        except NfcError:
            self.command(0x14, bytes([0x01, 0x00, 0x00]), timeout=0.4)
        try:
            # One passive-activation retry so an empty field returns quickly.
            self.command(0x32, bytes([0x05, 0xFF, 0x01, 0x01]), timeout=0.4)
        except NfcError:
            # Without it an empty field never answers InList, so every poll would time out.
            logger.warning("NFC reader: couldn't set the poll retries; polls may time out")

    def list_tag(self) -> dict[str, Any] | None:
        """One ISO14443A tag, or None when the field is empty."""
        data = self.command(0x4A, bytes([0x01, 0x00]), timeout=1.5)
        if not data or data[0] == 0 or len(data) < 6:
            return None
        id_len = data[5]
        if id_len <= 0 or len(data) < 6 + id_len:
            return None
        return {"tg": data[1], "sak": data[4], "uid": bytes(data[6:6 + id_len])}

    def exchange(self, tg: int, payload: bytes) -> bytes:
        data = self.command(0x40, bytes([tg]) + payload, timeout=0.6)
        if not data or data[0] != 0x00:
            raise NfcError("card")
        return data[1:]

    def release(self, tg: int) -> None:
        try:
            self.command(0x52, bytes([tg]), timeout=0.3)
        except NfcError:
            pass


def read_type2(pn: Pn532, tag: dict[str, Any]) -> bytes:
    """User memory of an NTAG / Ultralight, starting at page 4."""
    head = pn.exchange(tag["tg"], bytes([0x30, 0x00]))
    if len(head) < 16:
        raise NfcError("short")
    cc = head[12:16]
    pages = 16
    if cc[0] == 0xE1 and cc[2]:
        pages = max(4, min(80, (int(cc[2]) * 8 + 3) // 4))
    parts: list[bytes] = []
    start = 4
    while start < 4 + pages:
        chunk = pn.exchange(tag["tg"], bytes([0x30, start & 0xFF]))
        if len(chunk) < 16:
            raise NfcError("short")
        parts.append(chunk[:16])
        start += 4
    return b"".join(parts)


def read_classic(pn: Pn532, tag: dict[str, Any]) -> bytes | None:
    """NDEF sectors of a MIFARE Classic card. None when the NDEF key doesn't open sector 1."""
    uid = bytes(tag["uid"][:4])
    if len(uid) < 4:
        return None
    chunks: list[bytes] = []
    for sector in range(1, 16):
        block = sector * 4
        try:
            pn.exchange(tag["tg"], bytes([0x60, block]) + CLASSIC_NDEF_KEY + uid)
        except NfcError:
            break
        for offset in range(3):
            try:
                chunks.append(pn.exchange(tag["tg"], bytes([0x30, block + offset]))[:16])
            except NfcError:
                break
    return b"".join(chunks) if chunks else None


def read_memory(pn: Pn532, tag: dict[str, Any]) -> bytes | None:
    if tag["sak"] in CLASSIC_SAK:
        return read_classic(pn, tag)
    return read_type2(pn, tag)


def candidate_ports() -> list[str]:
    pinned = os.environ.get("CARTHING_NFC_PORT", "").strip()
    if pinned:
        return [pinned]
    root = Path("/sys/class/tty")
    found: list[str] = []
    for pattern in ("ttyUSB*", "ttyACM*"):
        try:
            entries = sorted(root.glob(pattern))
        except OSError:
            entries = []
        for entry in entries:
            if _vendor(entry) in TTY_VENDORS:
                found.append("/dev/" + entry.name)
    return found


def _vendor(tty: Path) -> str:
    try:
        device = (tty / "device").resolve()
    except OSError:
        return ""
    for parent in (device, *device.parents):
        vid = parent / "idVendor"
        try:
            if vid.is_file():
                return vid.read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
    return ""


def _node_identity(path: str) -> tuple[int, int] | None:
    """(inode, device number) of a /dev node: both change when the board is unplugged and back."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_ino, st.st_rdev


def open_serial(path: str, baud: int) -> int:
    """A non-blocking 8N1 fd, or raises ``NfcError`` (permission is named so the log is useful)."""
    import termios

    try:
        fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EPERM):
            raise NfcError(f"can't read {path} (is stonepi-carthing in the dialout group?)") from exc
        raise NfcError(f"can't open {path}: {exc.strerror}") from exc
    try:
        _raw_mode(fd, baud)
    except (termios.error, OSError) as exc:  # unplugged between the open and here
        os.close(fd)
        raise NfcError(f"can't set up {path}: {exc}") from exc
    return fd


def _raw_mode(fd: int, baud: int) -> None:
    import termios

    speed = termios.B115200 if baud == 115200 else termios.B9600
    attr = termios.tcgetattr(fd)
    attr[0] = 0
    attr[1] = 0
    attr[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attr[3] = 0
    attr[4] = speed
    attr[5] = speed
    attr[6][termios.VMIN] = 0
    attr[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attr)
    termios.tcflush(fd, termios.TCIOFLUSH)


class SerialLink:
    """One open PN532. ``transact`` is what ``Pn532`` calls."""

    def __init__(self, fd: int, path: str):
        self.fd = fd
        self.path = path
        self.parser = Parser()
        self.pn = Pn532(self.transact)

    def transact(self, payload: bytes, timeout: float) -> bytes:
        # A reply that arrived after the last command timed out would be read as this one's.
        self.parser = Parser()
        try:
            import termios

            termios.tcflush(self.fd, termios.TCIFLUSH)
        except Exception:  # noqa: BLE001 - termios.error isn't an OSError; a dead port fails the write below
            pass
        try:
            os.write(self.fd, WAKE + frame_for(payload))
        except OSError as exc:
            raise NfcError(exc.strerror or "write") from exc
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            wait = max(0.0, min(0.05, deadline - time.monotonic()))
            try:
                ready, _, _ = select.select([self.fd], [], [], wait)
            except OSError as exc:
                raise NfcError(exc.strerror or "select") from exc
            if not ready:
                continue
            try:
                chunk = os.read(self.fd, 512)
            except BlockingIOError:
                continue
            except OSError as exc:
                raise NfcError(exc.strerror or "read") from exc
            if not chunk:
                raise NfcError("closed")
            for item in self.parser.feed(chunk):
                if item == "ack":
                    continue
                if item in ("nack", "err"):
                    raise NfcError(str(item))
                if isinstance(item, bytes):
                    return item
        raise NfcError("timeout")

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass


class Reader:
    """Poll thread plus the "this chip is still here" memory. One per process (``reader``)."""

    def __init__(self) -> None:
        self.play: Callable[[str], None] = lambda _uri: None
        self.emit: Callable[[dict[str, Any]], None] = lambda _event: None
        # Set by routes: is the panel on, and does its config allow Open Music?
        self.allowed: Callable[[], bool] = lambda: True
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._seen: set[str] = set()
        self._fails: dict[str, int] = {}
        self._empty = 0
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nfc-play")
        self._missing_logged = False
        self._warned: set[str] = set()
        # Ports that didn't answer as a PN532, by device node identity. Opening a serial port
        # toggles DTR, which resets an ESP32 / Arduino board, so each plug-in is probed once.
        self._rejected: dict[str, tuple[int, int]] = {}

    def start(self) -> None:
        if not sys.platform.startswith("linux") or os.environ.get("CARTHING_NFC", "1") == "0":
            logger.info("NFC reader off (not Linux, or CARTHING_NFC=0)")
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="carthing-nfc", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def holding(self, uid: bytes) -> bool:
        with self._lock:
            return uid.hex() in self._seen

    def forget(self) -> None:
        with self._lock:
            self._seen.clear()
            self._fails.clear()

    def accept(self, uid: bytes, texts: list[str]) -> str:
        """A tag we managed to read. Plays a playlist or album once; anything else is silent. Returns the uri or ""."""
        key = uid.hex()
        with self._lock:
            if key in self._seen:
                return ""
            self._seen.add(key)
            self._fails.pop(key, None)
        uri = tag_uri(*texts)
        if not uri:
            logger.debug("nfc tag %s is not a Spotify playlist or album", key)
            return ""
        if not self.allowed():
            logger.info("nfc %s ignored: Open Music isn't allowed on this panel", uri)
            return ""
        logger.info("nfc %s", uri)
        self.emit({"open": "music"})
        self._pool.submit(self._play, uri)
        return uri

    def note_failure(self, uid: bytes) -> None:
        key = uid.hex()
        with self._lock:
            count = self._fails.get(key, 0) + 1
            self._fails[key] = count
            if count >= READ_FAILS:
                self._seen.add(key)

    def _play(self, uri: str) -> None:
        try:
            self.play(uri)
        except Exception as exc:  # noqa: BLE001 - a failed command must not kill the worker
            logger.warning("nfc play failed: %s", exc)
            message = str(exc) or "That didn't work."
            self.emit({"done": "nfc", "ok": False, "message": message})
        else:
            self.emit({"done": "nfc", "ok": True})

    def poll(self, pn: Pn532) -> None:
        """One pass: a few empty polls forget the last tag; a new one is read and acted on."""
        tag = pn.list_tag()
        if tag is None:
            self._empty += 1
            if self._empty >= EMPTY_BEFORE_FORGET:
                self.forget()
            return
        self._empty = 0
        uid = tag["uid"]
        if self.holding(uid):
            pn.release(tag["tg"])
            return
        try:
            mem = read_memory(pn, tag)
        except NfcError:
            logger.debug("nfc read failed for %s", uid.hex())
            self.note_failure(uid)
            return
        finally:
            pn.release(tag["tg"])
        if mem is None:
            self.note_failure(uid)
            return
        self.accept(uid, texts_from_memory(mem))

    def _claim(self) -> SerialLink | None:
        ports = candidate_ports()
        if not ports:
            if not self._missing_logged:
                logger.info("NFC reader: no USB serial port yet")
                self._missing_logged = True
            return None
        self._rejected = {p: ident for p, ident in self._rejected.items() if p in ports}
        for path in ports:
            ident = _node_identity(path)
            if ident is not None and self._rejected.get(path) == ident:
                continue
            link = self._probe(path)
            if link is not None:
                self._rejected.pop(path, None)
                self._missing_logged = False
                logger.info("NFC reader: PN532 on %s", path)
                return link
            if ident is not None:
                self._rejected[path] = ident
        if not self._missing_logged:
            logger.info("NFC reader: USB serial port is not a PN532 yet")
            self._missing_logged = True
        return None

    def _probe(self, path: str) -> SerialLink | None:
        for baud in BAUDS:
            try:
                fd = open_serial(path, baud)
            except NfcError as exc:
                if path not in self._warned:
                    logger.warning("NFC reader: %s", exc)
                    self._warned.add(path)
                return None
            link = SerialLink(fd, path)
            try:
                if link.pn.is_pn532():
                    link.pn.setup()
                    return link
            except NfcError:
                pass
            link.close()
        return None

    def _run(self) -> None:
        link: SerialLink | None = None
        next_scan = 0.0
        try:
            while not self._stop.is_set():
                if link is None:
                    now = time.monotonic()
                    if now < next_scan:
                        self._stop.wait(0.4)
                        continue
                    next_scan = now + RESCAN_S
                    try:
                        link = self._claim()
                    except Exception:  # noqa: BLE001 - a board unplugged mid-probe must not end the thread
                        logger.exception("NFC reader: couldn't probe the port, trying again")
                    if link is None:
                        continue
                try:
                    self.poll(link.pn)
                except NfcError as exc:
                    logger.info("NFC reader dropped (%s)", exc)
                    link.close()
                    link = None
                    continue
                except Exception:  # noqa: BLE001 - a strange tag must not end the reader thread
                    logger.exception("NFC reader: unexpected error, reopening")
                    link.close()
                    link = None
                    continue
                self._stop.wait(POLL_PAUSE_S)
        finally:
            if link is not None:
                link.close()


reader = Reader()
