"""update.sh end to end with a fake ``docker``/``curl``: ordering and rollback rules.

The fake docker keeps a tiny state machine (which image is ``horde:latest``, whether
the running version is healthy, what the schema revision says) and appends every
call to a log so the tests can assert what happened and in which order.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    sys.platform != "linux",
    reason="update.sh and scripts/update_watch.sh run only on the Linux Docker host "
    "(the watcher needs flock, setpriv and GNU realpath); desktop apps update "
    "themselves",
)

FAKE_DOCKER = r"""#!/usr/bin/python3 -SE
import json, os, sys
from pathlib import Path

d = Path(os.environ["FAKE_DIR"])
state_path = d / "state.json"
state = json.loads(state_path.read_text())
args = sys.argv[1:]
with (d / "calls.log").open("a") as log:
    log.write(" ".join(args[:8]) + "\n")

def save():
    state_path.write_text(json.dumps(state))

def out(text=""):
    sys.stdout.write(text)
    sys.exit(0)

cmd = args[0]
fmt = " ".join(args)
if cmd == "info":
    out()
if cmd == "ps":
    out()
def builds_here():
    if state.get("build_mode"):
        return True
    files = os.environ.get("COMPOSE_FILE", "")
    env = Path(".env")
    if not files and env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("COMPOSE_FILE="):
                files = line.split("=", 1)[1]
    return "docker-compose.build.yml" in files

def horde_ref():
    return "horde:latest" if builds_here() else state.get("image_ref", "horde:latest")

if cmd == "pull":  # docker pull REPO:sha-<short>, the published image of a commit
    ref = args[-1]
    state.setdefault("pulled", []).append(ref)
    if state.get("pull_fails"):
        save(); sys.exit(1)
    import subprocess
    short = ref.rsplit(":sha-", 1)[1]
    full = subprocess.run(["git", "rev-parse", short + "^{commit}"],
                          capture_output=True, text=True).stdout.strip()
    ident = "sha256:pulled-" + short
    state["images"].append(ident)
    state["tags"][ref] = ident
    state.setdefault("labels", {})[ident] = state.get("published_revision", full)
    save(); out()
if cmd == "rmi":
    state.setdefault("removed", []).append(args[-1])
    state["image_list"] = [i for i in state.get("image_list", []) if i[1] != args[-1].split(":")[-1]]
    save(); out()
if cmd == "tag":
    state["tags"][args[2]] = state["tags"].get(args[1], args[1])
    save(); out()
if cmd == "image":
    if args[1] == "ls":  # image ls horde --format '{{.CreatedAt}}|{{.Tag}}'
        out("".join(f"{created}|{tag}\n" for created, tag in state.get("image_list", [])))
    ref = args[-1]  # image inspect --format {{.Id}} REF
    ident = state["tags"].get(ref) or (ref if ref in state["images"] else "")
    if not ident:
        sys.exit(1)
    if "Labels" in fmt:
        out(state.get("labels", {}).get(ident, "") + "\n")
    out(ident + "\n")
if cmd == "inspect":
    target = args[-1]
    if target == "horde-ollama" or state.get("no_container"):
        sys.exit(1)
    if "{{.Image}}" in fmt:
        out(state.get("running_image", "sha256:old") + "\n")
    if "State.Running" in fmt:
        out("true\n" if state["running"] else "false\n")
    if "Mounts" in fmt:
        out(f"/downloads={d}/dl\n/app/data={d}/data\n")
    if "Config.Env" in fmt:
        out("PUID=1000\nPGID=1000\n")
    out("")

def tool_result(tool):
    # What scripts/sqlite_tool.py would print / exit with.
    if state.get("db_missing"):
        sys.exit(3)
    if state.get("db_unreadable"):
        sys.exit(1)
    if tool[:1] == ["backup"]:
        state["backup_made"] = True
        save(); out("ok\n")
    if tool[:1] == ["revision"]:
        out(state["revision"] + "\n")
    out()

if cmd == "exec":
    if state.get("exec_fails"):
        sys.exit(1)
    if "-" in args:
        tool_result(args[args.index("-") + 1:])
    out()
if cmd == "cp":
    Path(args[-1]).write_text("backup-of-db")
    out()
if cmd == "run":
    if "--entrypoint python" in fmt:  # sqlite_tool.py in a one-off container
        state["tool_in_image_used"] = True
        save()
        tool_result(args[args.index("-") + 1:])
    if "--entrypoint sh" in fmt:  # restore_database
        if state.get("restore_fails"):
            state["restore_attempted"] = True
            save(); sys.exit(1)
        state["revision"] = state["revision_before"]
        state["restored"] = True
        save(); out()
    out()
if cmd == "compose":
    sub = [a for a in args[1:] if a not in ("--profile", "ai")]
    verb = next((a for a in sub if a in ("ps", "config", "build", "up", "pull", "stop", "logs")), "")
    if verb == "ps":
        out("cid-1\n" if state["running"] else "")
    if verb == "config" and state.get("config_fails"):
        sys.stderr.write("required variable DATA_PATH is missing a value\n")
        sys.exit(1)
    if verb == "config" and "-q" in args:
        out()
    if verb == "config" and "--format" not in args:  # config horde (YAML)
        # Dependencies come first (real compose prints them in no fixed order).
        build = "    build:\n      context: .\n" if builds_here() else ""
        out(
            "services:\n  bgutil-pot:\n    image: pot:1\n  vpn:\n    image: vpn:v3\n"
            f"  horde:\n    depends_on: [vpn]\n    image: {horde_ref()}\n{build}"
        )
    if verb == "config":
        def env_path(key, default):
            # Compose interpolates the bind sources from .env, as the real file does.
            env = Path(".env")
            value = ""
            if env.exists():
                for line in env.read_text().splitlines():
                    if line.startswith(key + "="):
                        value = line.split("=", 1)[1].strip('"')
            return value or default
        out(json.dumps({"services": {"horde": {"volumes": [
            {"type": "bind", "source": env_path("DOWNLOADS_PATH", f"{d}/dl"), "target": "/downloads"},
            {"type": "bind", "source": state.get("planned_data") or env_path("DATA_PATH", f"{d}/data"),
             "target": "/app/data"}]}}}))
    if verb == "build":
        if state.get("build_fails"):
            sys.exit(1)
        state["images"].append("sha256:new")
        state["tags"]["horde:latest"] = "sha256:new"
        state.setdefault("labels", {})["sha256:new"] = os.environ.get("HORDE_GIT_SHA", "")
        state["build_version"] = os.environ.get("HORDE_VERSION", "")
        save(); out()
    if verb == "stop":
        state["running"] = False
        save(); out()
    if verb == "up":
        image = state["tags"][horde_ref()]
        state["running"] = True
        state["running_image"] = image
        state["healthy"] = image != "sha256:new" or state["new_is_healthy"]
        if image == "sha256:new":
            state["revision"] = state["revision_new"]
            if state.get("unreadable_after_up"):
                state["db_unreadable"] = True
        save(); out()
    out()
