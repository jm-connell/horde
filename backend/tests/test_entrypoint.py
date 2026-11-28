"""docker/entrypoint.sh: ownership repair and the root refusal, with stubbed gosu."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[2] / "docker" / "entrypoint.sh"

pytestmark = [
    pytest.mark.skipif(
        sys.platform != "linux",
        reason="docker/entrypoint.sh runs only inside the Linux image",
    ),
    # Short-circuits off Linux, where os.geteuid does not exist (Windows).
    pytest.mark.skipif(
        sys.platform == "linux" and os.geteuid() != 0,
        reason="needs root to create files owned by another uid",
    ),
]


@pytest.fixture
def tmp_path():
    """World-traversable temp dir: the dropped-privilege user must reach it."""
    path = Path(tempfile.mkdtemp(prefix="horde-entrypoint-"))
    path.chmod(0o755)
    yield path
    shutil.rmtree(path, ignore_errors=True)


def _run(tmp_path: Path, *command: str, **env: str) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    # The image provides gosu; here it just runs the command. getent says the
    # user/group already exist so no accounts are created on the test host.
    # setpriv drops privileges like gosu, so directories the entrypoint creates
    # "as the runtime user" really are owned by it.
    (bin_dir / "gosu").write_text(
        "#!/bin/bash\n"
        'exec setpriv --reuid="${1%%:*}" --regid="${1##*:}" --clear-groups -- "${@:2}"\n'
    )
    (bin_dir / "getent").write_text("#!/bin/sh\nexit 0\n")
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)
    data = tmp_path / "data"
    downloads = tmp_path / "downloads"
    data.mkdir(exist_ok=True)
    downloads.mkdir(exist_ok=True)
    return subprocess.run(
        ["bash", str(ENTRYPOINT), *(command or ("true",))],
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "DATA_DIR": str(data),
            "DOWNLOADS_DIR": str(downloads),
            "BUILD_INFO_FILE": str(tmp_path / "none"),
            "PUID": "1234",
            "PGID": "1234",
            **env,
        },
    )


def _owner(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_uid, info.st_gid


def test_first_start_takes_ownership_of_the_data_dir(tmp_path):
    result = _run(tmp_path)
    assert result.returncode == 0, result.stderr + result.stdout
    assert "chown -R 1234:1234" in result.stdout
    assert _owner(tmp_path / "data") == (1234, 1234)
    assert _owner(tmp_path / "data" / "thumbnails") == (1234, 1234)


def test_second_start_does_not_walk_an_owned_tree(tmp_path):
    assert _run(tmp_path).returncode == 0
    result = _run(tmp_path)
    assert result.returncode == 0
    assert "chown" not in result.stdout


def test_root_owned_file_in_an_owned_dir_is_repaired(tmp_path):
    assert _run(tmp_path).returncode == 0
    # What a rollback leaves behind: a restored database owned by root inside a
    # directory that already belongs to PUID:PGID.
    restored = tmp_path / "data" / "horde.db"
    restored.write_text("db")
    os.chown(restored, 0, 0)

    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr + result.stdout
    assert "chown -R" in result.stdout
    assert _owner(restored) == (1234, 1234)


def _foreign_data_dir(tmp_path: Path) -> Path:
    """DATA_PATH pointed at someone else's folder: root-owned files, no Horde marker."""
    data = tmp_path / "data"
    data.mkdir()
    foreign = data / "holiday.jpg"
    foreign.write_text("photo")
    os.chown(foreign, 0, 0)
    return foreign


def test_foreign_non_empty_data_dir_stops_without_chown(tmp_path):
    foreign = _foreign_data_dir(tmp_path)

    result = _run(tmp_path)

    assert result.returncode == 1, result.stderr + result.stdout
    assert "chown -R" not in result.stdout
    assert _owner(foreign) == (0, 0)
    assert _owner(tmp_path / "data") == (0, 0)
    assert "DATA_PATH" in result.stderr
    assert "is not a Horde data folder" in result.stderr
    assert "HORDE_DATA_ADOPT=1" in result.stderr


def test_foreign_data_dir_is_adopted_with_horde_data_adopt(tmp_path):
    foreign = _foreign_data_dir(tmp_path)

    result = _run(tmp_path, HORDE_DATA_ADOPT="1")

    assert result.returncode == 0, result.stderr + result.stdout
    assert "chown -R 1234:1234" in result.stdout
    assert _owner(foreign) == (1234, 1234)


def test_data_dir_with_only_os_droppings_counts_as_empty(tmp_path):
    data = tmp_path / "data"
    (data / "lost+found").mkdir(parents=True)
    (data / ".DS_Store").write_text("")

    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr + result.stdout
    assert _owner(data) == (1234, 1234)


def test_a_cookie_file_saved_before_the_first_start_is_not_foreign(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    cookies = data / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File")
    os.chown(cookies, 0, 0)

    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr + result.stdout
    assert _owner(cookies) == (1234, 1234)


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"HORDE_TRUSTED_PROXIES": "127.0.0.1"}, "false"),
        ({}, "unset"),
        (
            {"HORDE_TRUSTED_PROXIES": "127.0.0.1", "UVICORN_PROXY_HEADERS": "true"},
            "true",
        ),
    ],
)
def test_trusted_proxies_stop_uvicorn_rewriting_the_peer_address(
    tmp_path, env, expected
):
    # uvicorn swaps a 127.0.0.1 peer for the forwarded address before the app
    # runs, which would make the app compare the wrong address with the list.
    result = _run(
        tmp_path,
        "sh",
        "-c",
        'echo "proxy_headers=${UVICORN_PROXY_HEADERS:-unset}"',
        **env,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    assert f"proxy_headers={expected}" in result.stdout


def test_data_dir_with_a_database_is_owned_as_before(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    db = data / "horde.db"
    db.write_text("db")
    os.chown(db, 0, 0)

    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr + result.stdout
    assert "chown -R 1234:1234" in result.stdout
    assert _owner(db) == (1234, 1234)


def test_root_is_refused_unless_explicitly_allowed(tmp_path):
    refused = _run(tmp_path, PUID="0", PGID="0")
    assert refused.returncode == 1
    assert "refusing to run as root" in refused.stderr

    allowed = _run(tmp_path, PUID="0", PGID="0", HORDE_ALLOW_ROOT="1")
    assert allowed.returncode == 0, allowed.stderr


def test_unwritable_media_folder_is_reported_with_the_fix(tmp_path):
    # The host owns the media folder; a root-owned one is the classic first-run
    # mistake, and downloads would only fail later.
    result = _run(tmp_path)
    assert result.returncode == 0, result.stderr + result.stdout
    assert "is not writable by 1234:1234" in result.stderr
    assert "chown -R 1234:1234" in result.stderr


def test_writable_media_folder_starts_quietly(tmp_path):
    (tmp_path / "downloads").mkdir()
    os.chown(tmp_path / "downloads", 1234, 1234)
    result = _run(tmp_path)
    assert result.returncode == 0, result.stderr + result.stdout
    assert "not writable" not in result.stderr
