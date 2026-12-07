import { useState } from "react";
import { useLastRestore } from "../../../queries/backup";
import { useSettingsPage } from "../context";
import { PANEL_BTN } from "../constants";
import { Section } from "../ui";
import AutomaticBackups from "./AutomaticBackups";
import CreateBackupDialog from "./CreateBackupDialog";
import LastRestoreReport from "./LastRestoreReport";
import RestorePanel from "./RestorePanel";

const SUBHEAD =
  "mb-2 text-xs font-semibold uppercase tracking-wider text-muted";

/** Settings → System → Backup: create, schedule and restore backups. */
export default function BackupSection() {
  const { match } = useSettingsPage();
  const [creating, setCreating] = useState(false);
  const last = useLastRestore();

  return (
    <Section
      anchor="backup"
      title="Backup"
      hidden={
        !match(
          "backup",
          "restore",
          "export",
          "import",
          "move",
          "migrate",
          "passphrase"
        )
      }
    >
      <p className="mb-4 max-w-2xl text-xs text-muted">
        A backup holds the accounts, settings, playlists, subscriptions, watch
        history, notes and tags. Restore it on a new Horde and the library comes
        back, ready to download its videos again.
      </p>
      <div className="space-y-6">
        <div>
          <h3 className={SUBHEAD}>Create a backup</h3>
          <button
            type="button"
            className={PANEL_BTN}
            onClick={() => setCreating(true)}
          >
            Create backup…
          </button>
        </div>
        <div>
          <h3 className={SUBHEAD}>Automatic backups</h3>
          <AutomaticBackups />
        </div>
        <div>
          <h3 className={SUBHEAD}>Restore</h3>
          <RestorePanel firstRun={false} />
        </div>
        {last.data ? (
          <div>
            <h3 className={SUBHEAD}>Last restore</h3>
            <LastRestoreReport />
          </div>
        ) : null}
      </div>
      {creating ? (
        <CreateBackupDialog onClose={() => setCreating(false)} />
      ) : null}
    </Section>
  );
}