sys.exit(0)
"""

FAKE_CURL = r"""#!/usr/bin/python3 -SE
import json, os, sys
from pathlib import Path
d = Path(os.environ["FAKE_DIR"])
state = json.loads((d / "state.json").read_text())
bearer = next((a for a in sys.argv[1:] if a.startswith("Authorization: Bearer ")), None)
if state["running"] and state["healthy"]:
    if bearer is None:
        # The anonymous /api/health is minimal since accounts (ADR 0049).
        print(json.dumps({"status": "ok"}))
        sys.exit(0)
    if state.get("monitor_token") and bearer == "Authorization: Bearer " + state["monitor_token"]:
        print(json.dumps({
            "status": "ok",
            "horde_version": "1.5.2",
            "horde_sha": "deadbeef",
            "yt_dlp_version": "2099.12.09",
            "pot_provider": {"status": "ok"},
            "wiki_available": True,
            "library_video_count": 7,
        }))
        sys.exit(0)
    sys.exit(22)  # 401: wrong or missing monitoring token
sys.exit(22)
"""


def _git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout.strip()


class Harness:
    def __init__(self, tmp_path: Path) -> None:
        self.dir = tmp_path / "fake"
        (self.dir / "bin").mkdir(parents=True)
        (self.dir / "dl").mkdir()
        (self.dir / "data").mkdir()
        # The database lives inside the (fake) container; the host user cannot
        # see it, like a 0700 PUID-owned dataset. Only the SQLite tool reports it.
        for name, body in (("docker", FAKE_DOCKER), ("curl", FAKE_CURL)):
            path = self.dir / "bin" / name
            path.write_text(body)
            path.chmod(0o755)

        self.origin = tmp_path / "origin.git"
        self.work = tmp_path / "stack"
        self.other = tmp_path / "other"
        self.work.mkdir()
        subprocess.run(
            ["git", "init", "-b", "main", str(self.work)],
            check=True,
            capture_output=True,
        )
        shutil.copy(REPO / "update.sh", self.work / "update.sh")
        (self.work / "scripts").mkdir()
        for name in (
            "update_lib.sh",
            "update_watch.sh",
            "parse_compose_mounts.py",
            "sqlite_tool.py",
        ):
            shutil.copy(REPO / "scripts" / name, self.work / "scripts" / name)
        (self.work / ".gitignore").write_text(".env\n.local/\n")
        (self.work / "docker-compose.yml").write_text("services: {}\n")
        (self.work / "VERSION").write_text("1\n")
        (self.work / ".env").write_text(
            f"DOWNLOADS_PATH={self.dir}/dl\nDATA_PATH={self.dir}/data\n"
        )
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-m", "v1")
        subprocess.run(
            ["git", "clone", "--bare", str(self.work), str(self.origin)],
            check=True,
            capture_output=True,
        )
        _git(self.work, "remote", "add", "origin", str(self.origin))
        _git(self.work, "fetch", "origin")
        subprocess.run(
            ["git", "clone", str(self.origin), str(self.other)],
            check=True,
            capture_output=True,
        )
        self.v1 = _git(self.work, "rev-parse", "HEAD")

        state = {
            "running": True,
            "healthy": True,
            "images": ["sha256:old"],
            "tags": {"horde:latest": "sha256:old"},
            "revision": "0001",
            "revision_before": "0001",
            "revision_new": "0001",
            "new_is_healthy": True,
            # Most tests cover building from the checkout; published_image() switches.
            "build_mode": True,
        }
        state["labels"] = {"sha256:old": self.v1}
        (self.dir / "state.json").write_text(json.dumps(state))
        (self.dir / "calls.log").write_text("")

    def read_state(self) -> dict:
        return json.loads((self.dir / "state.json").read_text())

    def calls(self) -> list[str]:
        return (self.dir / "calls.log").read_text().splitlines()

    def publish(self) -> str:
        self._published = getattr(self, "_published", 1) + 1
        (self.other / "VERSION").write_text(f"{self._published}\n")
        _git(self.other, "add", "VERSION")
        _git(self.other, "commit", "-m", f"v{self._published}")
        _git(self.other, "push", "origin", "main")
        return _git(self.other, "rev-parse", "HEAD")

    def tag_upstream(self, tag: str, ref: str = "HEAD") -> None:
        _git(self.other, "tag", tag, ref)
        _git(self.other, "push", "origin", tag)

    def published_image(self) -> None:
        """The default install: the published image, pulled, nothing built here."""
        ref = "ghcr.io/example/horde:latest"
        self.set(build_mode=False, image_ref=ref, tags={ref: "sha256:old"})

    def set(self, **changes: object) -> None:
        state = self.read_state()
        state.update(changes)
        (self.dir / "state.json").write_text(json.dumps(state))

    def run(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return self._bash("update.sh", *args, **env)

    def watch(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        """One cron run of scripts/update_watch.sh."""
        return self._bash("scripts/update_watch.sh", *args, **env)

    def _bash(
        self, script: str, *args: str, **env: str
    ) -> subprocess.CompletedProcess[str]:
        full_env = {
            **os.environ,
            "PATH": f"{self.dir / 'bin'}:{os.environ['PATH']}",
            "FAKE_DIR": str(self.dir),
            "HORDE_HEALTH_URL": "http://127.0.0.1:1/api/health",
            "HORDE_HEALTH_TIMEOUT_SEC": "1",
            "HORDE_HEALTH_POLL_SEC": "0.25",
            **env,
        }
        return subprocess.run(
            ["bash", str(self.work / script), *args],
            cwd=self.work,
            capture_output=True,
            text=True,
            env=full_env,
            check=False,
            timeout=120,
        )


@pytest.fixture
def harness(tmp_path):
    return Harness(tmp_path)


def _index(calls: list[str], prefix: str, start: int = 0) -> int:
    for i in range(start, len(calls)):
        if calls[i].startswith(prefix):
            return i
    raise AssertionError(f"no call starting with {prefix!r} in {calls}")


def test_update_backs_up_before_recreate_and_tags_images(harness):
    v2 = harness.publish()

    result = harness.run()
    assert result.returncode == 0, result.stdout + result.stderr

    calls = harness.calls()
    backup = _index(calls, "exec -i cid-1 python - backup")
    build = _index(calls, "compose build")
    up = _index(calls, "compose up")
    # The backup is taken after a successful build, right before the recreate.
    assert build < backup < up
    state = harness.read_state()
    assert state["tags"]["horde:latest"] == "sha256:new"
    assert state["tags"][f"horde:{v2[:7]}"] == "sha256:new"
    assert state["tags"][f"horde:{harness.v1[:7]}"] == "sha256:old"

    recorded = (harness.work / ".local" / "update-state.env").read_text()
    assert f"PREV_GIT_SHA={harness.v1}" in recorded
    assert "PREV_IMAGE_ID=sha256:old" in recorded
    backups = list((harness.work / ".local" / "update-backups").glob("*/horde.db"))
    assert len(backups) == 1


def test_unhealthy_update_rolls_back_code_and_image_without_touching_db(harness):
    harness.publish()
    harness.set(new_is_healthy=False)  # same revision: no migration ran

    result = harness.run()

    assert result.returncode == 1
    assert "rolled back" in result.stderr
    state = harness.read_state()
    assert state["tags"]["horde:latest"] == "sha256:old"
    assert state["healthy"] is True
    assert "restored" not in state
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    assert _git(harness.work, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    calls = harness.calls()
    # The rollback must reuse the old image: exactly one build overall.
    assert sum(c.startswith("compose build") for c in calls) == 1
    last_up = [c for c in calls if c.startswith("compose up")][-1]
    assert "--no-build" in last_up
    assert "--pull never" in last_up


def test_unhealthy_update_that_migrated_restores_the_database_backup(harness):
    harness.publish()
    harness.set(new_is_healthy=False, revision_new="0002")

    result = harness.run()

    assert result.returncode == 1
    assert "A database schema migration ran" in result.stderr
    assert "RESTORING DATABASE" in result.stderr
    state = harness.read_state()
    assert state["restored"] is True
    assert state["revision"] == "0001"
    assert state["tags"]["horde:latest"] == "sha256:old"


def test_auto_rollback_can_be_disabled(harness):
    harness.publish()
    harness.set(new_is_healthy=False)

    result = harness.run(HORDE_AUTO_ROLLBACK="0")

    assert result.returncode == 1
    state = harness.read_state()
    assert state["tags"]["horde:latest"] == "sha256:new"
    assert "update.sh --rollback" in result.stderr


def test_health_summary_without_token_shows_hint(harness):
    harness.publish()

    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "status:            ok" in result.stdout
    assert "anonymous health; set HORDE_MONITORING_TOKEN for the rest" in result.stdout


def test_health_summary_with_monitoring_token_shows_versions(harness):
    harness.publish()
    harness.set(monitor_token="hrd_mon_fake")

    result = harness.run(HORDE_MONITORING_TOKEN="hrd_mon_fake")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "horde_version:     1.5.2 (deadbeef)" in result.stdout
    assert "yt_dlp_version:    2099.12.09" in result.stdout
    assert "library_videos:    7" in result.stdout


def test_health_summary_reads_monitoring_token_from_env_file(harness):
    harness.publish()
    harness.set(monitor_token="hrd_mon_fake")
    env = harness.work / ".env"
    env.write_text(env.read_text() + "HORDE_MONITORING_TOKEN=hrd_mon_fake\n")

    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "horde_version:     1.5.2 (deadbeef)" in result.stdout


def test_stale_monitoring_token_does_not_block_the_update(harness):
    harness.publish()
    harness.set(monitor_token="hrd_mon_new")

    result = harness.run(HORDE_MONITORING_TOKEN="hrd_mon_old")

    assert result.returncode == 0, result.stdout + result.stderr
    # The 401 falls back to the anonymous summary, with a hint.
    assert "horde_version:     ? (?)" in result.stdout
    assert "anonymous health; set HORDE_MONITORING_TOKEN for the rest" in result.stdout


def test_manual_rollback_after_a_migration_refuses_before_touching_anything(harness):
    v2 = harness.publish()
    harness.set(revision_new="0002")
    assert harness.run().returncode == 0
    assert _git(harness.work, "rev-parse", "HEAD") == v2
    before = len(harness.calls())

    result = harness.run("--rollback")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "--restore-db" in result.stderr
    assert "Nothing was changed" in result.stderr
    state = harness.read_state()
    # Still running the new version, never stopped, git untouched.
    assert state["running"] is True
    assert state["tags"]["horde:latest"] == "sha256:new"
    assert _git(harness.work, "rev-parse", "HEAD") == v2
    later = harness.calls()[before:]
    assert not any(c.startswith(("compose stop", "compose up", "tag ")) for c in later)

    # Asked to restore, but what the rollback needs is gone: the backup file,
    # then the previous image. Each is refused before anything is touched.
    [backup] = (harness.work / ".local" / "update-backups").glob("*/horde.db")
    backup.rename(backup.with_name("moved-away.db"))
    result = harness.run("--rollback", "--restore-db")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Cannot restore: the backup" in result.stderr
    assert "Nothing was changed" in result.stderr
    backup.with_name("moved-away.db").rename(backup)

    harness.set(images=["sha256:new"])  # the old image was removed (docker rmi)
    result = harness.run("--rollback", "--restore-db")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Cannot roll back: no previous image" in result.stderr
    harness.set(images=["sha256:old", "sha256:new"])

    state = harness.read_state()
    assert state["running"] is True and "restored" not in state
    assert state["tags"]["horde:latest"] == "sha256:new"
    assert _git(harness.work, "rev-parse", "HEAD") == v2
    later = harness.calls()[before:]
    assert not any(c.startswith(("compose stop", "compose up", "tag ")) for c in later)

    result = harness.run("--rollback", "--restore-db")
    assert result.returncode == 0, result.stdout + result.stderr
    state = harness.read_state()
    assert state["restored"] is True
    assert state["tags"]["horde:latest"] == "sha256:old"
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1


def test_manual_rollback_to_a_pre_alembic_version_needs_no_database_restore(harness):
    """The pre-Alembic code runs on the migrated database, so refusing was wrong."""
    harness.publish()
    harness.set(revision="none", revision_before="none", revision_new="0001_baseline")
    assert harness.run().returncode == 0
    assert harness.read_state()["revision"] == "0001_baseline"

    result = harness.run("--rollback")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "WITHOUT restoring the database" in result.stderr
    assert "not visible to the previous version" in result.stderr
    assert "stay unowned" in result.stderr
    assert "--restore-db" in result.stderr  # offered as the alternative
    state = harness.read_state()
    assert "restored" not in state
    assert state["tags"]["horde:latest"] == "sha256:old"
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1


def test_rollback_without_a_recorded_update_is_an_error(harness):
    result = harness.run("--rollback")
    assert result.returncode == 1
    assert "Nothing to roll back to" in result.stderr


def test_update_stops_on_edited_compose_before_changing_anything(harness):
    harness.publish()
    (harness.work / "docker-compose.yml").write_text("services: {}\n# mine\n")

    result = harness.run()

    assert result.returncode == 1
    assert "Stopping: you have local edits" in result.stderr
    assert not any(
        c.startswith(("compose build", "compose up")) for c in harness.calls()
    )
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    assert not (harness.work / ".local" / "update-state.env").exists()
    # Only the saved compose edit exists; no database backup, no snapshot folders.
    backups = harness.work / ".local" / "update-backups"
    assert not list(backups.glob("*/horde.db"))
    assert not list((harness.work / ".local").glob("update-snap.*"))


def test_database_that_cannot_be_backed_up_aborts_unless_skipped(harness):
    harness.publish()
    harness.set(exec_fails=True)

    result = harness.run()
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Cannot back up the database" in result.stderr
    assert not any(c.startswith("compose up") for c in harness.calls())

    result = harness.run(HORDE_SKIP_DB_BACKUP="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WITHOUT a database backup" in result.stderr


def test_first_alembic_adoption_counts_as_a_migration(harness):
    harness.publish()
    harness.set(revision="none", revision_before="none", revision_new="0001_baseline")
    harness.set(new_is_healthy=False)

    result = harness.run()

    assert result.returncode == 1
    assert "A database schema migration ran" in result.stderr
    assert harness.read_state()["restored"] is True


def _state_text(harness) -> str:
    return (harness.work / ".local" / "update-state.env").read_text()


def test_update_with_nothing_new_keeps_the_rollback_point(harness):
    harness.publish()
    assert harness.run().returncode == 0
    recorded = _state_text(harness)
    assert f"PREV_GIT_SHA={harness.v1}" in recorded
    calls_before = len(harness.calls())

    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Already up to date" in result.stdout
    assert _state_text(harness) == recorded
    later = harness.calls()[calls_before:]
    assert not any(c.startswith(("compose build", "compose up")) for c in later)
    # ... so the rollback still goes back to v1. No migration ran, so it only
    # switches the code and image back and leaves the database alone.
    assert harness.run("--rollback").returncode == 0
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    state = harness.read_state()
    assert "restored" not in state
    assert state["tags"]["horde:latest"] == "sha256:old"


def test_forced_rebuild_of_the_same_commit_does_not_overwrite_the_rollback_point(
    harness,
):
    harness.publish()
    assert harness.run().returncode == 0
    recorded = _state_text(harness)

    result = harness.run(HORDE_FORCE_REBUILD="1")

    assert result.returncode == 0, result.stdout + result.stderr
    after = _state_text(harness)
    for key in ("PREV_GIT_SHA", "PREV_IMAGE_ID", "DB_BACKUP", "GIT_BRANCH"):
        line = next(x for x in recorded.splitlines() if x.startswith(key + "="))
        assert line in after.splitlines()

    # A rebuild that comes up unhealthy has no "previous version" of its own to
    # go back to: it is left for a manual rollback to the real one.
    v2 = _git(harness.work, "rev-parse", "HEAD")
    harness.set(new_is_healthy=False)
    result = harness.run(HORDE_FORCE_REBUILD="1")
    assert result.returncode == 1
    assert "rebuilt image of the running commit is not healthy" in result.stderr
    assert "rolled back" not in result.stderr
    assert harness.read_state()["tags"]["horde:latest"] == "sha256:new"
    assert _git(harness.work, "rev-parse", "HEAD") == v2
    assert f"PREV_GIT_SHA={harness.v1}" in _state_text(harness)


def test_restore_failure_aborts_loudly_and_changes_nothing_else(harness):
    harness.publish()
    harness.set(new_is_healthy=False, revision_new="0002", restore_fails=True)

    result = harness.run()

    assert result.returncode == 1
    assert "RESTORE FAILED" in result.stderr
    assert "rolled back to" not in result.stderr
    state = harness.read_state()
    assert state["restore_attempted"] is True
    assert "restored" not in state
    # The migrated checkout and image are left as they were for a retry.
    assert state["tags"]["horde:latest"] == "sha256:new"
    assert _git(harness.work, "rev-parse", "HEAD") != harness.v1
    assert state["running"] is False


def test_unreadable_revision_is_not_an_automatic_restore(harness):
    harness.publish()
    harness.set(new_is_healthy=False)
    # Readable for the backup, unreadable once the new version has failed.
    assert harness.run(HORDE_AUTO_ROLLBACK="0").returncode == 1
    harness.set(db_unreadable=True, new_is_healthy=False)
    assert "restored" not in harness.read_state()

    result = harness.run("--rollback")

    assert result.returncode == 1
    assert "could not be determined" in result.stderr
    assert "restored" not in harness.read_state()


def test_rollback_stops_when_the_checkout_moved_since_the_update(harness):
    v2 = harness.publish()
    assert harness.run().returncode == 0
    (harness.work / "LOCAL.txt").write_text("mine\n")
    _git(harness.work, "add", "LOCAL.txt")
    _git(harness.work, "commit", "-m", "my own commit")
    mine = _git(harness.work, "rev-parse", "HEAD")
    assert mine != v2

    result = harness.run("--rollback")

    assert result.returncode == 1
    assert "not where the update left it" in result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == mine
    assert harness.read_state()["tags"]["horde:latest"] == "sha256:new"


def test_missing_database_is_a_fresh_install_without_backup(harness):
    harness.publish()
    harness.set(db_missing=True)

    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "No existing database to back up" in result.stdout
    assert "DB_BACKUP" not in _state_text(harness)
    assert not list((harness.work / ".local" / "update-backups").glob("*/horde.db"))


def test_database_invisible_to_the_host_user_is_still_backed_up(harness):
    harness.publish()
    # A 0700 PUID-owned dataset (the harness never creates horde.db on the host)
    # and a stopped container: the one-off image container must do the work.
    harness.set(running=False)

    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "via image" in result.stdout
    assert harness.read_state()["tool_in_image_used"] is True
    assert list((harness.work / ".local" / "update-backups").glob("*/horde.db"))


def test_failed_build_takes_no_backup_and_leaves_no_state(harness):
    harness.publish()
    harness.set(build_fails=True)

    result = harness.run()

    assert result.returncode != 0
    assert not any(c.startswith("compose up") for c in harness.calls())
    assert not list((harness.work / ".local").glob("update-backups/*/horde.db"))
    assert not (harness.work / ".local" / "update-state.env").exists()


def test_old_image_tags_are_pruned_but_rollback_tags_are_kept(harness):
    v2 = harness.publish()
    images = [(f"2026-01-0{n} 00:00:00 +0000 UTC", f"{n}" * 7) for n in range(1, 8)]
    images.append(("2026-02-01 00:00:00 +0000 UTC", harness.v1[:7]))
    images.append(("2026-03-01 00:00:00 +0000 UTC", v2[:7]))
    harness.set(image_list=images)

    result = harness.run(HORDE_KEEP_IMAGES="3")

    assert result.returncode == 0, result.stdout + result.stderr
    removed = {x.split(":")[-1] for x in harness.read_state()["removed"]}
    assert f"{v2[:7]}" not in removed and harness.v1[:7] not in removed
    assert "1111111" in removed and "2222222" in removed
    assert "7777777" not in removed  # within the newest three


def test_unreadable_revision_after_a_failed_update_is_not_an_automatic_restore(
    harness,
):
    harness.publish()
    harness.set(new_is_healthy=False, unreadable_after_up=True)

    result = harness.run()

    assert result.returncode == 1
    assert "could not be determined" in result.stderr
    assert "--restore-db" in result.stderr
    state = harness.read_state()
    assert "restored" not in state, "an unknown state must never auto-restore"
    # The code and image still go back, so the user is not left on a failed version.
    assert state["tags"]["horde:latest"] == "sha256:old"


def test_first_install_with_no_container_image_or_data_is_a_fresh_install(harness):
    harness.publish()
    harness.set(
        no_container=True, running=False, images=[], tags={}, labels={}, db_missing=True
    )
    # Only the build produces an image; there is nothing to back up or roll back to.
    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "No existing database to back up" in result.stdout
    assert not list((harness.work / ".local").glob("update-backups/*/horde.db"))


def test_default_channel_follows_the_latest_release_and_builds_its_version(harness):
    v2 = harness.publish()
    harness.tag_upstream("v1.2.0", v2)
    harness.publish()  # a later commit on main that is not released
    harness.tag_upstream("v1.3.0-rc.1")  # pre-releases are ignored by default

    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == v2
    assert _git(harness.work, "rev-parse", "--abbrev-ref", "HEAD") == "horde-release"
    state = harness.read_state()
    assert state["build_version"] == "1.2.0"
    assert state["tags"][f"horde:{v2[:7]}"] == "sha256:new"
    assert "NEW_BRANCH=horde-release" in _state_text(harness)


def test_rollback_from_a_release_checkout_returns_to_the_previous_branch(harness):
    v2 = harness.publish()
    harness.tag_upstream("v1.2.0", v2)
    assert harness.run().returncode == 0
    assert _git(harness.work, "rev-parse", "--abbrev-ref", "HEAD") == "horde-release"

    result = harness.run("--rollback")

    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(harness.work, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    assert harness.read_state()["tags"]["horde:latest"] == "sha256:old"


def test_next_release_fast_forwards_horde_release_and_rolls_back_to_the_old_tag(
    harness,
):
    v2 = harness.publish()
    harness.tag_upstream("v1.2.0", v2)
    assert harness.run().returncode == 0
    v3 = harness.publish()
    harness.tag_upstream("v1.2.1", v3)

    assert harness.run().returncode == 0
    assert _git(harness.work, "rev-parse", "HEAD") == v3
    assert harness.run("--rollback").returncode == 0
    assert _git(harness.work, "rev-parse", "HEAD") == v2
    assert _git(harness.work, "rev-parse", "--abbrev-ref", "HEAD") == "horde-release"


def test_main_channel_set_in_env_ignores_release_tags_and_leaves_the_release_branch(
    harness,
):
    harness.tag_upstream("v0.9.0", harness.v1)
    harness.publish()
    v3 = harness.publish()
    # The release channel first: the checkout moves to horde-release at the tag.
    assert harness.run().returncode == 0
    assert _git(harness.work, "rev-parse", "--abbrev-ref", "HEAD") == "horde-release"
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1

    # The channel is set where the docs say to set it: in .env, not the shell.
    with (harness.work / ".env").open("a") as env:
        env.write("HORDE_UPDATE_CHANNEL=main\n")
    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Switching back from horde-release to main" in result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == v3
    assert _git(harness.work, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    recorded = _state_text(harness)
    assert "GIT_BRANCH=horde-release" in recorded and "NEW_BRANCH=main" in recorded


def test_release_channel_refuses_to_move_the_running_version_backwards(harness):
    v2 = harness.publish()
    harness.tag_upstream("v1.0.0", harness.v1)
    harness.publish()
    _git(harness.work, "pull", "--ff-only", "origin", "main")
    assert _git(harness.work, "rev-parse", "HEAD") != harness.v1
    before = _git(harness.work, "rev-parse", "HEAD")
    # What runs was built from this newer checkout: the release would downgrade it.
    harness.set(labels={"sha256:old": before})

    result = harness.run()

    assert result.returncode == 1
    assert "BACKWARDS" in result.stderr
    assert "HORDE_UPDATE_CHANNEL=main" in result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == before
    assert not any(c.startswith("compose build") for c in harness.calls())
    assert v2

    allowed = harness.run(HORDE_ALLOW_DOWNGRADE="1")
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1


# --- the published image (the default install) -------------------------------


def test_published_image_pulls_the_image_of_the_release_it_checks_out(harness):
    harness.published_image()
    v2 = harness.publish()
    harness.tag_upstream("v1.2.0", v2)
    harness.publish()  # unreleased commit on main

    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == v2
    calls = harness.calls()
    assert not any(c.startswith("compose build") for c in calls)
    assert _index(calls, f"pull ghcr.io/example/horde:sha-{v2[:7]}") < _index(
        calls, "compose up"
    )
    state = harness.read_state()
    pulled = f"sha256:pulled-{v2[:7]}"
    # Started under the name compose uses, kept as horde:<sha> for rollback.
    assert state["tags"]["ghcr.io/example/horde:latest"] == pulled
    assert state["tags"][f"horde:{v2[:7]}"] == pulled
    assert state["running_image"] == pulled
    assert f"PREV_GIT_SHA={harness.v1}" in _state_text(harness)


def test_fresh_clone_ahead_of_the_release_moves_to_the_release_it_runs(harness):
    """A new install clones main, ahead of the release whose image it runs."""
    harness.published_image()
    harness.tag_upstream("v1.0.0", harness.v1)
    harness.publish()
    _git(harness.work, "pull", "--ff-only", "origin", "main")
    assert _git(harness.work, "rev-parse", "HEAD") != harness.v1

    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "BACKWARDS" not in result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    assert _git(harness.work, "rev-parse", "--abbrev-ref", "HEAD") == "horde-release"


def test_unpublished_release_image_stops_and_restores_the_checkout(harness):
    harness.published_image()
    v2 = harness.publish()
    harness.tag_upstream("v1.2.0", v2)
    harness.set(pull_fails=True)

    result = harness.run()

    assert result.returncode == 1
    assert "try again later" in result.stderr
    assert _git(harness.work, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    assert not any(c.startswith("compose up") for c in harness.calls())
    assert not (harness.work / ".local" / "update-state.env").exists()


def test_image_built_from_another_commit_is_not_started(harness):
    harness.published_image()
    v2 = harness.publish()
    harness.tag_upstream("v1.2.0", v2)
    harness.set(published_revision=harness.v1)

    result = harness.run()

    assert result.returncode == 1
    assert "was not built from" in result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    assert not any(c.startswith("compose up") for c in harness.calls())


def test_pinned_image_is_not_moved_to_another_release(harness):
    harness.published_image()
    ref = "ghcr.io/example/horde:1.0.0"
    harness.set(image_ref=ref, tags={ref: "sha256:old"})
    v2 = harness.publish()
    harness.tag_upstream("v1.2.0", v2)

    result = harness.run()

    assert result.returncode == 1
    assert "pins ghcr.io/example/horde:1.0.0" in result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    assert not harness.read_state().get("pulled")


def test_published_image_up_to_date_does_nothing(harness):
    harness.published_image()
    harness.tag_upstream("v1.0.0", harness.v1)
    assert harness.run().returncode == 0  # moves to horde-release, same image

    harness.set(pulled=[])
    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Already up to date" in result.stdout
    assert not harness.read_state()["pulled"]


def test_main_channel_switches_a_published_install_to_building(harness):
    harness.published_image()
    (harness.other / "docker-compose.build.yml").write_text("services: {}\n")
    _git(harness.other, "add", "docker-compose.build.yml")
    _git(harness.other, "commit", "-m", "build overlay")
    _git(harness.other, "push", "origin", "main")
    tip = _git(harness.other, "rev-parse", "HEAD")

    result = harness.run(HORDE_UPDATE_CHANNEL="main")

    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == tip
    env = (harness.work / ".env").read_text()
    assert "COMPOSE_FILE=docker-compose.yml:docker-compose.build.yml" in env
    calls = harness.calls()
    assert any(c.startswith("compose build") for c in calls)
    assert not harness.read_state().get("pulled")


def test_main_channel_without_the_build_overlay_stops_and_restores_the_checkout(
    harness,
):
    """Images are published for releases only, so main has nothing to pull."""
    harness.published_image()
    harness.publish()  # no docker-compose.build.yml in this checkout

    result = harness.run(HORDE_UPDATE_CHANNEL="main")

    assert result.returncode == 1
    assert "needs Horde built from this checkout" in result.stderr
    assert "Nothing was changed" in result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    assert "COMPOSE_FILE" not in (harness.work / ".env").read_text()
    assert not harness.read_state().get("pulled")
    assert not any(
        c.startswith(("compose build", "compose up")) for c in harness.calls()
    )


def test_unreadable_compose_config_stops_and_restores_the_checkout(harness):
    harness.published_image()
    v2 = harness.publish()
    harness.tag_upstream("v1.2.0", v2)
    harness.set(config_fails=True)

    result = harness.run()

    assert result.returncode == 1
    assert "required variable DATA_PATH" in result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    assert not harness.read_state().get("pulled")


def test_without_a_known_running_version_the_checkout_guards_downgrades(harness):
    """No revision label on the running image: the checkout's HEAD stands in."""
    harness.published_image()
    harness.tag_upstream("v1.0.0", harness.v1)
    harness.publish()
    _git(harness.work, "pull", "--ff-only", "origin", "main")
    before = _git(harness.work, "rev-parse", "HEAD")
    harness.set(labels={})

    result = harness.run()

    assert result.returncode == 1
    assert "BACKWARDS" in result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == before


