import { useEffect, useId, useRef, useState } from "react";
import { ApiError, api } from "../../../api";
import { describeError } from "../../../apiErrors";
import { button } from "../../../components/buttons";
import { PING_URL } from "../../../offline/connectivity";
import type { FoundBackup, PreparedRestore } from "../../../types";
import { INPUT } from "../constants";
import {
  ENCRYPTED_MEMBER,
  formatBackupDate,
  formatBackupSize,
  formatModeLabel,
  restartedSince,
  ZIP_SNIFF_BYTES,
  zipFirstMemberName,
} from "./backupFormat";

type Source = "upload" | "folder";

type Stage =
  | { kind: "choose" }
  | { kind: "prepared"; prepared: PreparedRestore }
  | { kind: "restarting"; boot: string | null };

const CONFIRM_PHRASE = "RESTORE";
const POLL_MS = 2_000;
/** After this long without a new process, ask the reader to start Horde. */
const RESTART_PATIENCE_MS = 120_000;

/** The `boot` id `/api/ping` answers with; null when it does not answer. */
async function readBoot(): Promise<string | null> {
  try {
    const resp = await fetch(PING_URL, { cache: "no-store" });
    if (!resp.ok) return null;
    const body = (await resp.json()) as { boot?: string };
    return body.boot ?? null;
  } catch {
    return null;
  }
}

/** True when the file's first zip member is the encrypted data. */
async function looksEncrypted(file: File): Promise<boolean> {
  try {
    const head = await file.slice(0, ZIP_SNIFF_BYTES).arrayBuffer();
    return zipFirstMemberName(new Uint8Array(head)) === ENCRYPTED_MEMBER;
  } catch {
    // Unreadable here: the server checks it and asks for a passphrase if needed.
    return false;
  }
}

function errorText(err: unknown): string {
  return describeError(err, "Something went wrong");
}

function isWrongPassphrase(err: unknown): boolean {
  return err instanceof ApiError && err.code === "backup_wrong_passphrase";
}

function basename(path: string): string {
  return path.split(/[\\/]/).pop() || path;
}

function PassphraseInput({
  value,
  onChange,
  disabled,
}: {
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
}) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="block text-xs text-muted">
        This backup is protected. Passphrase
      </label>
      <input
        id={id}
        type="password"
        autoComplete="off"
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className={`${INPUT} mt-1`}
      />
    </div>
  );
}

function UploadSource({
  firstRun,
  onPrepared,
}: {
  firstRun: boolean;
  onPrepared: (prepared: PreparedRestore) => void;
}) {
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [needsPass, setNeedsPass] = useState(false);
  const [passphrase, setPassphrase] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const busy = progress !== null;

  useEffect(() => () => abortRef.current?.abort(), []);

  const choose = async (picked: File | null) => {
    setFile(picked);
    setError(null);
    setPassphrase("");
    setNeedsPass(picked ? await looksEncrypted(picked) : false);
  };

  const upload = async () => {
    if (!file || busy) return;
    const abort = new AbortController();
    abortRef.current = abort;
    setError(null);
    setProgress(0);
    try {
      const prepared = await api.uploadRestore(file, {
        firstRun,
        passphrase: needsPass ? passphrase : null,
        onProgress: setProgress,
        signal: abort.signal,
      });
      onPrepared(prepared);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setProgress(null);
        return;
      }
      if (isWrongPassphrase(err)) setNeedsPass(true);
      setError(errorText(err));
      setProgress(null);
    } finally {
      abortRef.current = null;
    }
  };

  return (
    <div className="space-y-3">
      <div>
        <label htmlFor={id} className="block text-xs text-muted">
          Backup file (.zip)
        </label>
        <input
          id={id}
          type="file"
          accept=".zip,application/zip"
          disabled={busy}
          onChange={(e) => void choose(e.target.files?.[0] ?? null)}
          className="mt-1 block w-full max-w-md text-sm text-gray-300 file:mr-3 file:rounded-lg file:border file:border-ink-700 file:bg-ink-900 file:px-3 file:py-1.5 file:text-sm file:text-gray-200"
        />
        {file ? (
          <p className="mt-1 text-xs text-muted">
            {formatBackupSize(file.size)}
          </p>
        ) : null}
      </div>
      {needsPass ? (
        <PassphraseInput
          value={passphrase}
          onChange={setPassphrase}
          disabled={busy}
        />
      ) : null}
      {error ? (
        <p className="text-xs text-danger" role="alert">
          {error}
        </p>
      ) : null}
      {progress !== null ? (
        <div className="flex items-center gap-3" role="status">
          <span className="text-xs text-muted">
            {progress < 100
              ? `Uploading… ${progress}%`
              : "Checking the backup…"}
          </span>
          {progress < 100 ? (
            <button
              type="button"
              className={button("quiet", "xs")}
              onClick={() => abortRef.current?.abort()}
            >
              Cancel
            </button>
          ) : null}
        </div>
      ) : (
        <button
          type="button"
          className={button("secondary", "sm")}
          disabled={!file || (needsPass && !passphrase)}
          onClick={() => void upload()}
        >
          Upload and check
        </button>
      )}
    </div>
  );
}

