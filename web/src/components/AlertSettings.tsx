import { ReactNode, useEffect, useState } from "react";
import {
  AlertPreference,
  generateTopic,
  getAlertSettings,
  saveAlertPreference,
  testAlert,
} from "../lib/api";
import { validNotificationTopic } from "../lib/settings";
import { usePeople } from "../lib/people";
import {
  currentSubscription,
  isIOS,
  isStandalone,
  loadPushKey,
  pushCapable,
  pushPerson,
  pushPrepared,
  pushReady,
  turnOff,
  turnOn,
} from "../lib/push";
import {
  ActionFeedback,
  LoadingRows,
  ReadFailure,
  SettingsPanel,
  buttonClass,
  fieldClass,
  saveClass,
  useSettingsAction,
  useSettingsRead,
} from "./SettingsUI";

const kinds = {
  connection: "Bank connection needs attention",
  sync_failure: "Sync failures",
  bills: "Bills due within 3 days",
  unusual: "Unusual charges",
  budgets: "Budget thresholds (80% and 100%)",
  recap: "Monthly recap",
} as const;
export default function AlertSettings() {
  const { view } = usePeople();
  const { data, error, retry } = useSettingsRead(getAlertSettings);
  return (
    <>
      <p className="text-xs leading-5 text-slate-400">
        Alerts arrive as one daily digest per person. Business alerts go to both
        people; each person’s choices still apply. Phones with notifications
        turned on get them first; ntfy is used only for people with no phone
        turned on.
      </p>
      {error ? (
        <ReadFailure error={error} retry={retry} />
      ) : !data ? (
        <LoadingRows label="notifications" />
      ) : (
        data.preferences
          .filter((p) => view === null || view < 0 || p.person_id === view)
          .map((p) => (
            <PreferenceForm
              key={p.person_id}
              initial={p}
              server={data.server_url}
              appUrl={data.app_url}
              people={data.preferences}
            />
          ))
      )}
    </>
  );
}
function PreferenceForm({
  initial,
  server,
  appUrl,
  people,
}: {
  initial: AlertPreference;
  server: string;
  appUrl: string | null;
  people: AlertPreference[];
}) {
  const [p, setP] = useState(initial);
  const [saved, setSaved] = useState(initial);
  const [testFailed, setTestFailed] = useState(false);
  const action = useSettingsAction();
  const dirty = JSON.stringify(p) !== JSON.stringify(saved);
  const [phoneOn, setPhoneOn] = useState(false);
  const reachable = Boolean(p.topic) || p.push_devices > 0 || phoneOn;
  // Device counts change outside the form; keep them out of "unsaved changes".
  const setDevices = (n: number) => {
    setP((c) => ({ ...c, push_devices: n }));
    setSaved((c) => ({ ...c, push_devices: n }));
  };
  async function save(test: boolean) {
    setTestFailed(false);
    let via: "push" | "ntfy" | null = null;
    await action.run(
      async () => {
        if (!validNotificationTopic(p.topic))
          throw new Error(
            "Use up to 120 letters, numbers, underscores or hyphens for the private topic.",
          );
        await saveAlertPreference(p);
        setSaved(p);
        if (test) {
          try {
            const r = await testAlert(p.person_id);
            via = r.via;
          } catch {
            setTestFailed(true);
            throw new Error(
              "Settings saved, but the test notification failed. You can send another test below.",
            );
          }
        }
      },
      () =>
        test
          ? via === "push"
            ? "Settings saved. Test sent to phone notifications."
            : "Settings saved. Test sent. Check the ntfy app."
          : "Notification settings saved.",
    );
  }
  return (
    <SettingsPanel title={p.name}>
      <div className="mb-3 flex items-center justify-between gap-2">
        <p
          className={`text-xs ${saved.topic || saved.push_devices > 0 ? "text-emerald-300" : "text-slate-400"}`}
        >
          {saved.push_devices > 0
            ? `Phone notifications on (${saved.push_devices} ${saved.push_devices === 1 ? "phone" : "phones"})`
            : saved.topic
              ? "Delivery configured (ntfy)"
              : "Delivery is off"}
        </p>
        {dirty && (
          <span className="text-xs text-amber-200">Unsaved changes</span>
        )}
      </div>
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void save(false);
        }}
      >
        <fieldset disabled={action.busy}>
          <fieldset className="divide-y divide-slate-800">
            <legend className="sr-only">Alert types for {p.name}</legend>
            {Object.entries(kinds).map(([key, label]) => (
              <label
                key={key}
                className="flex min-h-12 cursor-pointer items-center justify-between gap-4 py-2 text-sm"
              >
                <span>
                  {label}
                  {key === "recap" && (
                    <span className="mt-1 block text-xs text-slate-400">
                      Last month’s recap on the 1st
                    </span>
                  )}
                </span>
                <input
                  className="shrink-0 accent-emerald-500"
                  type="checkbox"
                  checked={Boolean(p[key as keyof typeof kinds])}
                  onChange={(e) => setP({ ...p, [key]: e.target.checked })}
                />
              </label>
            ))}
          </fieldset>
          <PhonePush
            person={p}
            people={people}
            appUrl={appUrl}
            onDevices={setDevices}
            onPhoneOn={setPhoneOn}
          />
          <details className="mt-3 border-y border-slate-700">
            <summary className="flex min-h-12 cursor-pointer items-center justify-between text-sm">
              ntfy (optional){" "}
              <span className="text-xs text-emerald-300">fallback</span>
            </summary>
            <p className="mb-3 text-xs leading-5 text-slate-400">
              Used only when no phone has notifications turned on for{" "}
              {p.name}. In the ntfy app, add this server and subscribe to your
              private topic. A blank topic disables ntfy. Treat topics as shared
              secrets.
            </p>
            <label className="block text-xs text-slate-400">
              Server URL
              <input
                readOnly
                aria-label={`${p.name} notification server`}
                value={server}
                className={fieldClass}
              />
            </label>
            <label className="mt-3 block text-xs text-slate-400">
              Private topic
              <input
                aria-label={`${p.name} ntfy topic`}
                autoComplete="off"
                maxLength={120}
                aria-invalid={!validNotificationTopic(p.topic)}
                value={p.topic}
                onChange={(e) => setP({ ...p, topic: e.target.value })}
                className={fieldClass}
              />
            </label>
            <button
              type="button"
              className={`${buttonClass} my-3`}
              onClick={() =>
                void action.run(async () => {
                  const r = await generateTopic();
                  setP((current) => ({ ...current, topic: r.topic }));
                }, "Topic generated. Save to enable delivery.")
              }
            >
              Generate private topic
            </button>
          </details>
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              disabled={action.busy || !dirty}
              className={saveClass}
              aria-label={`Save changes for ${p.name}`}
            >
              {action.busy ? "Working…" : "Save changes"}
            </button>
            <button
              type="button"
              disabled={action.busy || !reachable}
              onClick={() => void save(true)}
              className={buttonClass}
              aria-label={`Save & send test for ${p.name}`}
            >
              Save & send test
            </button>
          </div>
        </fieldset>
      </form>
      <ActionFeedback {...action} />
      {testFailed && (
        <button
          disabled={action.busy}
          className={`${buttonClass} mt-2`}
          onClick={async () => {
            if (
              await action.run(
                () => testAlert(p.person_id),
                "Test notification sent.",
              )
            )
              setTestFailed(false);
          }}
        >
          Send test again
        </button>
      )}
    </SettingsPanel>
  );
}

