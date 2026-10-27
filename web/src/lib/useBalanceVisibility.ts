import { useSyncExternalStore } from "react";
import { balancesHidden } from "./display";
const subscribe = (notify: () => void) => {
  window.addEventListener("fq-money-visibility", notify);
  window.addEventListener("storage", notify);
  return () => {
    window.removeEventListener("fq-money-visibility", notify);
    window.removeEventListener("storage", notify);
  };
};
export const useBalanceVisibility = () =>
  useSyncExternalStore(subscribe, balancesHidden, () => false);
