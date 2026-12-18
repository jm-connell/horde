import { useState } from "react";
import { api } from "../api";
import {
  AuthCard,
  AUTH_PRIMARY,
  Field,
  FormError,
} from "../components/auth/AuthForm";
import { button } from "../components/buttons";
import { clearLocalSettings } from "../hooks/useSettings";
import { deviceAccounts } from "../offline/accounts";
import RestorePanel from "./settings/system/RestorePanel";

/**
 * First visit: nobody can sign in yet, so the visitor creates the administrator.
 * On a brand-new install this is step 1 of the setup wizard; on an install that
 * predates accounts it stands alone and the existing watch history moves here.
 * Someone moving from another Horde restores a backup here instead.
 */
export default function CreateAdminPage({
  wizard,
  onCreated,
}: {
  wizard: boolean;
  onCreated: () => Promise<void>;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [restoring, setRestoring] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (password !== repeat) {
      setError("The two passwords don’t match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { user } = await api.bootstrapAdmin(username.trim(), password);
      await deviceAccounts.record(user, password);
      clearLocalSettings();
      await onCreated();
    } catch (err) {
      setBusy(false);
      setError(
        err instanceof Error ? err.message : "Could not create the account."
      );
    }
  };

  if (restoring) {
    return (
      <AuthCard title="Restore from a backup">
        <p className="mb-5 text-sm text-gray-400">
          The accounts, settings, playlists and history come back from the
          backup. Its videos can be downloaded again afterwards.
        </p>
        <RestorePanel firstRun />
        <button
          type="button"
          className={`${button("quiet", "sm")} mt-5`}
          onClick={() => setRestoring(false)}
        >
          Create a new account instead
        </button>
      </AuthCard>
    );
  }

  return (
    <AuthCard
      title="Create the admin account"
      eyebrow={wizard ? "Setup · Step 1" : undefined}
    >
      <p className="mb-5 text-sm text-gray-400">
        {wizard
          ? "Horde asks everyone to sign in. Start with your own administrator account; you can add other people afterwards."
          : "Horde now asks everyone to sign in. Create the administrator account to continue. Your existing watch history will be kept under it."}
      </p>
      <form onSubmit={submit}>
        <Field
          label="Username"
          value={username}
          onChange={setUsername}
          autoComplete="username"
          focusOnMount
        />
        <Field
          label="Password"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
          strength
        />
        <Field
          label="Repeat password"
          type="password"
          value={repeat}
          onChange={setRepeat}
          autoComplete="new-password"
        />
        <FormError message={error} />
        <button type="submit" disabled={busy} className={AUTH_PRIMARY}>
          {busy ? "Creating…" : "Create account"}
        </button>
      </form>
      <button
        type="button"
        className={`${button("quiet", "sm")} mt-4 w-full`}
        onClick={() => setRestoring(true)}
      >
        Moving from another Horde? Restore from a backup
      </button>
    </AuthCard>
  );
}
