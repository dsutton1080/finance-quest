import { ReactNode, useEffect, useRef } from "react";
import Icon from "./Icon";

export function useSheetDismissGesture(
  ref: React.RefObject<HTMLDialogElement>,
  onClose: () => void,
) {
  const gesture = useRef<{ y: number; at: number; active: boolean } | null>(null);
  const close = useRef(onClose);
  close.current = onClose;
  const interactive = "input, select, textarea, button, a, label, [data-sheet-no-drag]";
  const reset = () => {
    const dialog = ref.current;
    if (!dialog) return;
    dialog.style.transition = window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "none"
      : "transform 180ms ease-out";
    dialog.style.transform = "";
    window.setTimeout(() => {
      if (dialog) dialog.style.transition = "";
    }, 180);
  };
  return {
    onPointerDown: (event: React.PointerEvent<HTMLDialogElement>) => {
      const dialog = ref.current;
      const target = event.target as Element;
      const fromHandle = Boolean(target.closest("[data-sheet-drag-handle]"));
      if (
        !dialog ||
        event.pointerType === "mouse" ||
        (!fromHandle && (dialog.scrollTop > 0 || target.closest(interactive)))
      )
        return;
      gesture.current = { y: event.clientY, at: performance.now(), active: true };
      dialog.style.transition = "none";
      // Synthetic pointer events and a few WebKit builds can reject capture even
      // though the following move/up events are still delivered to the dialog.
      try {
        dialog.setPointerCapture(event.pointerId);
      } catch {
        // Pointer capture is a convenience, not required for dismissal.
      }
    },
    onPointerMove: (event: React.PointerEvent<HTMLDialogElement>) => {
      const state = gesture.current;
      const dialog = ref.current;
      if (!state?.active || !dialog) return;
      const distance = Math.max(0, event.clientY - state.y);
      dialog.style.transform = `translateY(${distance}px)`;
    },
    onPointerUp: (event: React.PointerEvent<HTMLDialogElement>) => {
      const state = gesture.current;
      const dialog = ref.current;
      gesture.current = null;
      if (!state?.active || !dialog) return;
      const distance = Math.max(0, event.clientY - state.y);
      const velocity = distance / Math.max(1, performance.now() - state.at);
      if (distance >= 120 || velocity >= 0.65) {
        dialog.style.transform = "";
        close.current();
      } else reset();
    },
    onPointerCancel: () => {
      gesture.current = null;
      reset();
    },
  };
}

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
  const dismissGesture = useSheetDismissGesture(ref, onClose);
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
  useEffect(() => {
    const dialog = ref.current;
    const viewport = window.visualViewport;
    if (!dialog || !viewport) return;
    const update = () =>
      dialog.style.setProperty("--sheet-viewport-height", `${viewport.height}px`);
    const revealFocused = (event: FocusEvent) => {
      const focused = event.target;
      if (!(focused instanceof HTMLElement)) return;
      window.setTimeout(() => focused.scrollIntoView({ block: "nearest" }), 150);
    };
    update();
    viewport.addEventListener("resize", update);
    dialog.addEventListener("focusin", revealFocused);
    return () => {
      viewport.removeEventListener("resize", update);
      dialog.removeEventListener("focusin", revealFocused);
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
      {...dismissGesture}
    >
      <div data-sheet-drag-handle className="-mx-4 -mt-3 mb-2 flex justify-center py-2 sm:hidden">
        <span className="h-1 w-10 rounded-full bg-slate-600" />
      </div>
      <div data-sheet-drag-handle className="mb-4 flex items-center justify-between gap-3">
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
