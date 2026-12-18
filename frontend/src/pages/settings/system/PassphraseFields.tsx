import { useId } from "react";
import { INPUT } from "../constants";

/** The passphrase typed twice, with the warning that it can't be recovered. */
export default function PassphraseFields({
  first,
  second,
  onFirst,
  onSecond,
  disabled = false,
}: {
  first: string;
  second: string;
  onFirst: (value: string) => void;
  onSecond: (value: string) => void;
  disabled?: boolean;
}) {
  const id = useId();
  const mismatch = second.length > 0 && first !== second;
  return (
    <div className="space-y-2">
      <div>
        <label htmlFor={`${id}-1`} className="block text-xs text-muted">
          Passphrase
        </label>
        <input
          id={`${id}-1`}
          type="password"
          autoComplete="new-password"
          value={first}
          disabled={disabled}
          onChange={(e) => onFirst(e.target.value)}
          className={`${INPUT} mt-1`}
        />
      </div>
      <div>
        <label htmlFor={`${id}-2`} className="block text-xs text-muted">
          Passphrase again
        </label>
        <input
          id={`${id}-2`}
          type="password"
          autoComplete="new-password"
          value={second}
          disabled={disabled}
          aria-invalid={mismatch || undefined}
          aria-describedby={`${id}-warn`}
          onChange={(e) => onSecond(e.target.value)}
          className={`${INPUT} mt-1`}
        />
      </div>
      {mismatch ? (
        <p className="text-xs text-danger" role="alert">
          The passphrases don't match.
        </p>
      ) : null}
      <p id={`${id}-warn`} className="text-xs text-warning">
        Without this passphrase the backup can't be restored. Horde can't
        recover it.
      </p>
    </div>
  );
}