type PushView =
  | { kind: "info"; status: string; help: ReactNode }
  | { kind: "toggle"; on: boolean; owner: string | null };

/** "On this phone" control: subscribe this device to Web Push for one person. */
function PhonePush({
  person,
  people,
  appUrl,
  onDevices,
  onPhoneOn,
}: {
  person: AlertPreference;
  people: AlertPreference[];
  appUrl: string | null;
  onDevices: (n: number) => void;
  onPhoneOn: (on: boolean) => void;
}) {
  const [view, setView] = useState<PushView | null>(null);
  const [revision, setRevision] = useState(0);
  const action = useSettingsAction();
  useEffect(() => {
    let live = true;
    const show = (v: PushView) => {
      if (!live) return;
      setView(v);
      onPhoneOn(v.kind === "toggle" && v.on);
    };
    if (!window.isSecureContext) {
      show({
        kind: "info",
        status: "Not available at this address",
        help: appUrl ? (
          <>
            Open <a className="underline" href={appUrl}>{appUrl}</a>, add it to
            your Home Screen, and turn this on there.
          </>
        ) : (
          "Phone notifications need the app’s https address."
        ),
      });
    } else if (isIOS() && !isStandalone()) {
      show({
        kind: "info",
        status: "Use the Home Screen app",
        help: "In Safari, tap Share → Add to Home Screen. Open Finance from your Home Screen and turn this on there.",
      });
    } else if (!pushCapable()) {
      show({ kind: "info", status: "Not supported in this browser", help: "" });
    } else if (Notification.permission === "denied") {
      show({
        kind: "info",
        status: "Blocked",
        help: isIOS()
          ? "Allow them in iOS Settings → Notifications → Finance."
          : "Allow notifications for this site in your browser settings.",
      });
    } else {
      loadPushKey().catch(() => {});
      pushReady()
        .then(() => currentSubscription())
        .then((sub) => {
          const ownerId = sub ? pushPerson() : null;
          const owner = people.find((x) => x.person_id === ownerId);
          show({ kind: "toggle", on: Boolean(sub) && ownerId === person.person_id, owner: sub && owner ? owner.name : null });
        })
        .catch(() => show({ kind: "info", status: "Not available right now", help: "" }));
    }
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [person.person_id, appUrl, revision]);

  const status = !view
    ? "Checking…"
    : view.kind === "info"
      ? view.status
      : view.on
        ? "On"
        : view.owner
          ? `On for ${view.owner}`
          : "Off";
  const help = !view
    ? ""
    : view.kind === "info"
      ? view.help
      : view.on
        ? "Tapping a notification opens this app."
        : view.owner
          ? `Turning on moves this phone’s notifications to ${person.name}.`
          : "Get alerts that open this app when tapped.";
  const toggle = () => {
    if (view?.kind !== "toggle") return;
    if (!view.on && !pushPrepared()) {
      void action.run(() => Promise.reject(new Error("Still getting ready. Try again in a moment.")));
      return;
    }
    const on = view.on;
    // turnOn() calls subscribe synchronously inside run(), still within the tap.
    void action
      .run(
        async () => {
          const n = on ? await turnOff(person.person_id) : await turnOn(person.person_id);
          if (n != null) onDevices(n);
        },
        on ? "Notifications off for this phone." : "Notifications on for this phone.",
      )
      .then(() => setRevision((r) => r + 1));
  };
  return (
    <div className="mt-3 border-t border-slate-700 pt-3">
      <div className="flex min-h-11 items-center justify-between gap-3 text-sm">
        <span>
          On this phone
          <span
            className="mt-1 block text-xs text-slate-400"
            aria-live="polite"
            data-testid={`push-status-${person.person_id}`}
          >
            {status}
          </span>
        </span>
        {view?.kind === "toggle" && (
          <button
            type="button"
            className={buttonClass}
            disabled={action.busy}
            onClick={toggle}
            aria-label={`${view.on ? "Turn off" : "Turn on"} phone notifications for ${person.name}`}
          >
            {view.on ? "Turn off" : "Turn on"}
          </button>
        )}
      </div>
      {help && <p className="mt-1 text-xs leading-5 text-slate-400">{help}</p>}
      <ActionFeedback {...action} />
    </div>
  );
}