def test_main_channel_keeps_the_override_file_in_compose_file(harness):
    harness.published_image()
    (harness.work / "docker-compose.override.yml").write_text("services: {}\n")
    (harness.other / "docker-compose.build.yml").write_text("services: {}\n")
    _git(harness.other, "add", "docker-compose.build.yml")
    _git(harness.other, "commit", "-m", "build overlay")
    _git(harness.other, "push", "origin", "main")

    result = harness.run(HORDE_UPDATE_CHANNEL="main")

    assert result.returncode == 0, result.stdout + result.stderr
    env = (harness.work / ".env").read_text()
    assert (
        "COMPOSE_FILE=docker-compose.yml:docker-compose.build.yml:"
        "docker-compose.override.yml" in env
    )


def test_rollback_after_a_pull_restarts_the_previous_image(harness):
    harness.published_image()
    v2 = harness.publish()
    harness.tag_upstream("v1.2.0", v2)
    assert harness.run().returncode == 0

    result = harness.run("--rollback")

    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(harness.work, "rev-parse", "HEAD") == harness.v1
    state = harness.read_state()
    assert state["tags"]["ghcr.io/example/horde:latest"] == "sha256:old"
    assert state["running_image"] == "sha256:old"


def test_edited_data_path_is_kept_on_the_running_value_with_a_warning(harness):
    harness.publish()
    env = harness.work / ".env"
    moved = harness.dir / "moved-data"
    moved.mkdir()
    env.write_text(f"DOWNLOADS_PATH={harness.dir}/dl\nDATA_PATH={moved}\n")

    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stderr.count(f"Warning: .env sets DATA_PATH={moved}") == 1
    assert "HORDE_FORCE_VOLUME_CHANGE=1" in result.stderr
    assert "Volume paths unchanged" in result.stdout
    text = env.read_text()
    assert (
        f"# update.sh kept the running value; your edit was: DATA_PATH={moved}\n"
        f"DATA_PATH={harness.dir}/data\n"
    ) in text


