import { useState } from "react";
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
        people; each person’s choices still apply.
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
            />
          ))
      )}
    </>
  );
}
function PreferenceForm({
  initial,
  server,
}: {
  initial: AlertPreference;
  server: string;
}) {
  const [p, setP] = useState(initial);
  const [saved, setSaved] = useState(initial);
  const [testFailed, setTestFailed] = useState(false);
  const action = useSettingsAction();
  const dirty = JSON.stringify(p) !== JSON.stringify(saved);
  async function save(test: boolean) {
    setTestFailed(false);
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
            await testAlert(p.person_id);
          } catch {
            setTestFailed(true);
            throw new Error(
              "Settings saved, but the test notification failed. You can send another test below.",
            );
          }
        }
      },
      test
        ? "Settings saved. Test notification sent."
        : "Notification settings saved.",
    );
  }
  return (
    <SettingsPanel title={p.name}>
      <div className="mb-3 flex items-center justify-between gap-2">
        <p
          className={`text-xs ${saved.topic ? "text-emerald-300" : "text-slate-400"}`}
        >
          {saved.topic ? "Delivery configured" : "Delivery is off"}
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
          <details className="mt-3 border-y border-slate-700">
            <summary className="flex min-h-12 cursor-pointer items-center justify-between text-sm">
              Delivery setup{" "}
              <span className="text-xs text-emerald-300">ntfy</span>
            </summary>
            <p className="mb-3 text-xs leading-5 text-slate-400">
              In the ntfy app, add this server and subscribe to your private
              topic. A blank topic disables delivery. Treat topics as shared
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
              aria-label={`Save alerts for ${p.name}`}
            >
              {action.busy ? "Working…" : "Save changes"}
            </button>
            <button
              type="button"
              disabled={action.busy || !p.topic}
              onClick={() => void save(true)}
              className={buttonClass}
              aria-label={`Save and send test for ${p.name}`}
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
