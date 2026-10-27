import { ReactNode } from "react";
import { LoadingState, ErrorState } from "./PageState";

export function Card({
  title,
  children,
  action,
}: {
  title?: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900 p-4">
      {(title || action) && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title && (
            <h2 className="min-w-0 break-words text-sm font-semibold text-slate-400 [overflow-wrap:anywhere]">
              {title}
            </h2>
          )}
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export const Spinner = LoadingState;
export function ErrorNote({ message }: { message: string }) { return <ErrorState message={message} />; }