def test_force_volume_change_applies_the_data_path_set_in_env(harness):
    harness.publish()
    env = harness.work / ".env"
    moved = harness.dir / "moved-data"
    moved.mkdir()
    env.write_text(f"DOWNLOADS_PATH={harness.dir}/dl\nDATA_PATH={moved}\n")

    result = harness.run(HORDE_FORCE_VOLUME_CHANGE="1")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Warning: .env sets" not in result.stderr
    assert f"DATA_PATH would change: {harness.dir}/data -> {moved}" in result.stderr
    assert "HORDE_FORCE_VOLUME_CHANGE=1 set" in result.stderr
    assert f"\nDATA_PATH={moved}\n" in env.read_text()
    assert "# update.sh kept" not in env.read_text()
    assert harness.read_state()["running_image"] == "sha256:new"


def test_compose_file_mounting_another_data_folder_aborts_the_update(harness):
    """An override file that mounts other folders than .env names: .env is right
    (seeded from the container), yet recreating would start Horde on an empty
    data folder, which looks like every setting and the library were wiped."""
    harness.publish()
    elsewhere = harness.dir / "elsewhere"
    elsewhere.mkdir()
    harness.set(planned_data=str(elsewhere))

    result = harness.run()

    assert result.returncode == 1
    assert f"DATA_PATH would change: {harness.dir}/data -> {elsewhere}" in result.stderr
    assert "would mount different host paths" in result.stderr
    assert "HORDE_FORCE_VOLUME_CHANGE=1" in result.stderr
    calls = harness.calls()
    assert not any(
        c.startswith(("compose build", "compose up", "pull ")) for c in calls
    )
    state = harness.read_state()
    assert state["running"] is True
    assert state["tags"]["horde:latest"] == "sha256:old"
    assert not (harness.work / ".local" / "update-state.env").exists()
    assert not list((harness.work / ".local").glob("update-backups/*/horde.db"))


