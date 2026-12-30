import { useId, useState } from "react";
import { ApiError } from "../../../api";
import { describeError } from "../../../apiErrors";
import { button } from "../../../components/buttons";
import ThemedSelect from "../../../components/ThemedSelect";
import {
  useBackupSettings,
  useBackupStatus,
  useRunBackupNow,
  useSaveBackupSettings,
} from "../../../queries/backup";
import type {
  BackupMode,
  BackupSettings,
  BackupSettingsUpdate,
  BackupStatus,
} from "../../../types";
import { useSettingsPage } from "../context";
import { INPUT, INPUT_COMPACT } from "../constants";
import { SettingRow, Toggle } from "../ui";
import {
  formatBackupDate,
  formatBackupSize,
  formatModeLabel,
  passphraseReady,
} from "./backupFormat";
import PassphraseFields from "./PassphraseFields";

type Frequency = BackupSettings["frequency"];

interface Draft {
  enabled: boolean;
  dir: string;
  frequency: Frequency;
  hour: number;
  keep: string;
  media: BackupMode;
  protect: boolean;
  /** A saved passphrase is being replaced. */
  changing: boolean;
  first: string;
  second: string;
}

const FREQUENCY_OPTIONS: { value: Frequency; label: string }[] = [
  { value: "daily", label: "Every day" },
  { value: "weekly", label: "Every week" },
];

const HOUR_OPTIONS = Array.from({ length: 24 }, (_, h) => ({
  value: String(h),
  label: `${String(h).padStart(2, "0")}:00`,
}));

const MEDIA_OPTIONS: { value: BackupMode; label: string }[] = (
  ["none", "unrecoverable", "all"] as const
).map((value) => ({ value, label: formatModeLabel(value) }));

const KEEP_MAX = 3650;

function draftOf(settings: BackupSettings): Draft {
  return {
    enabled: settings.enabled,
    dir: settings.dir,
    frequency: settings.frequency,
    hour: settings.hour,
    keep: String(settings.keep),
    media: settings.media,
    protect: settings.passphrase_set,
    changing: false,
    first: "",
    second: "",
  };
}

function parseKeep(value: string): number | null {
  const n = Number(value);
  return Number.isInteger(n) && n >= 1 && n <= KEEP_MAX ? n : null;
}

/** What to send, or null while the form is not valid. */
function updateOf(
  draft: Draft,
  settings: BackupSettings
): BackupSettingsUpdate | null {
  const keep = parseKeep(draft.keep);
  if (keep === null || !draft.dir.trim()) return null;
  const body: BackupSettingsUpdate = {
    enabled: draft.enabled,
    dir: draft.dir.trim(),
    frequency: draft.frequency,
    hour: draft.hour,
    keep,
    media: draft.media,
  };
  const typing = draft.protect && (!settings.passphrase_set || draft.changing);
  if (typing) {
    if (!passphraseReady(draft.first, draft.second)) return null;
    body.passphrase = draft.first;
  } else if (!draft.protect && settings.passphrase_set) {
    body.passphrase = "";
  }
  return body;
}

function LastRun({ status }: { status: BackupStatus | undefined }) {
  if (status?.running)
    return <p className="text-xs text-muted">Backing up now…</p>;
  const last = status?.last;
  if (!last)
    return <p className="text-xs text-muted">No automatic backup yet.</p>;
  if (!last.ok)
    return (
      <p className="text-xs text-danger">
        The last backup failed ({formatBackupDate(last.at)}):{" "}
        {last.error ?? "unknown error"}
      </p>
    );
  return (
    <p className="text-xs text-muted">
      Last backup {formatBackupDate(last.at)}
      {last.size ? `, ${formatBackupSize(last.size)}` : ""}
      {last.path ? (
        <span className="mt-0.5 block break-all font-mono">{last.path}</span>
      ) : null}
    </p>
  );
}

