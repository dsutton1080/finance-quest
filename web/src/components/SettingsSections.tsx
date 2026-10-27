import { displayName } from "../lib/display";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Account,
  Item,
  deleteItem,
  getAllAccounts,
  putBusinessLabel,
  putPerson,
  setAccountBusiness,
  setAccountOwner,
  setItemOwner,
  snapshotNow,
  syncNow,
} from "../lib/api";
import { Owner, usePeople } from "../lib/people";
import {
  connectionNeedsAttention,
  failedOperations,
  syncLabel,
} from "../lib/settings";
import PlaidLinkLauncher from "./PlaidLinkLauncher";
import Sheet from "./Sheet";
import {
  ActionFeedback,
  Chevron,
  LoadingRows,
  ReadFailure,
  SettingsPanel,
  buttonClass,
  fieldClass,
  saveClass,
  useSettingsAction,
  useSettingsRead,
} from "./SettingsUI";

function OwnerSelect({
  value,
  onChange,
  label,
  disabled = false,
}: {
  value: number;
  onChange: (id: number) => void;
  label: string;
  disabled?: boolean;
}) {
  const { people } = usePeople();
  return (
    <select
      aria-label={label}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(Number(e.target.value))}
      className={fieldClass}
    >
      {people.map((p) => (
        <option key={p.id} value={p.id}>
          {p.name}
        </option>
      ))}
    </select>
  );
}
export function ConnectionsSettings({
  items,
  error,
  reload,
}: {
  items: Item[] | undefined;
  error: string;
  reload: () => void;
}) {
  const { people, view, me, person } = usePeople();
  const accounts = useSettingsRead(getAllAccounts);
  const [filter, setFilter] = useState(0),
    [adding, setAdding] = useState(false),
    [owner, setOwner] = useState((view && view > 0 ? view : me) ?? 1),
    [editing, setEditing] = useState<Account | null>(null);
  const refresh = () => {
    accounts.retry();
    reload();
  };
  return (
    <>
      <SettingsPanel>
        <p className="text-xs leading-5 text-slate-400">
          All household connections are managed here, including personal and
          business accounts.
        </p>
        <div className="mt-3 grid gap-2 min-[360px]:grid-cols-2">
          <label className="text-xs text-slate-400">
            Show connections
            <select
              aria-label="Filter connections by owner"
              value={filter}
              onChange={(e) => setFilter(Number(e.target.value))}
              className={fieldClass}
            >
              <option value={0}>All people</option>
              {people.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <button
            className={`${buttonClass} self-end`}
            onClick={() => setAdding(true)}
          >
            Add institution
          </button>
        </div>
      </SettingsPanel>
      {error ? (
        <ReadFailure error={error} retry={reload} />
      ) : !items ? (
        <LoadingRows label="connections" />
      ) : items.length === 0 ? (
        <SettingsPanel>
          <p className="text-sm text-slate-400">
            No institutions connected yet.
          </p>
        </SettingsPanel>
      ) : (
        people
          .filter((p) => !filter || p.id === filter)
          .map((p) => {
            const mine = items.filter((i) => i.person_id === p.id);
            if (!mine.length)
              return filter ? (
                <p key={p.id} className="py-3 text-sm text-slate-400">
                  No connections for {p.name}.
                </p>
              ) : null;
            return (
              <section key={p.id} aria-label={`${p.name} connections`}>
                <h2 className="mb-2 flex items-center gap-2 text-sm font-medium">
                  <Owner id={p.id} />
                  <span className="text-xs text-slate-400">
                    {mine.length} institution{mine.length === 1 ? "" : "s"}
                  </span>
                </h2>
                <div className="space-y-2">
                  {mine.map((item) => (
                    <details
                      key={item.item_id}
                      className="settings-bank settings-panel !py-0"
                      data-item-id={item.item_id}
                    >
                      <summary className="flex min-h-16 cursor-pointer items-center gap-3 py-3">
                        <span
                          aria-hidden="true"
                          className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-slate-800 text-sm text-emerald-200"
                        >
                          {(item.institution_name || "Bank").charAt(0)}
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block text-sm font-medium leading-5">
                            {item.institution_name || "Bank"}
                          </span>
                          <span className="mt-1 block text-xs text-slate-400">
                            {item.accounts} account
                            {item.accounts === 1 ? "" : "s"} ·{" "}
                            <span
                              className={
                                connectionNeedsAttention(item)
                                  ? "text-amber-200"
                                  : "text-emerald-300"
                              }
                            >
                              {connectionNeedsAttention(item)
                                ? "Needs attention"
                                : item.last_sync_at
                                  ? "Connected"
                                  : "Awaiting sync"}
                            </span>
                          </span>
                        </span>
                        <Chevron />
                      </summary>
                      <BankDetails
                        item={item}
                        accounts={accounts.data?.accounts}
                        accountsError={accounts.error}
                        retryAccounts={accounts.retry}
                        onEdit={setEditing}
                        onSaved={refresh}
                      />
                    </details>
                  ))}
                </div>
              </section>
            );
          })
      )}
      {adding && (
        <Sheet title="Add institution" onClose={() => setAdding(false)}>
          <p className="mb-4 text-sm leading-6 text-slate-300">
            Choose whose institution to connect.
          </p>
          <label className="block text-sm text-slate-400">
            Owner
            <OwnerSelect
              value={owner}
              onChange={setOwner}
              label="Owner of the new institution"
            />
          </label>
          <div className="mt-4">
            <PlaidLinkLauncher
              label="Connect institution"
              confirmProduction
              personId={owner}
              personName={person(owner)?.name}
              onDone={() => {
                setAdding(false);
                refresh();
              }}
            />
          </div>
          <p className="mt-4 text-xs leading-5 text-slate-400">
            A new production connection consumes a permanent Plaid Trial Item.
            Reconnect an existing bank from its connection details.
          </p>
        </Sheet>
      )}
      {editing && (
        <AccountSettings
          key={editing.account_id}
          account={editing}
          onClose={() => setEditing(null)}
          onSaved={accounts.retry}
        />
      )}
    </>
  );
}
function BankDetails({
  item,
  accounts,
  accountsError,
  retryAccounts,
  onEdit,
  onSaved,
}: {
  item: Item;
  accounts: Account[] | undefined;
  accountsError: string;
  retryAccounts: () => void;
  onEdit: (a: Account) => void;
  onSaved: () => void;
}) {
  const [owner, setOwner] = useState(item.person_id);
  const action = useSettingsAction();
  useEffect(() => setOwner(item.person_id), [item.person_id]);
  async function remove() {
    if (
      !window.confirm(
        `Remove ${item.institution_name || "this institution"} and all its local accounts, transactions and balance history?${item.environment === "production" ? " This does not free a permanent Plaid Trial Item slot." : ""}`,
      )
    )
      return;
    if (await action.run(() => deleteItem(item.item_id), "Connection removed."))
      onSaved();
  }
  return (
    <div className="border-t border-slate-800 pb-3 pt-3">
      <p className="text-xs leading-5 text-slate-400">
        Last sync: {syncLabel(item.last_sync_at)} ·{" "}
        {item.last_sync_status ?? "not run"}
      </p>
      {item.error_code && (
        <p className="mt-1 break-words text-xs text-amber-200">
          {item.error_code}
        </p>
      )}
      {item.status !== "ok" && (
        <div className="mt-3">
          <PlaidLinkLauncher
            itemId={item.item_id}
            label="Reconnect"
            onDone={onSaved}
          />
        </div>
      )}
      {item.last_sync_status && item.last_sync_status !== "ok" && (
        <p className="mt-2 text-xs text-amber-200">
          The last sync failed. Review the connection or try Sync transactions
          in Advanced settings.
        </p>
      )}
      <h3 className="mt-4 text-xs font-medium text-slate-400">Accounts</h3>
      {accountsError ? (
        <ReadFailure error={accountsError} retry={retryAccounts} />
      ) : !accounts ? (
        <LoadingRows label="accounts" />
      ) : (
        <ul className="mt-1 divide-y divide-slate-800">
          {accounts
            .filter((a) => a.item_id === item.item_id)
            .map((a) => (
              <li key={a.account_id}>
                <button
                  data-account-id={a.account_id}
                  onClick={() => onEdit(a)}
                  className="flex w-full items-center gap-2 py-3 text-left"
                >
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm leading-5">{displayName(a.name)}</span>
                    <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-400">
                      <span>····{a.mask ?? "????"}</span>
                      <Owner id={a.person_id} />
                      <span className={a.is_business ? "text-sky-300" : ""}>
                        {a.is_business ? "Business" : "Personal"}
                        {a.hidden ? " · Hidden" : ""}
                      </span>
                    </span>
                  </span>
                  <Chevron />
                </button>
              </li>
            ))}
        </ul>
      )}
      <details className="mt-2 border-t border-slate-800">
        <summary className="flex min-h-11 cursor-pointer items-center text-xs text-slate-400">
          Connection actions
        </summary>
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            if (
              await action.run(
                () => setItemOwner(item.item_id, owner),
                "Institution owner updated.",
              )
            )
              onSaved();
          }}
        >
          <fieldset disabled={action.busy}>
            <label className="block text-xs text-slate-400">
              Institution owner
              <OwnerSelect
                value={owner}
                onChange={setOwner}
                label={`Owner of ${item.institution_name || "institution"}`}
              />
            </label>
            <p className="my-2 text-xs leading-5 text-slate-400">
              Saving moves this institution and all its accounts to the selected
              person.
            </p>
            <button
              disabled={action.busy || owner === item.person_id}
              className={buttonClass}
            >
              Save institution owner
            </button>
          </fieldset>
        </form>
        <button
          disabled={action.busy}
          onClick={() => void remove()}
          className="mt-3 min-h-11 rounded-lg px-3 text-sm text-red-300 hover:bg-slate-800"
        >
          Remove institution
        </button>
        <p className="mt-1 text-xs text-slate-400">
          Environment: {item.environment}. Removing deletes its local data.
        </p>
      </details>
      <ActionFeedback {...action} />
    </div>
  );
}
function AccountSettings({
  account: a,
  onClose,
  onSaved,
}: {
  account: Account;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [owner, setOwner] = useState(a.person_id),
    [business, setBusiness] = useState(Boolean(a.is_business)),
    [savedOwner, setSavedOwner] = useState(a.person_id),
    [savedBusiness, setSavedBusiness] = useState(Boolean(a.is_business));
  const action = useSettingsAction();
  return (
    <Sheet title="Account settings" onClose={onClose}>
      <p className="text-sm font-medium leading-6">{displayName(a.name)}</p>
      <p className="mt-1 text-xs text-slate-400">
        {displayName(a.institution_name)} ····{a.mask ?? "????"}
        {a.hidden ? " · Hidden" : ""}
      </p>
      <form
        className="mt-5"
        onSubmit={async (e) => {
          e.preventDefault();
          if (
            await action.run(
              () => setAccountOwner(a.account_id, owner),
              "Account owner saved.",
            )
          ) {
            setSavedOwner(owner);
            onSaved();
          }
        }}
      >
        <fieldset disabled={action.busy}>
          <label className="text-sm text-slate-400">
            Account owner
            <OwnerSelect
              value={owner}
              onChange={setOwner}
              label={`Owner of ${displayName(a.name)}`}
            />
          </label>
          <p className="my-2 text-xs leading-5 text-slate-400">
            Changes this account only. Its transactions follow this owner.
          </p>
          <button
            disabled={action.busy || owner === savedOwner}
            className={saveClass}
          >
            Save account owner
          </button>
        </fieldset>
      </form>
      <form
        className="mt-5 border-t border-slate-700 pt-3"
        onSubmit={async (e) => {
          e.preventDefault();
          if (
            await action.run(
              () => setAccountBusiness(a.account_id, business),
              "Account books saved.",
            )
          ) {
            setSavedBusiness(business);
            onSaved();
          }
        }}
      >
        <fieldset disabled={action.busy}>
          <label className="flex min-h-11 items-center gap-3 text-sm">
            <input
              type="checkbox"
              aria-label={`Business account ${displayName(a.name)} ${a.mask ?? ""}`}
              checked={business}
              onChange={(e) => setBusiness(e.target.checked)}
            />
            Business account
          </label>
          <p className="my-2 text-xs leading-5 text-slate-400">
            Business accounts are excluded from personal balances. Transaction
            overrides take priority over merchant rules, then this account
            default.
          </p>
          <button
            disabled={action.busy || business === savedBusiness}
            className={saveClass}
          >
            Save account books
          </button>
        </fieldset>
      </form>
      <ActionFeedback {...action} />
    </Sheet>
  );
}
const COLORS = [
  { hex: "#d97d22", name: "Orange" },
  { hex: "#7c6cf0", name: "Purple" },
  { hex: "#10b981", name: "Green" },
  { hex: "#e0567a", name: "Pink" },
  { hex: "#3a86e8", name: "Blue" },
  { hex: "#eab308", name: "Yellow" },
];
export function PeopleSettings() {
  const { people, me, setMe } = usePeople();
  const [editing, setEditing] = useState<number | null>(null);
  return (
    <>
      <SettingsPanel title="This device">
        <label className="text-sm text-slate-400">
          This device belongs to
          <select
            aria-label="This device belongs to"
            value={me ?? ""}
            onChange={(e) => setMe(Number(e.target.value))}
            className={fieldClass}
          >
            {me === null && <option value="">Choose a person</option>}
            {people.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <p className="mt-3 text-xs leading-5 text-slate-400">
          This phone opens on that person’s tab. You can still switch to
          anyone’s finances.
        </p>
      </SettingsPanel>
      <SettingsPanel title="Household people">
        <ul className="divide-y divide-slate-800">
          {people.map((p) => (
            <li key={p.id}>
              <button
                onClick={() => setEditing(p.id)}
                className="flex w-full items-center gap-3 py-3 text-left"
              >
                <span
                  aria-hidden="true"
                  className="grid h-9 w-9 shrink-0 place-items-center rounded-full font-semibold"
                  style={{ background: p.color + "22", color: p.color }}
                >
                  {p.name.charAt(0)}
                </span>
                <span className="min-w-0 flex-1 text-sm font-medium">
                  {p.name}
                </span>
                <span className="text-xs text-emerald-300">Edit</span>
                <Chevron />
              </button>
            </li>
          ))}
        </ul>
      </SettingsPanel>
      <details className="settings-panel">
        <summary className="flex min-h-11 cursor-pointer items-center text-sm">
          Set up another phone
        </summary>
        <p className="my-2 text-xs leading-5 text-slate-400">
          Open a person’s link on their phone to choose the default tab.
        </p>
        {people.map((p) => (
          <p key={p.id} className="my-3 text-xs text-slate-300">
            {p.name}
            <code className="mt-1 block break-all text-slate-400">
              {window.location.origin}/?me={p.id}
            </code>
          </p>
        ))}
      </details>
      {editing !== null && (
        <PersonSettings
          key={editing}
          id={editing}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  );
}
function PersonSettings({ id, onClose }: { id: number; onClose: () => void }) {
  const { person, reload } = usePeople();
  const original = person(id)!;
  const [name, setName] = useState(original.name),
    [color, setColor] = useState(original.color);
  const action = useSettingsAction();
  return (
    <Sheet title={`Edit ${displayName(original.name)}`} onClose={onClose}>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (await action.run(() => putPerson(id, name.trim(), color))) {
            reload();
            onClose();
          }
        }}
      >
        <fieldset disabled={action.busy}>
          <label className="block text-sm text-slate-400">
            Name
            <input
              required
              maxLength={24}
              aria-label={`Name for ${displayName(original.name)}`}
              value={name}
              onChange={(e) => setName(e.target.value)}
              className={fieldClass}
            />
          </label>
          <fieldset className="my-4">
            <legend className="text-sm text-slate-400">Color</legend>
            <div
              className="mt-2 grid grid-cols-6 gap-1"
              role="group"
              aria-label={`Color for ${displayName(original.name)}`}
            >
              {COLORS.map((c) => (
                <button
                  type="button"
                  key={c.hex}
                  aria-label={`${c.name} color`}
                  aria-pressed={color === c.hex}
                  onClick={() => setColor(c.hex)}
                  className={`grid min-h-11 min-w-11 place-items-center rounded-lg ${color === c.hex ? "ring-2 ring-emerald-300" : ""}`}
                >
                  <span
                    aria-hidden="true"
                    className="h-6 w-6 rounded-full"
                    style={{ background: c.hex }}
                  />
                </button>
              ))}
            </div>
          </fieldset>
          <button
            disabled={
              action.busy ||
              !name.trim() ||
              (name.trim() === original.name && color === original.color)
            }
            className={saveClass}
          >
            {action.busy ? "Saving…" : "Save person"}
          </button>
        </fieldset>
      </form>
      <ActionFeedback {...action} />
    </Sheet>
  );
}
export function BusinessSettings() {
  const { businessLabel, reload } = usePeople();
  const [name, setName] = useState(businessLabel);
  const action = useSettingsAction();
  return (
    <SettingsPanel title="Business name">
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          if (
            await action.run(
              () => putBusinessLabel(name.trim()),
              "Business name saved.",
            )
          )
            reload();
        }}
      >
        <fieldset disabled={action.busy}>
          <label className="text-sm text-slate-400">
            Name shown on both phones
            <input
              aria-label="Business name"
              required
              maxLength={24}
              value={name}
              onChange={(e) => setName(e.target.value)}
              className={fieldClass}
            />
          </label>
          <button
            disabled={
              action.busy || !name.trim() || name.trim() === businessLabel
            }
            className={`${saveClass} mt-3`}
          >
            {action.busy ? "Saving…" : "Save business name"}
          </button>
        </fieldset>
      </form>
      <ActionFeedback {...action} />
      <p className="mt-4 text-xs leading-5 text-slate-400">
        Both people share this business. Assign business accounts in Bank
        connections.
      </p>
      <Link
        to="/settings?section=connections"
        className="mt-2 inline-flex min-h-11 items-center text-sm text-emerald-300"
      >
        Manage business accounts →
      </Link>
    </SettingsPanel>
  );
}
export function SyncSettings() {
  const action = useSettingsAction();
  return (
    <SettingsPanel title="Sync & snapshots">
      <p className="mb-4 text-sm leading-6 text-slate-300">
        Transactions sync automatically four times daily. Balance history is
        recorded nightly at 1:20 AM.
      </p>
      <div className="space-y-4">
        <div>
          <button
            disabled={action.busy}
            onClick={() =>
              void action.run(async () => {
                const result = await syncNow();
                const failed = failedOperations(result);
                if (failed)
                  throw new Error(
                    `${failed} bank sync${failed === 1 ? "" : "s"} failed. Review Bank connections before retrying.`,
                  );
              }, "Transaction sync finished.")
            }
            className={buttonClass}
          >
            {action.busy ? "Working…" : "Sync transactions now"}
          </button>
          <p className="mt-2 text-xs leading-5 text-slate-400">
            Requests the latest transactions from your connected banks.
          </p>
        </div>
        <div className="border-t border-slate-800 pt-4">
          <button
            disabled={action.busy}
            onClick={() =>
              void action.run(async () => {
                const result = await snapshotNow();
                const failed = failedOperations(result);
                if (failed)
                  throw new Error(
                    `Snapshot saved, but ${failed} balance refresh${failed === 1 ? "" : "es"} failed. Some balances may be stale.`,
                  );
              }, "Balance snapshot saved.")
            }
            className={buttonClass}
          >
            Take balance snapshot
          </button>
          <p className="mt-2 text-xs leading-5 text-slate-400">
            Refreshes bank balances and saves today’s net-worth snapshot.
          </p>
        </div>
      </div>
      <ActionFeedback {...action} />
    </SettingsPanel>
  );
}
