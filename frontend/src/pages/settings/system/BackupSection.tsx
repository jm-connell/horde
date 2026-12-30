import { useState } from "react";
import { useLastRestore } from "../../../queries/backup";
import { useSettingsPage } from "../context";
import { PANEL_BTN, SUBHEAD } from "../constants";
import { Section } from "../ui";
import AutomaticBackups from "./AutomaticBackups";
import CreateBackupDialog from "./CreateBackupDialog";
import LastRestoreReport from "./LastRestoreReport";
import RestorePanel from "./RestorePanel";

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
          "passphrase",
          "automatic backups",
          "folder",
          "network share"
        )
      }
    >
      <div className="space-y-6">
        <div>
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