def test_missing_env_paths_are_seeded_from_the_running_container(harness):
    harness.publish()
    env = harness.work / ".env"
    env.write_text("DATA_PATH=\n")

    result = harness.run()

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Warning: .env sets" not in result.stderr
    text = env.read_text()
    assert f"DATA_PATH={harness.dir}/data\n" in text
    assert f"DOWNLOADS_PATH={harness.dir}/dl\n" in text
    assert "PUID=1000\n" in text
    assert "#" not in text  # a filled-in key is not an edit: no comment is left


# --- scripts/update_watch.sh: the "Update now" button's host side ------------


def _control(harness) -> Path:
    return harness.dir / "data" / "update"


def _env(path: Path) -> dict[str, str]:
    return dict(
        line.split("=", 1) for line in path.read_text().splitlines() if "=" in line
    )


def _request(harness) -> str:
    """Press the button the way the API does (the watcher must have checked in)."""
    from app.services import update_control

    status = update_control.request_update(harness.dir / "data", "admin")
    assert status["state"] == "requested"
    return status["request_id"]


def test_watcher_without_a_request_only_checks_in(harness):
    from app.services import update_control

    data = harness.dir / "data"
    assert update_control.read_status(data)["watcher_connected"] is False

    result = harness.watch()

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == ""  # cron stays quiet
    assert (_control(harness) / "watcher.env").is_file()
    assert update_control.read_status(data)["watcher_connected"] is True
    assert not any(c.startswith("compose") for c in harness.calls())


