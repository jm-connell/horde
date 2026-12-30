import { useState } from "react";
import { api, triggerBrowserDownload } from "../../../api";
import { describeError } from "../../../apiErrors";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { useBackupEstimate } from "../../../queries/backup";
import type { BackupMode } from "../../../types";
import { useSettingsPage } from "../context";
import {
  describeEstimate,
  formatBackupSize,
  formatModeLabel,
  noVideosHint,
  passphraseReady,
} from "./backupFormat";
import PassphraseFields from "./PassphraseFields";

const MODES: { mode: BackupMode; hint?: string }[] = [
  { mode: "none" },
  {
    mode: "unrecoverable",
    hint: "Imported files with no link to download them from again.",
  },
  { mode: "all", hint: "Every video file in the library." },
];

/** Choose what goes in a backup, then download it. */
export default function CreateBackupDialog({
  onClose,
}: {
  onClose: () => void;
}) {
  const { showToast, showError } = useSettingsPage();
  const estimate = useBackupEstimate();
  const [mode, setMode] = useState<BackupMode>("none");
  const [protect, setProtect] = useState(false);
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const [busy, setBusy] = useState(false);
  const ready = !protect || passphraseReady(first, second);

  const download = async () => {
    if (!ready || busy) return;
    setBusy(true);
    try {
      const url = await api.backupDownloadUrl(mode, protect ? first : null);
      // Not a navigation, which the dialog closing (its history entry goes)
      // would call off.
      triggerBrowserDownload(url);
      showToast("Your backup is downloading");
      onClose();
    } catch (err) {
      setBusy(false);
      showError(`Could not create the backup: ${describeError(err)}`);
    }
  };

  const all = estimate.data?.all;
  return (
    <ConfirmDialog
      title="Create a backup"
      body="One file with the accounts, settings, playlists, subscriptions, watch history, notes and tags. Restore it on another Horde to carry on there."
      confirmLabel="Download"
      busy={busy}
      busyLabel="Preparing…"
      confirmDisabled={!ready}
      onCancel={onClose}
      onConfirm={() => void download()}
    >
      <fieldset className="mt-4 space-y-2" disabled={busy}>
        <legend className="text-xs font-semibold uppercase tracking-wider text-gray-400">
          Videos
        </legend>
        {MODES.map(({ mode: value, hint }) => {
          const est = estimate.data?.[value];
          const loses =
            value === "none" && !!estimate.data?.unrecoverable.videos;
          return (
            <label
              key={value}
              className="flex cursor-pointer items-start gap-3 text-sm text-gray-200"
            >
              <input
                type="radio"
                name="backup-mode"
                className="mt-1"
                value={value}
                checked={mode === value}
                onChange={() => setMode(value)}
              />
              <span>
                {formatModeLabel(value)}
                <span className="block text-xs text-muted">
                  <span className={loses ? "text-warning" : undefined}>
                    {hint ?? noVideosHint(estimate.data)}
                  </span>{" "}
                  {est
                    ? describeEstimate(est)
                    : estimate.isError
                      ? ""
                      : "Working out the size…"}
                </span>
              </span>
            </label>
          );
        })}
      </fieldset>
      {mode === "all" && all ? (
        <p className="mt-2 text-xs text-warning">
          This copies every video file into the backup: about{" "}
          {formatBackupSize(all.bytes)}. Most backups don't need this.
        </p>
      ) : null}
      <label className="mt-4 flex items-center gap-3 text-sm text-gray-200">
        <input
          type="checkbox"
          checked={protect}
          disabled={busy}
          onChange={(e) => setProtect(e.target.checked)}
        />
        Protect with a passphrase
      </label>
      {protect ? (
        <div className="mt-3">
          <PassphraseFields
            first={first}
            second={second}
            onFirst={setFirst}
            onSecond={setSecond}
            disabled={busy}
          />
        </div>
      ) : (
        <p className="mt-2 text-xs text-muted">
          Without a passphrase, treat the file like a password: it holds
          everyone's sign-in details.
        </p>
      )}
    </ConfirmDialog>
  );
}
