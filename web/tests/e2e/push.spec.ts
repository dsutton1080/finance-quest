import crypto from 'node:crypto';
import { test, expect } from './helpers';

const api = () => process.env.TB_API_URL!;
const ENDPOINT = 'https://push.example.test/send/e2e-phone';
const SUB = {
  endpoint: ENDPOINT,
  expirationTime: null,
  // Real P-256 key and auth secret; nothing is ever sent to this endpoint.
  keys: { p256dh: crypto.createECDH('prime256v1').generateKeys().toString('base64url'), auth: crypto.randomBytes(16).toString('base64url') },
};

async function devices(request: any, person: number) {
  const prefs = (await (await request.get(`${api()}/alerts/settings`)).json()).preferences;
  return prefs.find((p: any) => p.person_id === person).push_devices;
}

test('turn phone notifications on and off for a person with no ntfy topic', async ({ page, request, axe }, info) => {
  test.skip(info.project.name !== 'chromium', 'one desktop run covers the flow');
  const people = (await (await request.get(`${api()}/people`)).json()).people;
  const person = people[people.length - 1];
  const before = (await (await request.get(`${api()}/alerts/settings`)).json()).preferences.find((p: any) => p.person_id === person.id);
  // Headless Chromium has no push service and reports notifications as denied: stand in for both.
  await page.addInitScript(({ sub, id }) => {
    localStorage.setItem('fq.me', String(id));
    Object.defineProperty(Notification, 'permission', { get: () => 'granted' });
    // The browser keeps a subscription across launches; mimic that with sessionStorage.
    const make = () => ({ endpoint: sub.endpoint, options: { applicationServerKey: null }, toJSON: () => sub, unsubscribe: async () => { sessionStorage.removeItem('stub-sub'); return true; } });
    PushManager.prototype.subscribe = async () => { sessionStorage.setItem('stub-sub', '1'); return make() as any; };
    PushManager.prototype.getSubscription = async () => (sessionStorage.getItem('stub-sub') ? make() as any : null);
  }, { sub: SUB, id: person.id });
  try {
    await request.put(`${api()}/alerts/settings/${person.id}`, { data: { ...pick(before), topic: '' } });
    await page.goto('/settings?section=notifications');
    await expect.poll(() => page.evaluate(async () => (await navigator.serviceWorker.getRegistration())?.active?.scriptURL || '')).toMatch(/\/sw\.js$/);
    const status = page.getByTestId(`push-status-${person.id}`);
    await expect(status).toHaveText('Off');
    await expect(page.getByRole('button', { name: `Save & send test for ${person.name}` })).toBeDisabled();
    await axe.check(page);

    await page.getByRole('button', { name: `Turn on phone notifications for ${person.name}` }).click();
    await expect(status).toHaveText('On');
    await expect(page.getByText('Notifications on for this phone.')).toBeVisible();
    await expect(page.getByText(/Phone notifications on \(1 phone\)/)).toBeVisible();
    await expect(page.getByRole('button', { name: `Save & send test for ${person.name}` })).toBeEnabled();
    expect(await devices(request, person.id)).toBe(1);

    // Reopening the app re-registers the phone, e.g. after the server lost it in a restore.
    await request.delete(`${api()}/alerts/push/${person.id}`, { data: { endpoint: ENDPOINT } });
    await page.reload();
    await expect.poll(() => devices(request, person.id)).toBe(1);
    await expect(status).toHaveText('On');

    await page.getByRole('button', { name: `Turn off phone notifications for ${person.name}` }).click();
    await expect(status).toHaveText('Off');
    await expect.poll(() => devices(request, person.id)).toBe(0);
  } finally {
    await request.delete(`${api()}/alerts/push/${person.id}`, { data: { endpoint: ENDPOINT } });
    await request.put(`${api()}/alerts/settings/${person.id}`, { data: pick(before) });
  }
});

test.describe('iPhone Safari tab', () => {
  test.use({ userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1' });
  test('points to the Home Screen app', async ({ page }, info) => {
    test.skip(info.project.name !== 'mobile', 'mobile-only guidance');
    await page.goto('/settings?section=notifications');
    const status = page.getByTestId(/^push-status-/).first();
    await expect(status).toHaveText('Use the Home Screen app');
    await expect(page.getByText(/Share → Add to Home Screen/).first()).toBeVisible();
    await expect(page.getByRole('button', { name: /Turn on phone notifications/ })).toHaveCount(0);
  });
});

function pick(p: any) {
  const { person_id: _id, name: _name, push_devices: _devices, ...rest } = p;
  return rest;
}