def test_requested_update_runs_update_sh_and_reports_the_outcome(harness):
    from app.services import update_control

    harness.watch()
    v2 = harness.publish()
    request_id = _request(harness)

    result = harness.watch()

    assert result.returncode == 0, result.stdout + result.stderr
    assert harness.read_state()["tags"]["horde:latest"] == "sha256:new"
    assert _git(harness.work, "rev-parse", "HEAD") == v2
    status = update_control.read_status(harness.dir / "data")
    assert status["state"] == "updated"
    assert status["request_id"] == request_id
    assert status["requested_by"] == "admin"
    assert status["exit_code"] == 0
    assert status["started_at"] and status["finished_at"]
    assert any("Updated to" in line for line in status["log_tail"])
    assert not (_control(harness) / "request.env").exists()

    # The request is consumed: the next cron run does nothing.
    builds = sum(c.startswith("compose build") for c in harness.calls())
    harness.watch()
    assert sum(c.startswith("compose build") for c in harness.calls()) == builds


def test_watcher_does_nothing_while_an_earlier_run_still_holds_the_lock(harness):
    import fcntl

    harness.watch()
    _request(harness)
    with (harness.work / ".local" / "update-watch.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # an update started by an earlier cron run

        result = harness.watch()

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "" and result.stderr == ""  # cron stays quiet
    assert (_control(harness) / "request.env").is_file()  # left for the next run
    assert not (_control(harness) / "status.env").exists()
    assert not any(c.startswith("compose") for c in harness.calls())


def test_watcher_reports_up_to_date_and_rolled_back(harness):
    from app.services import update_control

    harness.watch()
    _request(harness)
    harness.watch()
    data = harness.dir / "data"
    assert update_control.read_status(data)["state"] == "up_to_date"

    harness.publish()
    harness.set(new_is_healthy=False)
    _request(harness)
    result = harness.watch()

    assert result.returncode == 1
    status = update_control.read_status(data)
    assert status["state"] == "rolled_back"
    assert status["exit_code"] == 1
    assert harness.read_state()["tags"]["horde:latest"] == "sha256:old"


def test_watcher_reports_an_aborted_update_as_failed(harness):
    from app.services import update_control

    harness.watch()
    harness.publish()
    harness.set(build_fails=True)
    _request(harness)

    harness.watch()

    assert update_control.read_status(harness.dir / "data")["state"] == "failed"


def test_watcher_marks_a_run_that_died_midway_as_interrupted(harness):
    from app.services import update_control

    harness.watch()
    (_control(harness) / "status.env").write_text(
        "STATE=running\nREQUEST_ID=" + "a" * 32 + "\nSTARTED_AT=2026-01-01T00:00:00Z\n"
    )

    harness.watch()

    status = update_control.read_status(harness.dir / "data")
    assert status["state"] == "interrupted"
    assert status["finished_at"]


def test_watcher_ignores_a_malformed_request(harness):
    harness.watch()
    (_control(harness) / "request.env").write_text("REQUEST_ID=$(reboot)\n")

    result = harness.watch()

    assert result.returncode == 1
    assert "malformed" in result.stderr
    assert not any(c.startswith("compose") for c in harness.calls())


def test_setup_prints_the_cron_command(harness):
    result = harness.watch("--setup")

    assert result.returncode == 0, result.stderr
    assert f"bash {harness.work}/scripts/update_watch.sh" in result.stdout
    assert "Cron Jobs" in result.stdout


def test_watcher_marks_a_taken_request_without_status_as_interrupted(harness):
    """A run that died between taking the request and writing status.env."""
    from app.services import update_control

    harness.watch()
    (_control(harness) / "current.env").write_text("REQUEST_ID=" + "e" * 32 + "\n")

    harness.watch()

    status = update_control.read_status(harness.dir / "data")
    assert status["state"] == "interrupted"
    assert status["request_id"] == "e" * 32


def test_watcher_never_follows_links_planted_in_the_update_folder(harness, tmp_path):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "status.env").write_text("precious\n")
    (victim / "update.log").write_text("precious\n")
    harness.watch()
    control = _control(harness)
    harness.publish()
    _request(harness)
    for name in ("status.env", "update.log"):
        (control / name).symlink_to(victim / name)
    (control / "current.env").symlink_to("/dev/zero")  # an endless read

    result = harness.watch()

    assert result.returncode == 0, result.stdout + result.stderr
    assert (victim / "status.env").read_text() == "precious\n"
    assert (victim / "update.log").read_text() == "precious\n"
    assert not (control / "status.env").is_symlink()
    assert _env(control / "status.env")["STATE"] == "updated"


def test_watcher_refuses_an_update_folder_that_is_a_link(harness, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (harness.dir / "data" / "update").symlink_to(elsewhere)

    result = harness.watch()

    assert result.returncode != 0
    assert "refusing" in result.stderr
    assert not any(elsewhere.iterdir())
