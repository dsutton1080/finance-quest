// Web Push: notifications sent by the API that open the home-screen app when
// tapped. A phone belongs to one person; which one is remembered locally so
// Settings can say whose alerts this phone gets.
import { getPushKey, subscribePush, unsubscribePush } from "./api";

const PUSH_PERSON_KEY = "fq.pushPerson";

export const isIOS = () =>
  /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export const isStandalone = () =>
  window.matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;
export const pushCapable = () =>
  window.isSecureContext && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

let registration: ServiceWorkerRegistration | null = null;
let publicKey: string | null = null;
let ready: Promise<ServiceWorkerRegistration> | null = null;

/** Registers the service worker (https only). Safe to call repeatedly. */
export function pushReady(): Promise<ServiceWorkerRegistration> {
  if (!ready) {
    ready = window.isSecureContext && "serviceWorker" in navigator
      ? navigator.serviceWorker.register("/sw.js").then(() => navigator.serviceWorker.ready).then((r) => (registration = r))
      : Promise.reject(new Error("Service workers need https"));
    ready.catch(() => {});
  }
  return ready;
}

export function loadPushKey(): Promise<string> {
  return getPushKey().then((k) => (publicKey = k.public_key));
}

/** True once the service worker and server key are loaded, so a tap can subscribe immediately. */
export const pushPrepared = () => Boolean(registration && publicKey);

export const pushPerson = (): number | null => Number(localStorage.getItem(PUSH_PERSON_KEY)) || null;

function keyBytes(s: string): Uint8Array {
  const b = atob(s.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(s.length / 4) * 4, "="));
  return Uint8Array.from(b, (c) => c.charCodeAt(0));
}

function sameKey(a: ArrayBuffer | null | undefined, b: Uint8Array) {
  if (!a) return true; // some browsers don't expose it; assume current
  const x = new Uint8Array(a);
  return x.length === b.length && x.every((v, i) => v === b[i]);
}

export async function currentSubscription(): Promise<PushSubscription | null> {
  return (await pushReady()).pushManager.getSubscription();
}

/**
 * Must be called straight from a tap: iOS only shows the permission prompt
 * during a user gesture, so the subscribe call happens before any await.
 */
export function turnOn(personId: number): Promise<number> {
  if (!registration || !publicKey) return Promise.reject(new Error("Still getting ready. Try again in a moment."));
  const reg = registration;
  const opts: PushSubscriptionOptionsInit = { userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) };
  return reg.pushManager
    .subscribe(opts)
    .catch(async (e: DOMException) => {
      if (e.name === "NotAllowedError") throw new Error("Notifications weren't allowed.");
      if (e.name !== "InvalidStateError") throw e;
      // Subscribed earlier with a different server key: replace it.
      await (await reg.pushManager.getSubscription())?.unsubscribe();
      return reg.pushManager.subscribe(opts);
    })
    .then((sub) => subscribePush(personId, sub.toJSON()))
    .then((r) => {
      localStorage.setItem(PUSH_PERSON_KEY, String(personId));
      return r.push_devices;
    });
}

export async function turnOff(personId: number): Promise<number | null> {
  const sub = await currentSubscription();
  let devices: number | null = null;
  if (sub) {
    devices = (await unsubscribePush(personId, sub.endpoint)).push_devices;
    await sub.unsubscribe();
  }
  localStorage.removeItem(PUSH_PERSON_KEY);
  return devices;
}

let synced = false;
/**
 * Once per launch: re-register this phone (the server may have lost it, e.g.
 * after a restore) and drop subscriptions made with an old server key, which
 * could never deliver.
 */
export function syncPush() {
  if (synced || !pushCapable()) return;
  synced = true;
  Promise.all([pushReady(), loadPushKey()])
    .then(async ([reg, key]) => {
      const sub = await reg.pushManager.getSubscription();
      const person = pushPerson();
      if (!sub) {
        localStorage.removeItem(PUSH_PERSON_KEY);
        return;
      }
      if (!sameKey(sub.options?.applicationServerKey, keyBytes(key))) {
        localStorage.removeItem(PUSH_PERSON_KEY);
        await sub.unsubscribe();
        return;
      }
      if (person) await subscribePush(person, sub.toJSON());
    })
    .catch(() => {});
}
