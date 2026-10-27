import { ReactNode, useEffect, useRef } from "react";
import Icon from "./Icon";

/** Native modal supplies inert background; explicit wrap keeps Tab out of browser chrome. */
export default function Sheet({
  title,
  children,
  onClose,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const dialog = ref.current!;
    const previous = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    dialog.showModal();
    return () => {
      dialog.close();
      document.body.style.overflow = overflow;
      if (previous?.isConnected) previous.focus();
      // Saving/removing a card can replace or disable its trigger during refresh.
      if (!previous?.isConnected || document.activeElement !== previous)
        document
          .querySelector<HTMLElement>(
            "main button:not(:disabled), main input:not(:disabled), main a[href]",
          )
          ?.focus();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      className="txn-sheet fixed inset-x-0 bottom-0 m-0 w-full max-w-none rounded-t-2xl border border-slate-700 bg-slate-900 p-4 text-slate-100 backdrop:bg-black/65 sm:m-auto sm:max-w-lg sm:rounded-2xl"
      onCancel={(e) => {
        e.preventDefault();
        close.current();
      }}
      onClick={(e) => {
        if (e.target !== e.currentTarget) return;
        const rect = e.currentTarget.getBoundingClientRect();
        if (
          e.clientX < rect.left ||
          e.clientX > rect.right ||
          e.clientY < rect.top ||
          e.clientY > rect.bottom
        )
          close.current();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Tab") return;
        const targets = Array.from(
          e.currentTarget.querySelectorAll<HTMLElement>(
            'a[href],button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),[tabindex="0"]',
          ),
        ).filter((el) => el.getClientRects().length > 0);
        const first = targets[0],
          last = targets[targets.length - 1];
        if (
          first &&
          last &&
          ((e.shiftKey && document.activeElement === first) ||
            (!e.shiftKey && document.activeElement === last))
        ) {
          e.preventDefault();
          (e.shiftKey ? last : first).focus();
        }
      }}
    >
      <div className="mb-4 flex items-center justify-between gap-3">
        <h2 className="min-w-0 break-words text-lg font-semibold [overflow-wrap:anywhere]">
          {title}
        </h2>
        <button
          autoFocus
          aria-label={`Close ${title}`}
          onClick={onClose}
          className="grid min-h-11 min-w-11 place-items-center rounded-full bg-slate-800"
        >
          <Icon name="close" />
        </button>
      </div>
      {children}
    </dialog>
  );
}
