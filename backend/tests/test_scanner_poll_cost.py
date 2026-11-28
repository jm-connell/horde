"""The periodic folder scan: one library lookup per pass, unplayable files remembered."""

import os
from pathlib import Path

from query_counter import count_queries
from sqlmodel import Session, select

from app.context import current
from app.models import Video
from app.services import scanner


def _write_media(path: Path, size: int = 256) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00" * size)


def _stub_ingest(monkeypatch, *, playable: bool = True) -> list[Path]:
    probed: list[Path] = []

    def probe(path: Path) -> bool:
        probed.append(path)
        return playable

    monkeypatch.setattr(scanner, "probe_is_playable", probe)
    monkeypatch.setattr(scanner, "probe_duration", lambda _p: 12.0)
    monkeypatch.setattr(scanner, "probe_dimensions", lambda _p: (1280, 720))
    monkeypatch.setattr(scanner, "probe_frame_rate", lambda _p: 30.0)
    monkeypatch.setattr(scanner, "grab_frame", lambda *_a, **_k: False)
    monkeypatch.setattr(scanner, "_is_stable", lambda _p: True)
    monkeypatch.setattr(
        "app.services.sprites.enqueue_sprite_generation", lambda *a, **k: None
    )
    return probed


def _selects_in_one_pass(init_db, known: int, add_video) -> int:
    for n in range(known):
        add_video(
            title=f"Known {n}",
            channel="Pets",
            needs_review=n % 2 == 0,
            file_path=f"Pets/known-{n}.mp4",
            write_file=True,
        )
    with count_queries(init_db["engine"]) as statements:
        assert scanner.scan_once() == (0, 0)
    return sum(1 for s in statements if s.lstrip().upper().startswith("SELECT"))


def test_poll_pass_selects_do_not_grow_with_library_size(
    init_db, add_video, monkeypatch
):
    probed = _stub_ingest(monkeypatch)
    selects = _selects_in_one_pass(init_db, 50, add_video)
    assert selects <= 2, f"{selects} SELECTs for 50 known files"
    assert probed == []


def test_known_set_matches_legacy_backslash_rows(init_db, add_video, monkeypatch):
    probed = _stub_ingest(monkeypatch)
    add_video(title="Legacy", channel="Old", file_path="Old\\legacy.mp4")
    _write_media(init_db["downloads"] / "Old" / "legacy.mp4")

    assert scanner.scan_once() == (0, 0)
    assert probed == []


def test_unknown_file_is_still_ingested_beside_known_ones(
    init_db, add_video, monkeypatch
):
    _stub_ingest(monkeypatch)
    add_video(title="Known", channel="Pets", file_path="Pets/a.mp4", write_file=True)
    _write_media(init_db["downloads"] / "Pets" / "b.mp4")

    assert scanner.scan_once() == (1, 0)
    with Session(init_db["engine"]) as session:
        paths = set(session.exec(select(Video.file_path)).all())
    assert paths == {"Pets/a.mp4", "Pets/b.mp4"}


def test_unplayable_file_is_probed_once_until_it_changes(init_db, monkeypatch):
    probed = _stub_ingest(monkeypatch, playable=False)
    settled: list[Path] = []
    monkeypatch.setattr(scanner, "_is_stable", lambda p: settled.append(p) or True)
    bad = init_db["downloads"] / "imports" / "broken.mp4"
    _write_media(bad)

    assert scanner.scan_once() == (0, 0)
    assert scanner.scan_once() == (0, 0)
    assert len(probed) == 1
    assert len(settled) == 1, "an unchanged bad file still paid the settle delay"

    # Same size, newer mtime: replaced in place.
    stat = bad.stat()
    os.utime(bad, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    scanner.scan_once()
    assert len(probed) == 2
    scanner.scan_once()
    assert len(probed) == 2

    # Grew: still being copied, or replaced.
    _write_media(bad, size=512)
    scanner.scan_once()
    assert len(probed) == 3
    scanner.scan_once()
    assert len(probed) == 3


def test_manual_scan_reprobes_remembered_files(client, init_db, monkeypatch):
    probed = _stub_ingest(monkeypatch, playable=False)
    _write_media(init_db["downloads"] / "imports" / "broken.mp4")

    scanner.scan_once()
    scanner.scan_once()
    assert len(probed) == 1

    resp = client.post("/api/review/scan")
    assert resp.status_code == 200
    assert resp.json() == {"added": 0, "requeued": 0}
    assert len(probed) == 2
    scanner.scan_once()
    assert len(probed) == 2


def test_file_that_fails_before_probing_is_not_remembered(init_db, monkeypatch):
    probed = _stub_ingest(monkeypatch)
    monkeypatch.setattr(scanner, "_is_stable", lambda _p: False)
    _write_media(init_db["downloads"] / "imports" / "copying.mp4")

    scanner.scan_once()
    scanner.scan_once()
    assert probed == []
    monkeypatch.setattr(scanner, "_is_stable", lambda _p: True)
    assert scanner.scan_once() == (1, 0)


def test_remembered_verdict_expires(init_db, monkeypatch):
    probed = _stub_ingest(monkeypatch, playable=False)
    current().caches[scanner.UNPLAYABLE_CACHE_KEY] = scanner.UnplayableFiles(ttl_sec=0)
    _write_media(init_db["downloads"] / "imports" / "broken.mp4")

    scanner.scan_once()
    scanner.scan_once()
    assert len(probed) == 2


def test_unplayable_cache_drops_oldest_past_its_cap(tmp_path):
    files = []
    for name in ("a", "b", "c"):
        path = tmp_path / f"{name}.mp4"
        _write_media(path)
        files.append(path)
    cache = scanner.UnplayableFiles(max_entries=2)
    for path in files:
        cache.add(path.name, path)

    assert not cache.contains("a.mp4", files[0])
    assert cache.contains("b.mp4", files[1])
    assert cache.contains("c.mp4", files[2])
    assert len(cache) == 2
