"""PN532 Spotify tags: NDEF parsing, one-shot taps, and opening Music."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from stonepi_display.spotify import uri_kind

from app import music, nfc, routes
from app.nfc import Parser, Pn532, frame_for
from app.remote import remote

PLAY = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
PLAY_URI = "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M"
ALBUM = "https://open.spotify.com/album/4aawyAB9vmqN3uQ7FjRGTy"
ALBUM_URI = "spotify:album:4aawyAB9vmqN3uQ7FjRGTy"
TRACK = "https://open.spotify.com/track/67Hna13dNDkZvBpTXRIaOJ"
UID = bytes.fromhex("04a1b2c3d4e5f6")


def _settle(reader: nfc.Reader) -> None:
    reader._pool.shutdown(wait=True)
    reader._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="nfc-play")


def _uri_tlv(url: str) -> bytes:
    loose = nfc._spotify_loose(url)
    prefix, rest = 0, loose
    for code, pre in enumerate(nfc.URI_PREFIX):
        if pre and loose.startswith(pre):
            prefix, rest = code, loose[len(pre):]
            break
    payload = bytes([prefix]) + rest.encode()
    record = bytes([0xD1, 0x01, len(payload), 0x55]) + payload
    return bytes([0x03, len(record)]) + record + b"\xfe"


class Script:
    def __init__(self, replies):
        self.replies = list(replies)
        self.sent: list[bytes] = []

    def __call__(self, payload: bytes, timeout: float) -> bytes:
        self.sent.append(payload)
        if not self.replies:
            raise nfc.NfcError("no reply")
        item = self.replies.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def _inlist(uid: bytes, sak: int = 0x00) -> bytes:
    return bytes([0xD5, 0x4B, 0x01, 0x01, 0x44, 0x00, sak, len(uid)]) + uid


def _read(chunk: bytes) -> bytes:
    return bytes([0xD5, 0x41, 0x00]) + chunk


def _release() -> bytes:
    return bytes([0xD5, 0x53, 0x00])


def _type2(url: str, uid: bytes = UID, sak: int = 0x00) -> list[bytes]:
    """InList, the page reads read_type2 will ask for, and InRelease."""
    mem = _uri_tlv(url)
    size_units = max(1, (len(mem) + 7) // 8)
    pages = max(4, min(80, (size_units * 8 + 3) // 4))
    nreads = 0
    start = 4
    while start < 4 + pages:
        nreads += 1
        start += 4
    user = mem + b"\x00" * (nreads * 16 - len(mem))
    head = b"\x00" * 12 + bytes([0xE1, 0x10, size_units, 0x00])
    reads = [_read(head)]
    reads.extend(_read(user[i:i + 16]) for i in range(0, len(user), 16))
    return [_inlist(uid, sak), *reads, _release()]


# ── frames and URLs ────────────────────────────────────────────────────────


def test_frames_survive_ack_noise_and_a_bad_checksum():
    body = bytes([0xD5, 0x03, 0x32, 0x01, 0x06, 0x07])
    raw = bytes.fromhex("0000ff00ff00") + frame_for(body)
    assert Parser().feed(b"\x55\x00" + raw) == ["ack", body]
    split = Parser()
    assert split.feed(raw[:4]) == []
    assert split.feed(raw[4:]) == ["ack", body]
    assert Parser().feed(bytes.fromhex("0000ffff0000")) == ["nack"]
    bad = bytearray(frame_for(body))
    bad[7] ^= 0xFF
    assert Parser().feed(bytes(bad) + frame_for(body)) == [body]


def test_only_a_playlist_or_album_link_counts():
    assert nfc.tag_uri(PLAY) == PLAY_URI
    assert nfc.tag_uri("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M") == PLAY_URI
    assert nfc.tag_uri("https://open.spotify.com/intl-da/playlist/37i9dQZF1DXcBWIGoYBM5M?si=abc") == PLAY_URI
    mixed = "HTTPS://Open.Spotify.com/Playlist/37i9dQZF1DXcBWIGoYBM5M"
    assert nfc.tag_uri(mixed) == PLAY_URI
    assert uri_kind(nfc.tag_uri(mixed)) == "playlist"
    assert nfc.tag_uri(ALBUM) == ALBUM_URI
    assert nfc.tag_uri("spotify:album:4aawyAB9vmqN3uQ7FjRGTy") == ALBUM_URI
    assert nfc.tag_uri(TRACK) == ""
    assert nfc.tag_uri("https://open.spotify.com/artist/4Z8W4fKeB5YxbusRsdQVPb") == ""
    assert nfc.tag_uri("spotify:track:67Hna13dNDkZvBpTXRIaOJ") == ""
    assert nfc.tag_uri("hello") == ""
    assert nfc.tag_uri(TRACK, PLAY) == PLAY_URI
    # The id is case-sensitive: folding the host must not fold it.
    folded = nfc.tag_uri("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M")
    assert folded.endswith("37i9dQZF1DXcBWIGoYBM5M")


def test_ndef_uri_text_and_smart_poster():
    assert nfc.tag_uri(*nfc.texts_from_memory(_uri_tlv(PLAY))) == PLAY_URI
    text = "See https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M today"
    payload = bytes([2]) + b"en" + text.encode()
    record = bytes([0xD1, 0x01, len(payload), 0x54]) + payload
    assert nfc.tag_uri(*nfc.ndef_texts(record)) == PLAY_URI
    uri = _uri_tlv(PLAY)[2:]  # the record, without the TLV
    poster = bytes([0xD1, 0x02, len(uri), 0x53, 0x70]) + uri
    assert nfc.tag_uri(*nfc.ndef_texts(poster)) == PLAY_URI
    assert nfc.tag_uri(*nfc.texts_from_memory(_uri_tlv(ALBUM))) == ALBUM_URI
    assert nfc.tag_uri(*nfc.texts_from_memory(_uri_tlv(TRACK))) == ""
    assert nfc.tag_uri(*nfc.ndef_texts(b"")) == ""


# ── a tap ──────────────────────────────────────────────────────────────────


def _reader():
    events: list[dict] = []
    played: list[str] = []
    reader = nfc.Reader()
    reader.emit = events.append
    reader.play = played.append
    return reader, events, played


def test_a_playlist_tap_opens_music_and_plays_once():
    reader, events, played = _reader()
    script = Script(_type2(PLAY))
    reader.poll(Pn532(script))
    _settle(reader)
    assert played == [PLAY_URI]
    assert events[0] == {"open": "music"}
    assert events[-1] == {"done": "nfc", "ok": True}
    # Still on the reader: listed again, released, not played again.
    again = Script([_inlist(UID), _release()])
    reader.poll(Pn532(again))
    _settle(reader)
    assert played == [PLAY_URI]
    assert again.sent[-1][1] == 0x52
    # One miss while it's still there must not start it again.
    reader.poll(Pn532(Script([bytes([0xD5, 0x4B, 0x00])])))
    reader.poll(Pn532(Script([_inlist(UID), _release()])))
    _settle(reader)
    assert played == [PLAY_URI] and reader.holding(UID)
    # Lifted off (several empty polls), then tapped again.
    for _ in range(nfc.EMPTY_BEFORE_FORGET):
        reader.poll(Pn532(Script([bytes([0xD5, 0x4B, 0x00])])))
    assert not reader.holding(UID)
    reader.poll(Pn532(Script(_type2(PLAY))))
    _settle(reader)
    assert played == [PLAY_URI, PLAY_URI]


def test_other_tags_are_silent():
    reader, events, played = _reader()
    reader.poll(Pn532(Script(_type2(TRACK))))
    _settle(reader)
    assert played == [] and events == []
    assert reader.holding(UID)
    assert reader.accept(UID, [PLAY]) == ""  # still sitting there
    assert reader.accept(b"\x11\x22", ["spotify:track:67Hna13dNDkZvBpTXRIaOJ"]) == ""
    assert events == [] and played == []


def test_a_failed_read_is_retried_then_ignored():
    reader, _events, played = _reader()
    for _ in range(nfc.READ_FAILS):
        reader.poll(Pn532(Script([_inlist(UID), nfc.NfcError("card"), _release()])))
    assert reader.holding(UID) and played == []
    reader.poll(Pn532(Script([_inlist(UID), _release()])))
    assert played == []


def test_classic_ndef_key_plays():
    reader, events, played = _reader()
    uid = bytes.fromhex("11223344")
    mem = _uri_tlv("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M")
    assert len(mem) <= 48
    block = mem + b"\x00" * (16 - len(mem) % 16)
    replies = [_inlist(uid, 0x08), _read(b""), _read(block[:16]), _read(block[16:32]), _read(block[32:48])]
    replies.append(bytes([0xD5, 0x41, 0x14]))  # sector 2: not NDEF, auth fails, stop there
    replies.append(_release())
    script = Script(replies)
    reader.poll(Pn532(script))
    _settle(reader)
    assert played == [PLAY_URI] and events[0] == {"open": "music"}
    assert script.sent[1][3] == 0x60  # auth A on the first data sector


def test_an_album_tap_plays_the_album():
    reader, events, played = _reader()
    reader.poll(Pn532(Script(_type2(ALBUM))))
    _settle(reader)
    assert played == [ALBUM_URI] and events[0] == {"open": "music"}


def test_tags_follow_open_music_in_the_config(monkeypatch):
    reader, events, played = _reader()
    reader.allowed = lambda: False
    assert reader.accept(UID, [PLAY]) == ""
    _settle(reader)
    assert events == [] and played == []
    cfg = {"allowed_actions": ["home", "open:music"]}
    monkeypatch.setattr(routes, "_remote_config", lambda: cfg)
    assert routes.nfc_allowed() is True
    cfg["allowed_actions"] = ["home"]
    assert routes.nfc_allowed() is False
    monkeypatch.setattr(routes, "_remote_config", lambda: None)
    assert routes.nfc_allowed() is False
    assert nfc.reader.allowed == routes.nfc_allowed


def test_a_port_that_is_not_a_pn532_is_probed_once_per_plug(monkeypatch):
    reader, _events, _played = _reader()
    probed: list[str] = []
    ident = {"v": (11, 1)}
    monkeypatch.setattr(nfc, "candidate_ports", lambda: ["/dev/ttyUSB0"])
    monkeypatch.setattr(nfc, "_node_identity", lambda path: ident["v"])
    monkeypatch.setattr(reader, "_probe", lambda path: probed.append(path))
    reader._claim()
    reader._claim()
    assert probed == ["/dev/ttyUSB0"]  # an ESP32 on that port isn't reset every 3 s
    ident["v"] = (12, 1)  # unplugged and back
    reader._claim()
    assert probed == ["/dev/ttyUSB0", "/dev/ttyUSB0"]


def test_play_failure_still_opened_music_and_says_why():
    reader, events, _played = _reader()

    def fail(_uri: str) -> None:
        raise music.MusicError("no_device", "Nothing is playing. Pick a speaker under Speakers first.")

    reader.play = fail
    assert reader.accept(UID, [PLAY]) == PLAY_URI
    _settle(reader)
    assert events[0] == {"open": "music"}
    assert events[1]["ok"] is False and "speaker" in events[1]["message"]


def test_panel_off_refuses_and_the_reader_is_wired(monkeypatch):
    assert nfc.reader.play == routes.nfc_play
    assert nfc.reader.emit == remote.push
    monkeypatch.setattr(routes, "_remote_config", lambda: None)
    with pytest.raises(music.MusicError):
        routes.nfc_play(PLAY_URI)


def test_panel_js_opens_spotify_from_the_tag(monkeypatch):
    played: list[tuple[str, dict]] = []
    monkeypatch.setattr(music.player, "play_context", lambda uri, cfg: played.append((uri, cfg)))
    monkeypatch.setattr(routes, "_remote_config", lambda: {"music": {"default_device": {"id": "dev", "name": "Living"}}})
    routes.nfc_play(PLAY_URI)
    assert played and played[0][0] == PLAY_URI
    js = (Path(routes.__file__).parent / "static" / "js" / "panel.js").read_text(encoding="utf-8")
    assert "function openMusic()" in js
    assert 'ev.open === "music"' in js
    assert 'ev.done === "nfc"' in js
    assert 'function openMusic() {\n    if (!allowed("open:music")) return;' in js


def test_a_board_unplugged_mid_probe_does_not_end_the_reader():
    reader = nfc.Reader()
    calls = []

    def claim():
        calls.append(1)
        if len(calls) > 1:
            reader._stop.set()
            return None
        raise RuntimeError("termios.error: (5, 'Input/output error')")

    reader._claim = claim
    real, nfc.RESCAN_S = nfc.RESCAN_S, 0
    try:
        reader._run()
    finally:
        nfc.RESCAN_S = real
    assert len(calls) == 2
