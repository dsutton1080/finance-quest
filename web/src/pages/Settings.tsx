import { ReactNode, useEffect, useRef } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getItems } from "../lib/api";
import { usePeople } from "../lib/people";
import { connectionSummary, syncLabel } from "../lib/settings";
import {
  Chevron,
  LoadingRows,
  ReadFailure,
  SettingsPanel,
  useSettingsRead,
} from "../components/SettingsUI";
import AlertSettings from "../components/AlertSettings";
import HouseholdFacts from "../components/HouseholdFacts";
import Rules from "../components/Rules";
import FlowRules from "../components/FlowRules";
import RecentChanges from "../components/RecentChanges";
import {
  BusinessSettings,
  ConnectionsSettings,
  PeopleSettings,
  SyncSettings,
} from "../components/SettingsSections";

const sections = {
  connections: "Bank connections",
  notifications: "Notifications",
  people: "People & this device",
  business: "Shared business",
  advanced: "Sync & snapshots",
  changes: "Recent changes",
  flows: "Counts-as rules",
  facts: "Household facts",
  rules: "Rules",
} as const;
const HOME_TABS = [["/", "Dashboard"], ["/transactions", "Transactions"], ["/budgets", "Budgets"], ["/ask", "Ask"]] as const;
type Section = keyof typeof sections;
function MenuRow({
  section,
  detail,
  icon,
}: {
  section: Section;
  detail: string;
  icon: ReactNode;
}) {
  return (
    <Link to={`/settings?section=${section}`} className="settings-menu-row">
      <span
        aria-hidden="true"
        className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-slate-800 text-emerald-300"
      >
        {icon}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium">{sections[section]}</span>
        <span className="mt-1 block text-xs leading-5 text-slate-400">
          {detail}
        </span>
      </span>
      <Chevron />
    </Link>
  );
}
function MenuIcon({ type }: { type: Section }) {
  const paths: Record<Section, ReactNode> = {
    connections: (
      <>
        <path d="m3 9 9-6 9 6M4 10h16M5 20h14M7 10v7m5-7v7m5-7v7" />
      </>
    ),
    notifications: (
      <>
        <path d="M5 17h14l-2-3V9a5 5 0 0 0-10 0v5Zm5 3h4" />
      </>
    ),
    people: (
      <>
        <circle cx="9" cy="8" r="3" />
        <path d="M3 20v-2a6 6 0 0 1 12 0v2m1-15a3 3 0 0 1 0 6m2 3a6 6 0 0 1 3 5" />
      </>
    ),
    business: (
      <>
        <rect x="3" y="7" width="18" height="14" rx="2" />
        <path d="M8 7V3h8v4M3 12h18m-10 0v3h2v-3" />
      </>
    ),
    advanced: (
      <>
        <path d="M20 7a9 9 0 1 0 1 8M20 3v5h-5" />
      </>
    ),
    rules: <><path d="M4 8h16M4 16h16" /></>,
    facts: <><path d="M4 4h16v16H4zM7 8h10M7 12h10M7 16h6" /></>,
    flows: <><path d="M4 8h16M4 16h16M15 4l5 4-5 4M9 12l-5 4 5 4" /></>,
    changes: <><path d="M12 6v6l4 2" /><circle cx="12" cy="12" r="9" /></>,
  };
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className="h-5 w-5"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {paths[type]}
    </svg>
  );
}
export default function Settings() {
  const { view, me, person, businessLabel } = usePeople();
  const [params] = useSearchParams();
  const requested = params.get("section");
  const section =
    requested && requested in sections ? (requested as Section) : null;
  const { data, error, retry } = useSettingsRead(getItems);
  const heading = useRef<HTMLHeadingElement>(null),
    first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    window.scrollTo(0, 0);
    heading.current?.focus({ preventScroll: true });
  }, [section]);
  const items = data?.items;
  const health = items ? connectionSummary(items) : null;
  return (
    <div className="settings-page mx-auto max-w-3xl space-y-3">
      {section && (
        <Link
          to="/settings"
          className="inline-flex min-h-11 min-w-11 items-center gap-2 text-sm text-emerald-300"
        >
          <span aria-hidden="true">←</span> Settings
        </Link>
      )}
      <div>
        <h1
          ref={heading}
          tabIndex={-1}
          className="text-2xl font-semibold tracking-tight"
        >
          {section ? sections[section] : "Settings"}
        </h1>
        <p className="mt-1 text-xs leading-5 text-slate-400">
          {section === "notifications"
            ? view !== null && view > 0
              ? `Alerts for ${person(view)?.name ?? "this person"}`
              : "Alerts for both people"
            : `Household settings · device profile: ${person(me)?.name ?? "Choose a person"}`}
        </p>
      </div>
      {!section ? (
        <>
          <SettingsPanel title="This device">
            <label className="block text-sm font-medium" htmlFor="home-tab">Home tab</label>
            <p className="mt-1 text-xs text-slate-400">Choose the page this device opens first.</p>
            <select id="home-tab" defaultValue={localStorage.getItem("fq.homeTab") ?? "/"} onChange={(e) => localStorage.setItem("fq.homeTab", e.target.value)} className="mt-2 min-h-11 w-full rounded-lg border border-slate-700 bg-slate-800 px-3 text-base">
              {HOME_TABS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </SettingsPanel>
          <SettingsPanel>
            {error ? (
              <ReadFailure error={error} retry={retry} />
            ) : !items ? (
              <LoadingRows label="bank health" />
            ) : (
              <Link
                to="/settings?section=connections"
                className="block min-h-11"
              >
                <p
                  className={`flex items-center gap-2 text-sm font-medium ${health!.attention ? "text-amber-200" : "text-emerald-200"}`}
                >
                  <span
                    aria-hidden="true"
                    className={`h-2 w-2 shrink-0 rounded-full ${health!.attention ? "bg-amber-300" : "bg-emerald-300"}`}
                  />
                  {!items.length
                    ? "Connect your first bank"
                    : health!.attention
                      ? `${health!.attention} connection${health!.attention === 1 ? "" : "s"} need attention`
                      : health!.missing
                        ? `${items.length} bank connections`
                        : `${items.length} bank connections healthy`}
                </p>
                <p className="mt-2 text-xs leading-5 text-slate-400">
                  {!items.length
                    ? "Add an institution to get started"
                    : health!.syncedThrough
                      ? `Synced through ${syncLabel(health!.syncedThrough)}`
                      : "Some banks have not synced yet"}
                </p>
              </Link>
            )}
          </SettingsPanel>
          <nav
            aria-label="Settings sections"
            className="settings-panel divide-y divide-slate-800 !py-0"
          >
            <MenuRow
              section="connections"
              detail="Accounts, ownership & business books"
              icon={<MenuIcon type="connections" />}
            />
            <MenuRow
              section="notifications"
              detail={
                view !== null && view > 0
                  ? `${person(view)?.name ?? "Your"} alerts & delivery setup`
                  : "Both people’s alerts & delivery setup"
              }
              icon={<MenuIcon type="notifications" />}
            />
            <MenuRow
              section="people"
              detail="Names, colors & default tab"
              icon={<MenuIcon type="people" />}
            />
            <MenuRow
              section="business"
              detail={`${businessLabel} name & account setup`}
              icon={<MenuIcon type="business" />}
            />
          </nav>
          <h2 className="pt-2 text-xs font-medium text-slate-400">Advanced</h2>
          <nav aria-label="Advanced settings" className="settings-panel !py-0">
            <MenuRow section="rules" detail="Manage transaction rules" icon={<MenuIcon type="rules" />} />
            <MenuRow section="facts" detail="Manage household financial facts" icon={<MenuIcon type="facts" />} />
            <MenuRow section="flows" detail="Manage merchant counts-as rules" icon={<MenuIcon type="flows" />} />
            <MenuRow section="changes" detail="Review and undo changes" icon={<MenuIcon type="changes" />} />
            <MenuRow
              section="advanced"
              detail="Scheduled syncs & manual actions"
              icon={<MenuIcon type="advanced" />}
            />
          </nav>
        </>
      ) : section === "connections" ? (
        <ConnectionsSettings
          key={section}
          items={items}
          error={error}
          reload={retry}
        />
      ) : section === "notifications" ? (
        <AlertSettings key={`${section}:${view}`} />
      ) : section === "people" ? (
        <PeopleSettings key={section} />
      ) : section === "business" ? (
        <BusinessSettings key={section} />
      ) : section === "rules" ? (
        <Rules />
      ) : section === "facts" ? (
        <HouseholdFacts />
      ) : section === "flows" ? (
        <FlowRules />
      ) : section === "changes" ? (
        <RecentChanges />
      ) : (
        <SyncSettings key={section} />
      )}
    </div>
  );
}