function FolderSource({
  firstRun,
  onPrepared,
}: {
  firstRun: boolean;
  onPrepared: (prepared: PreparedRestore) => void;
}) {
  const id = useId();
  const [folder, setFolder] = useState("");
  const [found, setFound] = useState<FoundBackup[] | null>(null);
  const [picked, setPicked] = useState<FoundBackup | null>(null);
  const [passphrase, setPassphrase] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const scan = async () => {
    if (!folder.trim() || busy) return;
    setBusy(true);
    setError(null);
    setPicked(null);
    try {
      setFound(await api.scanRestoreFolder(folder.trim(), firstRun));
    } catch (err) {
      setFound(null);
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const prepare = async (backup: FoundBackup, pass: string | null) => {
    setBusy(true);
    setError(null);
    try {
      onPrepared(await api.prepareRestore(backup.path, pass, firstRun));
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  const pick = (backup: FoundBackup) => {
    setPassphrase("");
    if (backup.encrypted) {
      setPicked(backup);
      setError(null);
      return;
    }
    void prepare(backup, null);
  };

  return (
    <div className="space-y-3">
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void scan();
        }}
      >
        <div className="min-w-0 flex-1">
          <label htmlFor={id} className="block text-xs text-muted">
            Folder on the server
          </label>
          <input
            id={id}
            type="text"
            spellCheck={false}
            placeholder="/backups"
            value={folder}
            disabled={busy}
            onChange={(e) => setFolder(e.target.value)}
            className={`${INPUT} mt-1 font-mono`}
          />
        </div>
        <button
          type="submit"
          className={button("secondary", "sm")}
          disabled={!folder.trim() || busy}
        >
          Look for backups
        </button>
      </form>
      {found && found.length === 0 ? (
        <p className="text-xs text-muted">No backups in this folder.</p>
      ) : null}
      {found && found.length > 0 ? (
        <ul className="divide-y divide-ink-700 rounded-lg border border-ink-700">
          {found.map((backup) => (
            <li
              key={backup.path}
              className="flex flex-wrap items-center justify-between gap-3 px-3 py-2"
            >
              <span className="min-w-0">
                <span className="block break-all text-sm text-gray-200">
                  {basename(backup.path)}
                </span>
                <span className="block text-xs text-muted">
                  {formatBackupDate(backup.created_at)} ·{" "}
                  {backup.counts.videos.toLocaleString()} videos ·{" "}
                  {formatBackupSize(backup.size)}
                  {backup.encrypted ? " · Passphrase" : ""}
                </span>
              </span>
              <button
                type="button"
                className={button("secondary", "xs")}
                disabled={busy}
                aria-pressed={picked?.path === backup.path}
                onClick={() => pick(backup)}
              >
                Use this backup
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {picked ? (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (passphrase) void prepare(picked, passphrase);
          }}
        >
          <PassphraseInput
            value={passphrase}
            onChange={setPassphrase}
            disabled={busy}
          />
          <button
            type="submit"
            className={button("secondary", "sm")}
            disabled={!passphrase || busy}
          >
            Check this backup
          </button>
        </form>
      ) : null}
      {busy && found ? (
        <p className="text-xs text-muted" role="status">
          Checking the backup…
        </p>
      ) : null}
      {error ? (
        <p className="text-xs text-danger" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}

function Preview({
  prepared,
  firstRun,
  onStart,
  onBack,
}: {
  prepared: PreparedRestore;
  firstRun: boolean;
  onStart: () => Promise<void>;
  onBack: () => void;
}) {
  const id = useId();
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { counts } = prepared;
  const confirmed = firstRun || typed.trim() === CONFIRM_PHRASE;

  const start = async () => {
    if (!confirmed || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onStart();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3">
      <div className="ui-panel rounded-xl border border-ink-700 bg-ink-900 p-4">
        <p className="text-sm font-medium text-gray-100">
          Backup from {formatBackupDate(prepared.created_at)}
        </p>
        <ul className="mt-2 space-y-0.5 text-xs text-muted">
          <li>Made by Horde {prepared.horde_version}</li>
          <li>
            {counts.videos.toLocaleString()} videos,{" "}
            {counts.users.toLocaleString()} accounts,{" "}
            {counts.playlists.toLocaleString()} playlists
          </li>
          <li>
            Videos included: {formatModeLabel(prepared.mode)} ·{" "}
            {formatBackupSize(prepared.size)}
          </li>
          {prepared.mode !== "none" ? (
            <li className={prepared.media_missing ? "text-warning" : undefined}>
              {prepared.media_found.toLocaleString()} video files found
              {prepared.media_missing
                ? `, ${prepared.media_missing.toLocaleString()} missing`
                : ""}
            </li>
          ) : null}
          {counts.unrecoverable ? (
            <li>
              {counts.unrecoverable.toLocaleString()} videos can't be downloaded
              again
            </li>
          ) : null}
          {prepared.encrypted ? <li>Protected with a passphrase</li> : null}
        </ul>
      </div>
      {firstRun ? (
        <p className="text-xs text-muted">
          Horde restarts with this library. Then sign in with your account from
          the backup.
        </p>
      ) : (
        <>
          <p className="text-xs text-warning">
            Restoring replaces everything on this Horde: accounts, settings,
            playlists and history. Horde restarts, and everyone signs in again
            with their password from the backup.
          </p>
          <div>
            <label htmlFor={id} className="block text-xs text-muted">
              Type <span className="font-mono text-gray-300">RESTORE</span> to
              confirm
            </label>
            <input
              id={id}
              type="text"
              autoComplete="off"
              value={typed}
              disabled={busy}
              onChange={(e) => setTyped(e.target.value)}
              className={`${INPUT} mt-1 font-mono`}
            />
          </div>
        </>
      )}
      {error ? (
        <p className="text-xs text-danger" role="alert">
          {error}
        </p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={button(firstRun ? "primary" : "dangerSolid", "sm")}
          disabled={!confirmed || busy}
          onClick={() => void start()}
        >
          {busy ? "Starting…" : "Restore"}
        </button>
        <button
          type="button"
          className={button("quiet", "sm")}
          disabled={busy}
          onClick={onBack}
        >
          Choose another backup
        </button>
      </div>
    </div>
  );
}

function Restarting({ boot }: { boot: string | null }) {
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    let stopped = false;
    let sawDown = false;
    const since = Date.now();
    const tick = async () => {
      let now: string | undefined;
      try {
        const resp = await fetch(PING_URL, { cache: "no-store" });
        if (resp.ok) now = ((await resp.json()) as { boot?: string }).boot;
        else sawDown = true;
      } catch {
        sawDown = true;
      }
      if (stopped) return;
      if (restartedSince(boot, now, sawDown)) {
        stopped = true;
        window.location.reload();
        return;
      }
      if (Date.now() - since >= RESTART_PATIENCE_MS) setSlow(true);
    };
    const timer = window.setInterval(() => void tick(), POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [boot]);

  return (
    <div role="status" className="space-y-1">
      <p className="text-sm text-gray-200">Restoring, Horde is restarting…</p>
      {slow ? (
        <p className="text-xs text-warning">
          Start Horde again to finish the restore.
        </p>
      ) : (
        <p className="text-xs text-muted">
          This page reloads by itself when Horde is back.
        </p>
      )}
    </div>
  );
}

/**
 * Restore from a backup: upload one or pick one in a server folder, check it,
 * then confirm. Horde restarts to swap the data in. `firstRun` uses the routes
 * that work only before the first account exists, and a plain confirm.
 */
export default function RestorePanel({ firstRun }: { firstRun: boolean }) {
  const [source, setSource] = useState<Source>("upload");
  const [stage, setStage] = useState<Stage>({ kind: "choose" });
  const name = useId();

  if (stage.kind === "restarting") return <Restarting boot={stage.boot} />;

  if (stage.kind === "prepared") {
    const { prepared } = stage;
    return (
      <Preview
        prepared={prepared}
        firstRun={firstRun}
        onBack={() => setStage({ kind: "choose" })}
        onStart={async () => {
          const boot = await readBoot();
          await api.startRestore(prepared.id, firstRun);
          setStage({ kind: "restarting", boot });
        }}
      />
    );
  }

  const onPrepared = (prepared: PreparedRestore) =>
    setStage({ kind: "prepared", prepared });
  return (
    <div className="space-y-3">
      <fieldset className="flex flex-wrap gap-4">
        <legend className="sr-only">Where is the backup?</legend>
        {(
          [
            ["upload", "Upload a backup"],
            ["folder", "From a folder on the server"],
          ] as const
        ).map(([value, label]) => (
          <label
            key={value}
            className="flex cursor-pointer items-center gap-2 text-sm text-gray-200"
          >
            <input
              type="radio"
              name={name}
              value={value}
              checked={source === value}
              onChange={() => setSource(value)}
            />
            {label}
          </label>
        ))}
      </fieldset>
      {source === "upload" ? (
        <UploadSource firstRun={firstRun} onPrepared={onPrepared} />
      ) : (
        <FolderSource firstRun={firstRun} onPrepared={onPrepared} />
      )}
    </div>
  );
}