/** Scheduled backups to a folder on the server, and Back up now. */
export default function AutomaticBackups() {
  const { showToast, showError } = useSettingsPage();
  const id = useId();
  const settingsQuery = useBackupSettings();
  const status = useBackupStatus();
  const save = useSaveBackupSettings();
  const runNow = useRunBackupNow();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [dirError, setDirError] = useState<string | null>(null);

  const settings = settingsQuery.data;
  if (!settings) {
    return settingsQuery.isError ? (
      <p className="text-xs text-danger">
        Could not load the backup settings: {describeError(settingsQuery.error)}
      </p>
    ) : (
      <p className="text-xs text-muted">Loading…</p>
    );
  }

  const form = draft ?? draftOf(settings);
  const edit = (patch: Partial<Draft>) => setDraft({ ...form, ...patch });
  const body = updateOf(form, settings);
  const dirty = draft !== null;
  const typing = form.protect && (!settings.passphrase_set || form.changing);

  const submit = async () => {
    if (!body) return;
    try {
      await save.mutateAsync(body);
      setDraft(null);
      setDirError(null);
      showToast("Backup settings saved");
    } catch (err) {
      if (err instanceof ApiError && err.code === "backup_dir_invalid") {
        setDirError(err.message);
        return;
      }
      showError(`Could not save the backup settings: ${describeError(err)}`);
    }
  };

  const backUpNow = async () => {
    try {
      await runNow.mutateAsync();
      showToast("Backing up now");
    } catch (err) {
      if (err instanceof ApiError && err.code === "backup_running") {
        showError("A backup is already running");
        return;
      }
      showError(`Could not start the backup: ${describeError(err)}`);
    }
  };

  return (
    <div className="space-y-4">
      <SettingRow
        title="Back up automatically"
        description="Writes a backup to the folder below on a schedule and keeps the newest ones."
        control={
          <Toggle
            checked={form.enabled}
            onChange={() => edit({ enabled: !form.enabled })}
          />
        }
      />
      <div>
        <label htmlFor={`${id}-dir`} className="block text-sm text-gray-200">
          Folder
        </label>
        <p className="text-xs text-muted">
          A folder the server can write to: another disk, or a network share it
          already sees.
        </p>
        <input
          id={`${id}-dir`}
          type="text"
          spellCheck={false}
          value={form.dir}
          aria-invalid={dirError ? true : undefined}
          aria-describedby={dirError ? `${id}-dir-error` : undefined}
          onChange={(e) => {
            setDirError(null);
            edit({ dir: e.target.value });
          }}
          className={`${INPUT} mt-1 font-mono`}
        />
        {dirError ? (
          <p id={`${id}-dir-error`} className="mt-1 text-xs text-danger">
            {dirError}
          </p>
        ) : settings.dir_inside_data && !dirty ? (
          <p className="mt-1 text-xs text-warning">
            This folder is on the same disk as Horde's data. Pick another disk
            or a network share so a disk failure doesn't take both.
          </p>
        ) : null}
      </div>
      <div className="flex flex-wrap items-end gap-4">
        <div>
          <span className="block text-xs text-muted">How often</span>
          <ThemedSelect
            aria-label="How often"
            value={form.frequency}
            options={FREQUENCY_OPTIONS}
            onChange={(frequency) => edit({ frequency })}
            className="mt-1 w-36"
          />
        </div>
        <div>
          <span className="block text-xs text-muted">At (server time)</span>
          <ThemedSelect
            aria-label="Time of day"
            value={String(form.hour)}
            options={HOUR_OPTIONS}
            onChange={(hour) => edit({ hour: Number(hour) })}
            className="mt-1 w-28"
          />
        </div>
        <div>
          <label htmlFor={`${id}-keep`} className="block text-xs text-muted">
            Backups to keep
          </label>
          <input
            id={`${id}-keep`}
            type="number"
            min={1}
            max={KEEP_MAX}
            value={form.keep}
            aria-invalid={parseKeep(form.keep) === null || undefined}
            onChange={(e) => edit({ keep: e.target.value })}
            className={`${INPUT_COMPACT} mt-1`}
          />
        </div>
      </div>
      <div>
        <span className="block text-xs text-muted">Videos</span>
        <ThemedSelect
          aria-label="Videos in each backup"
          value={form.media}
          options={MEDIA_OPTIONS}
          onChange={(media) => edit({ media })}
          className="mt-1 w-full max-w-sm"
        />
        <p className="mt-1 text-xs text-muted">
          {form.media === "none"
            ? `Leaves out videos that can't be downloaded again, such as files you imported. Choose “${formatModeLabel("unrecoverable")}” to include them.`
            : "Video files go to a media folder beside the backups. Each run copies only new or changed files."}
        </p>
      </div>
      <div className="space-y-2">
        <label className="flex items-center gap-3 text-sm text-gray-200">
          <input
            type="checkbox"
            checked={form.protect}
            onChange={(e) =>
              edit({
                protect: e.target.checked,
                changing: false,
                first: "",
                second: "",
              })
            }
          />
          Protect with a passphrase
        </label>
        {form.protect && settings.passphrase_set && !form.changing ? (
          <p className="text-xs text-muted">
            A passphrase is set.{" "}
            <button
              type="button"
              className={button("quiet", "xs")}
              onClick={() => edit({ changing: true })}
            >
              Change it
            </button>
          </p>
        ) : null}
        {typing ? (
          <PassphraseFields
            first={form.first}
            second={form.second}
            onFirst={(first) => edit({ first })}
            onSecond={(second) => edit({ second })}
          />
        ) : null}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          className={button("primary", "sm")}
          disabled={!dirty || !body || save.isPending}
          onClick={() => void submit()}
        >
          {save.isPending ? "Saving…" : "Save"}
        </button>
        {dirty ? (
          <button
            type="button"
            className={button("quiet", "sm")}
            disabled={save.isPending}
            onClick={() => {
              setDraft(null);
              setDirError(null);
            }}
          >
            Cancel
          </button>
        ) : null}
        <button
          type="button"
          className={button("secondary", "sm")}
          disabled={dirty || !!status.data?.running || runNow.isPending}
          title={dirty ? "Save the settings first" : undefined}
          onClick={() => void backUpNow()}
        >
          Back up now
        </button>
      </div>
      <LastRun status={status.data} />
    </div>
  );
}
