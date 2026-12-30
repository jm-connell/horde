import { useState } from "react";
import { api } from "../../api";
import { describeError } from "../../apiErrors";
import { useAuth } from "../../context/AuthContext";
import { useConfirm } from "../../context/ConfirmContext";
import { useSearch } from "../../context/SearchContext";
import { useMetadataResync } from "../../hooks/useMetadataResync";
import { useUpdateAppSettings } from "../../queries/app";
import {
  dataOrNull,
  useChannelCatalogStatus,
  useMetadataSyncStatus,
  useSystemStats,
} from "../../queries/status";
import type { AppSettings } from "../../types";
import { useSettingsPage } from "./context";
import { useLoadedAppSettings } from "./useLoadedAppSettings";

/** State, polling and saves of the Library tab (display, catalog, metadata sync). */
export function useLibraryState() {
  const { update, showToast, showError } = useSettingsPage();
  const saveAppSettings = useUpdateAppSettings();
  const confirm = useConfirm();
  const { setYoutubeVideoSearch } = useSearch();
  const [expiryInput, setExpiryInput] = useState<string>("");
  const [catalogMaxInput, setCatalogMaxInput] = useState<string>("1000");
  const [syncIntervalInput, setSyncIntervalInput] = useState<string>("24");
  const resync = useMetadataResync();
  const [metadataSyncFields, setMetadataSyncFields] = useState<string[]>([
    "all",
  ]);
  const [appSettings, setAppSettings] = useLoadedAppSettings((s) => {
    setExpiryInput(String(s.progress_expiry_days));
    setCatalogMaxInput(String(s.channel_catalog_max_videos ?? 1000));
    setSyncIntervalInput(String(s.metadata_sync_interval_hours ?? 24));
  });

  // The metadata section and the compatibility picker are for administrators.
  const { isAdmin } = useAuth();
  const metadataSyncStatus =
    useMetadataSyncStatus({ interval: 5000, enabled: isAdmin }).data ?? null;
  const systemStats = dataOrNull(
    useSystemStats({ interval: false, enabled: isAdmin })
  );
  // Not shown here, but a catalog setting change refreshes the status the
  // System tab reads.
  const catalogStatusQuery = useChannelCatalogStatus({ enabled: false });
  const refreshCatalogStatus = () => {
    void catalogStatusQuery.refetch();
  };

  const saveExpiry = async () => {
    const days = parseInt(expiryInput, 10);
    if (isNaN(days) || days < 1 || days > 365) return;
    const updated = await saveAppSettings({ progress_expiry_days: days }).catch(
      (err) => {
        showError(`Could not save setting: ${describeError(err)}`);
        return null;
      }
    );
    if (updated) {
      setAppSettings(updated);
      update({ progressExpiryDays: updated.progress_expiry_days });
    }
  };

  const saveCatalogSettings = async (
    patch: Partial<
      Pick<
        AppSettings,
        | "channel_catalog_enabled"
        | "channel_catalog_max_videos"
        | "metadata_sync_interval_hours"
        | "direct_youtube_search"
        | "youtube_video_search"
        | "discovery_enabled"
        | "discovery_household"
        | "comments_enabled"
      >
    >
  ) => {
    const updated = await saveAppSettings(patch).catch((err) => {
      showError(`Could not save setting: ${describeError(err)}`);
      return null;
    });
    if (updated) {
      setAppSettings(updated);
      setCatalogMaxInput(String(updated.channel_catalog_max_videos ?? 1000));
      setSyncIntervalInput(String(updated.metadata_sync_interval_hours ?? 24));
      if (patch.youtube_video_search != null) {
        setYoutubeVideoSearch(
          updated.youtube_video_search ?? patch.youtube_video_search
        );
      }
      refreshCatalogStatus();
    }
  };

  const saveMediaSidecars = async (on: boolean) => {
    const updated = await saveAppSettings({ media_server_sidecars: on }).catch(
      (err) => {
        showError(`Could not save setting: ${describeError(err)}`);
        return null;
      }
    );
    if (!updated) return;
    setAppSettings(updated);
    if (on) {
      showToast(
        "Writing media-server files in the background. Progress is under System, Background activity."
      );
    }
  };

  const removeMediaSidecars = async () => {
    const ok = await confirm({
      title: "Remove media-server files?",
      body: "Delete every .nfo file and -thumb.jpg Horde wrote next to your videos. The videos themselves are not touched.",
      confirmLabel: "Remove files",
      danger: true,
    });
    if (!ok) return;
    try {
      await api.removeMediaSidecars();
      showToast(
        "Removing media-server files in the background. Progress is under System, Background activity."
      );
    } catch (err) {
      showError(`Could not remove the files: ${describeError(err)}`);
    }
  };

  const resyncAllMetadata = async () => {
    if (resync.syncing) return;
    const fields =
      metadataSyncFields.includes("all") || metadataSyncFields.length === 0
        ? ["all"]
        : metadataSyncFields;
    const label = fields.includes("all") ? "all metadata" : fields.join(", ");
    const ok = await confirm({
      title: "Resync metadata?",
      body: `Resync ${label} for all videos with a source URL?`,
      confirmLabel: "Resync",
    });
    if (!ok) return;
    await resync.start(undefined, fields);
  };

  const toggleSyncField = (field: string) => {
    setMetadataSyncFields((prev) => {
      if (field === "all") return ["all"];
      const withoutAll = prev.filter((f) => f !== "all");
      if (withoutAll.includes(field)) {
        const next = withoutAll.filter((f) => f !== field);
        return next.length === 0 ? ["all"] : next;
      }
      return [...withoutAll, field];
    });
  };

  return {
    appSettings,
    catalogMaxInput,
    setCatalogMaxInput,
    syncIntervalInput,
    setSyncIntervalInput,
    saveCatalogSettings,
    saveMediaSidecars,
    removeMediaSidecars,
    metadataSyncFields,
    toggleSyncField,
    resyncAllMetadata,
    metadataSyncing: resync.syncing || !!metadataSyncStatus?.running,
    metadataSyncStatus,
    expiryInput,
    setExpiryInput,
    saveExpiry,
    systemStats,
  };
}
