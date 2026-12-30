import { useId } from "react";

/**
 * One setting per account, applied on every device the account saves videos
 * to for offline viewing: on lets the other accounts on that device watch them;
 * off keeps them private to the account (its password unlocks them offline).
 */
export default function ShareDownloadsField({
  checked,
  onChange,
  disabled = false,
  own = false,
  pending = false,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  /** Your own account: "my downloads" rather than "this account's". */
  own?: boolean;
  /** Unticked, but still shared until the password below is confirmed. */
  pending?: boolean;
}) {
  const hintId = useId();
  return (
    <div className="mb-3">
      <label className="flex items-start gap-2 text-sm text-gray-200">
        <input
          type="checkbox"
          className="mt-1"
          checked={checked}
          disabled={disabled}
          aria-describedby={hintId}
          onChange={(e) => onChange(e.target.checked)}
        />
        <span>
          {own
            ? "Let other accounts on a shared device watch videos I save there"
            : "Let other accounts on a shared device watch videos this account saves there"}
        </span>
      </label>
      <p id={hintId} className="mt-1 pl-6 text-xs text-muted">
        {pending && (
          <span className="block text-warning">
            Not private yet: enter your password, then press “Keep my downloads
            private”.
          </span>
        )}
        {checked
          ? "Applies on every device. Anyone signed in on that device can watch them, even offline."
          : own
            ? "Applies on every device. Other accounts cannot watch your saved videos there; your password unlocks them offline. Administrators see your downloads in the download list."
            : "Applies on every device. Other accounts cannot watch its saved videos there; its password unlocks them offline. Administrators see its downloads in the download list."}
      </p>
    </div>
  );
}
