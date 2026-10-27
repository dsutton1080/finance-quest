import { useCallback, useState } from "react";
import { usePlaidLink } from "react-plaid-link";
import { createLinkToken, exchangePublicToken } from "../lib/api";

function LinkFlow({
  token,
  updateMode,
  personId,
  onDone,
  onClose,
}: {
  token: string;
  updateMode: boolean;
  personId: number;
  onDone: () => void;
  onClose: () => void;
}) {
  const onSuccess = useCallback(
    async (publicToken: string) => {
      // Update mode re-authorizes the existing Item; no exchange needed.
      if (!updateMode) await exchangePublicToken(publicToken, personId);
      onDone();
    },
    [updateMode, personId, onDone],
  );

  const { open, ready } = usePlaidLink({
    token,
    onSuccess,
    onExit: onClose,
  });

  if (ready) open();
  return null;
}

export default function PlaidLinkLauncher({
  itemId,
  label,
  confirmProduction,
  personId = 1,
  personName,
  onDone,
}: {
  itemId?: string;
  label: string;
  confirmProduction?: boolean;
  /** owner of a newly linked institution */
  personId?: number;
  personName?: string;
  onDone: () => void;
}) {
  const [token, setToken] = useState<string | null>(null);
  const [updateMode, setUpdateMode] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function start() {
    if (
      confirmProduction &&
      !window.confirm(
        `This connects a REAL institution${personName ? ` for ${personName}` : ""} and consumes 1 of 10 permanent Plaid Trial Items. Continue?`,
      )
    )
      return;
    setBusy(true);
    setError(null);
    try {
      const r = await createLinkToken(itemId);
      setUpdateMode(r.update_mode);
      setToken(r.link_token);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="inline-flex flex-col gap-1">
      <button
        onClick={start}
        disabled={busy || token !== null}
        className="rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
      >
        {busy ? "Preparing…" : label}
      </button>
      {error && <span className="text-xs text-red-400">{error}</span>}
      {token && (
        <LinkFlow
          token={token}
          updateMode={updateMode}
          personId={personId}
          onDone={() => {
            setToken(null);
            onDone();
          }}
          onClose={() => setToken(null)}
        />
      )}
    </span>
  );
}
