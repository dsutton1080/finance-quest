export type IconName =
  | "dashboard"
  | "transactions"
  | "flow"
  | "ask"
  | "more"
  | "close"
  | "eye"
  | "eye-off";
export default function Icon({
  name,
  className = "h-5 w-5",
}: {
  name: IconName;
  className?: string;
}) {
  const paths: Record<IconName, React.ReactNode> = {
    dashboard: (
      <>
        <path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z" />
      </>
    ),
    transactions: (
      <>
        <path d="M4 7h16m-4-4 4 4-4 4M20 17H4m4-4-4 4 4 4" />
      </>
    ),
    flow: (
      <>
        <path d="M4 5h5v14H4zM16 3h4v6h-4zM16 15h4v6h-4zM9 9c4 0 3-3 7-3M9 15c4 0 3 3 7 3" />
      </>
    ),
    ask: (
      <>
        <path d="M21 11a8 8 0 0 1-8 8H7l-4 3v-8a8 8 0 1 1 18-3Z" />
        <path d="M8 10h8M8 14h5" />
      </>
    ),
    more: (
      <>
        <circle cx="5" cy="12" r="1" />
        <circle cx="12" cy="12" r="1" />
        <circle cx="19" cy="12" r="1" />
      </>
    ),
    eye: (
      <>
        <path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z" />
        <circle cx="12" cy="12" r="3" />
      </>
    ),
    "eye-off": (
      <>
        <path d="m3 3 18 18M10 5c7-1 12 7 12 7s-2 4-6 6M6 6c-3 2-4 6-4 6s4 7 10 7h2" />
        <path d="m10 10 4 4" />
      </>
    ),
    close: <path d="m6 6 12 12M6 18 18 6" />,
  };
  return (
    <svg
      aria-hidden="true"
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {paths[name]}
    </svg>
  );
}
