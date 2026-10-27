/* Run with FQ_WEB/FQ_OUT. All live traffic is read-only; fixtures never reach the API. */
const {
  chromium,
} = require("/home/user/.npm/_npx/e41f203b7505f1fb/node_modules/playwright");
const fs = require("fs"),
  path = require("path"),
  assert = require("assert/strict");
const base = process.env.FQ_WEB || "http://127.0.0.1:18442",
  out =
    process.env.FQ_OUT ||
    path.resolve(__dirname, "../../verification/regression");
const live = base.includes(":8440");
fs.mkdirSync(out, { recursive: true });
const tabs = ["User 1", "User 2", "Together", "Business"],
  errors = [],
  writes = [],
  checks = [];
const money = /\$\s*[\d,]+(?:\.\d+)?/;
const pause = (ms) => new Promise((r) => setTimeout(r, ms));
const expectedErrors = [];
const check = (name) => checks.push(name);
async function settle(p) {
  await p.waitForTimeout(200);
  await p.waitForLoadState("networkidle");
  await p.waitForFunction(
    () => !document.querySelector('main [aria-label="Loading"]'),
  );
}
async function noOverflow(p, label) {
  assert.equal(
    await p.evaluate(() => document.documentElement.scrollWidth),
    390,
    label + " overflow",
  );
}
async function maskCheck(p, label) {
  await p.waitForTimeout(100);
  const t = await p.locator("body").innerText();
  assert(!money.test(t), label + " leaked money: " + t.match(money));
  const attrs = await p.locator("[aria-label], [title]").evaluateAll((nodes) =>
    nodes
      .filter((n) => n.getClientRects().length)
      .map((n) => n.getAttribute("aria-label") || n.getAttribute("title"))
      .join("\n"),
  );
  assert(!money.test(attrs), label + " accessible money leak");
}
async function sheetFocus(p, trigger, dialogName) {
  await trigger.click();
  const dialog = p.getByRole("dialog", { name: dialogName, exact: true });
  await dialog.waitFor();
  assert(await dialog.evaluate((d) => d.contains(document.activeElement)));
  const focusables = dialog.locator(
    "button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),a[href]",
  );
  await focusables.last().focus();
  await p.keyboard.press("Tab");
  assert(
    await focusables.first().evaluate((n) => n === document.activeElement),
  );
  await p.keyboard.press("Shift+Tab");
  assert(await focusables.last().evaluate((n) => n === document.activeElement));
  await p.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });
  assert(await trigger.evaluate((n) => n === document.activeElement));
  check("focus trap and restore " + dialogName);
}
const budgetFixture = (scope) => ({
  month: "2026-10",
  unbudgeted_spend: 12,
  budgets: [
    {
      category: "FOOD_AND_DRINK",
      label: "Food & Drink",
      monthly_limit: 100,
      spent: 125,
      remaining: -25,
      pct: 125,
      by_person: [{ person_id: 1, monthly_limit: 100 }],
    },
    {
      category: "MEDICAL",
      label: "Medical",
      monthly_limit: 200,
      spent: 160,
      remaining: 40,
      pct: 80,
    },
    {
      category: "TRAVEL",
      label: "Travel",
      monthly_limit: 300,
      spent: 75,
      remaining: 225,
      pct: 25,
    },
  ],
});
const goalFixture = (scope) => ({
  goals: [
    {
      id: 700,
      name: "Rainy day",
      person_id: scope === "business" ? null : scope === "2" ? 2 : 1,
      books: scope === "business" ? "business" : "personal",
      target_amount: 3000,
      target_date: "2027-04-01",
      projected_date: "2027-03-15",
      source: "manual",
      account_ids: [],
      progress: 800,
      pct: 26.7,
      remaining: 2200,
      required_monthly: 440,
      on_track: true,
      status: "On track",
      coverage_note: null,
      contributions: Array.from({ length: 8 }, (_, i) => ({
        id: i + 1,
        date: "2026-10-01",
        amount: 100,
        note: "Saved from payday",
      })),
    },
    {
      id: 701,
      name: "Home fund",
      person_id: null,
      books: scope === "business" ? "business" : "personal",
      target_amount: 10000,
      target_date: null,
      source: "accounts",
      account_ids: [],
      progress: 7000,
      pct: 70,
      remaining: 3000,
      required_monthly: null,
      on_track: null,
      status: "No target date",
      coverage_note: null,
      contributions: [],
    },
  ],
});
(async () => {
  const browser = await chromium.launch({ chromiumSandbox: false });
  async function page() {
    const p = await browser.newPage({ viewport: { width: 390, height: 844 } });
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await p.addInitScript(() => localStorage.setItem("fq.me", "1"));
    await p.route("**/*", (r) => {
      const u = new URL(r.request().url());
      if (!["127.0.0.1", "localhost"].includes(u.hostname)) return r.abort();
      if (r.request().method() !== "GET") {
        writes.push(r.request().method() + " " + u.pathname);
        return r.abort();
      }
      return r.continue();
    });
    return p;
  }
  const p = await page();
  // Every real page and scope: mask, expanded content, restored display, no overflow/errors.
  if (!process.env.FQ_FIXTURE_ONLY) {
    for (const route of [
      "/",
      "/budgets",
      "/goals",
      "/ask",
      "/flow",
      "/recap",
      "/business",
      "/transactions",
      "/recurring",
      "/networth",
      "/settings",
    ]) {
      await p.goto(base + route);
      await settle(p);
      for (const tab of tabs) {
        await p.getByRole("tab", { name: tab, exact: true }).click();
        await settle(p);
        await noOverflow(p, route + tab);
        const small = await p
          .locator(
            'main button, main input:not([type="checkbox"]):not([type="radio"]), main select, main textarea, main summary',
          )
          .evaluateAll((nodes) =>
            nodes
              .filter(
                (n) =>
                  n.getClientRects().length &&
                  getComputedStyle(n).visibility !== "hidden",
              )
              .map((n) => ({
                text: n.getAttribute("aria-label") || n.textContent,
                rect: n.getBoundingClientRect(),
              }))
              .filter((n) => n.rect.height < 43.9 || n.rect.width < 43.9)
              .map((n) => n.text),
          );
        assert.deepEqual(small, [], "small touch targets " + route + tab);
        if (route === "/recurring" && tab === "User 1") {
          const text = await p.locator("main").innerText();
          assert(text.includes("AAA Insurance Payment"));
          assert(text.includes("KindFund"));
          assert(!text.includes("AAA INSURANCE PAYMENT"));
          check("merchant title case and mixed-case brand preservation");
        }
        if (["/budgets", "/goals", "/ask"].includes(route))
          await p.screenshot({
            path: path.join(out, route.slice(1) + "-" + tab + ".png"),
            fullPage: true,
          });
        if (route === "/ask") {
          await p.setViewportSize({ width: 390, height: 450 });
          await p
            .getByRole("textbox", { name: "Message", exact: true })
            .focus();
          await p.waitForTimeout(100);
          const rect = await p
              .getByRole("textbox", { name: "Message", exact: true })
              .boundingBox(),
            nav = await p
              .getByRole("navigation", {
                name: "Mobile navigation",
                exact: true,
              })
              .boundingBox();
          assert(
            rect.y >= 0 && rect.y + rect.height <= nav.y,
            "composer keyboard " + tab,
          );
          await p.screenshot({
            path: path.join(out, "ask-" + tab + "-keyboard.png"),
          });
          await p.setViewportSize({ width: 390, height: 844 });
        }
        await p
          .getByRole("button", { name: "Hide balances", exact: true })
          .click();
        await maskCheck(p, route + tab);
        // Open only passive native expanders; do not invoke bank, edit, model or sync actions.
        await p
          .locator("main details")
          .evaluateAll((nodes) => nodes.forEach((n) => (n.open = true)));
        await maskCheck(p, route + tab + " expanded");
        await noOverflow(p, route + tab + " expanded");
        if (route === "/flow") {
          await p.getByRole("button", { name: "Diagram", exact: true }).click();
          await maskCheck(p, "Flow diagram " + tab);
          assert.equal(await p.locator("main svg title").count(),0,"masked Flow tooltips");
          await noOverflow(p, "Flow diagram");
        }
        if (route === "/" || route === "/networth") {
          assert(
            (await p.locator("[data-balance-freshness]").count()) > 0,
            "freshness " + route + tab,
          );
        }
        await p
          .getByRole("button", { name: "Show balances", exact: true })
          .click();
        check(route + " " + tab + " mask, expand, touch layout");
      }
    }
    // Persist across reload; read-only sheets on real budgets and goals.
    await p.getByRole("button", { name: "Hide balances", exact: true }).click();
    await p.reload();
    await settle(p);
    await maskCheck(p, "persisted mask");
    assert.equal(
      await p.evaluate(() => localStorage.getItem("fq.hideBalances")),
      "true",
    );
    await p.getByRole("button", { name: "Show balances", exact: true }).click();
    check("device persistence");
    await p.goto(base + "/budgets");
    await p.getByRole("tab", { name: "User 1", exact: true }).click();
    await settle(p);
    await sheetFocus(
      p,
      p.getByRole("button", { name: "Add budget", exact: true }),
      "Add a budget for User 1",
    );
    const edits = p.getByRole("button", { name: /^Edit .* budget$/ });
    if (await edits.count()) {
      await sheetFocus(
        p,
        edits.first(),
        await edits.first().getAttribute("aria-label"),
      );
      await edits.first().click();
      await p
        .getByRole("button", { name: "Remove budget", exact: true })
        .click();
      await p
        .getByRole("button", { name: "Confirm removal", exact: true })
        .waitFor();
      await p.getByRole("button", { name: "Keep budget", exact: true }).click();
      await p.keyboard.press("Escape");
      check("budget confirm cancellation");
    }
    await p.goto(base + "/goals");
    await settle(p);
    await sheetFocus(
      p,
      p.getByRole("button", { name: "Add goal", exact: true }),
      "New goal",
    );
    await p.goto(base + "/ask");
    await settle(p);
    await sheetFocus(
      p,
      p.getByRole("button", { name: "History", exact: true }),
      "Chat history",
    );
  }
  // Client-side fixtures verify populated and error cases without writing any DB.
  const mockedWrites = [];
  if (!live) {
    const f = await page();
    let failGoal = false,
      slow = false,
      freshnessFixture = false,
      businessFailure = false;
    await f.route("**/*", async (r) => {
      const u = new URL(r.request().url()),
        method = r.request().method();
      if (!["localhost", "127.0.0.1"].includes(u.hostname)) return r.abort();
      if (!u.port.endsWith("441")) return r.fallback();
      const reply = (data) =>
        r.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(data),
        });
      if (businessFailure && u.pathname === "/accounts" && method === "GET")
        return r.fulfill({
          status: 503,
          contentType: "application/json",
          body: '{"detail":"Fixture unavailable"}',
        });
      if (freshnessFixture && u.pathname === "/accounts" && method === "GET") {
        const response = await r.fetch();
        const json = await response.json();
        json.accounts = json.accounts.map((a) => ({
          ...a,
          balance_updated_at: "2020-01-01T00:00:00Z",
          item_status: "login_required",
        }));
        return reply(json);
      }
      if (u.pathname === "/goals") {
        if (method !== "GET") {
          mockedWrites.push({
            path: u.pathname,
            method,
            body: r.request().postDataJSON(),
          });
          return reply({ id: 700 });
        }
        if (slow) {
          const scope = u.searchParams.get("person");
          await pause(scope === "1" ? 650 : 30);
          return reply({
            ...goalFixture(scope),
            goals: [{ ...goalFixture(scope).goals[0], name: "Scope " + scope }],
          });
        }
        if (failGoal)
          return r.fulfill({
            status: 503,
            contentType: "application/json",
            body: '{"detail":"Fixture unavailable"}',
          });
        return reply(
          goalFixture(
            u.searchParams.get("books") || u.searchParams.get("person"),
          ),
        );
      }
      if (u.pathname === "/budgets" && method === "GET")
        return reply(budgetFixture(u.searchParams.get("person")));
      if (
        (u.pathname.startsWith("/budgets/") ||
          u.pathname.startsWith("/goals/")) &&
        method !== "GET"
      ) {
        mockedWrites.push({
          path: u.pathname,
          method,
          body: method === "DELETE" ? null : r.request().postDataJSON(),
        });
        return reply({ ok: true, id: 700 });
      }
      if (u.pathname === "/chat/conversations")
        return reply({
          conversations: [
            {
              id: 900,
              title: "Budget $300",
              person_id: 1,
              updated_at: "2026-10-26",
            },
          ],
        });
      if (u.pathname === "/chat/conversations/900")
        return reply({
          id: 900,
          messages: Array.from({ length: 30 }, (_, i) => ({
            role: i % 2 ? "assistant" : "user",
            content: `History ${i}: **$123.45** saved.`,
            tools: [],
          })),
        });
      if (u.pathname === "/chat" && !live) return r.continue();
      return r.fallback();
    });
    for (const route of ["/budgets", "/goals"]) {
      await f.goto(base + route);
      for (const tab of tabs) {
        await f.getByRole("tab", { name: tab, exact: true }).click();
        await settle(f);
        await noOverflow(f, "populated " + route + tab);
        await f.screenshot({
          path: path.join(
            out,
            "fixture-" + route.slice(1) + "-" + tab + ".png",
          ),
          fullPage: true,
        });
        if (route === "/goals") {
          assert.equal(
            await f
              .getByRole("button", {
                name: "Progress details for Rainy day",
                exact: true,
              })
              .count(),
            1,
          );
          assert.equal(
            await f
              .getByRole("textbox", { name: /Contribution amount/ })
              .count(),
            0,
          );
          await sheetFocus(
            f,
            f.getByRole("button", {
              name: "Progress details for Rainy day",
              exact: true,
            }),
            "Rainy day progress",
          );
          await sheetFocus(
            f,
            f.getByRole("button", { name: "Edit Rainy day", exact: true }),
            "Edit goal",
          );
        }
        check("populated " + route + " " + tab);
      }
    }
    await f.goto(base + "/budgets");
    await f.getByRole("tab", { name: "User 1", exact: true }).click();
    await settle(f);
    assert.match(await f.locator("main").innerText(), /\$25.00 over/);
    await f
      .getByRole("button", { name: "Edit Food & Drink budget", exact: true })
      .click();
    await f
      .getByRole("spinbutton", { name: "Limit for Food & Drink", exact: true })
      .fill("180");
    await f.getByRole("button", { name: "Save limit", exact: true }).click();
    await settle(f);
    assert.equal(mockedWrites.at(-1).body.monthly_limit, 180);
    assert(mockedWrites.at(-1).path.includes("FOOD_AND_DRINK"));
    check("budget save and remaining thresholds");
    await f
      .getByRole("button", { name: "Edit Food & Drink budget", exact: true })
      .click();
    await f.getByRole("button", { name: "Remove budget", exact: true }).click();
    await f
      .getByRole("button", { name: "Confirm removal", exact: true })
      .click();
    await settle(f);
    assert.equal(mockedWrites.at(-1).method, "DELETE");
    check("budget removal confirmation request");
    await f.getByRole("button", { name: "Add budget", exact: true }).click();
    await f
      .getByRole("combobox", { name: "Category", exact: true })
      .selectOption("ENTERTAINMENT");
    await f
      .getByRole("spinbutton", { name: "Monthly limit", exact: true })
      .fill("123.45");
    await f
      .getByRole("dialog")
      .getByRole("button", { name: "Add budget", exact: true })
      .click();
    await settle(f);
    assert.equal(mockedWrites.at(-1).body.monthly_limit, 123.45);
    check("budget creation with cents");
    await f.goto(base + "/goals");
    await settle(f);
    await f
      .getByRole("button", { name: "Edit Rainy day", exact: true })
      .click();
    await f
      .getByRole("textbox", { name: "Goal name", exact: true })
      .fill("Rainy day revised");
    await f.getByRole("button", { name: "Save goal", exact: true }).click();
    await settle(f);
    assert.equal(mockedWrites.at(-1).body.name, "Rainy day revised");
    check("goal editing request");
    await f
      .getByRole("button", {
        name: "Progress details for Rainy day",
        exact: true,
      })
      .click();
    await f
      .getByRole("spinbutton", {
        name: "Contribution amount for Rainy day",
        exact: true,
      })
      .fill("45");
    await f
      .getByRole("button", { name: "Add contribution", exact: true })
      .click();
    await settle(f);
    assert.equal(mockedWrites.at(-1).body.amount, 45);
    assert(
      await f.getByRole("dialog", { name: "Rainy day progress" }).isVisible(),
    );
    await f.keyboard.press("Escape");
    check("goal contribution and retained sheet");
    failGoal = true;
    await f.reload();
    await settle(f);
    await f.getByRole("button", { name: "Retry", exact: true }).waitFor();
    failGoal = false;
    await f.getByRole("button", { name: "Retry", exact: true }).click();
    await settle(f);
    await f
      .getByRole("button", { name: "Edit Rainy day", exact: true })
      .waitFor();
    check("goal card retry");
    const expected503 = errors.findIndex((e) => e.includes("status of 503"));
    assert(expected503 >= 0);
    expectedErrors.push(...errors.splice(expected503, 1));
    slow = true;
    await f.getByRole("tab", { name: "User 2", exact: true }).click();
    await f.getByRole("tab", { name: "User 1", exact: true }).click();
    await f.getByRole("tab", { name: "User 2", exact: true }).click();
    await settle(f);
    assert((await f.locator("main").innerText()).includes("Scope 2"));
    assert(!(await f.locator("main").innerText()).includes("Scope 1"));
    check("out of order goal scope responses");
    slow = false;
    freshnessFixture = true;
    await f.goto(base + "/networth");
    await settle(f);
    assert(
      (await f.locator("main").innerText()).includes(
        "connection needs attention",
      ),
    );
    assert(
      (await f.locator("[data-balance-freshness].text-amber-200").count()) > 0,
    );
    check("old balance and reauth freshness warning");
    freshnessFixture = false;
    businessFailure = true;
    await f.goto(base + "/business");
    await f.getByRole("tab", { name: "Business", exact: true }).click();
    await settle(f);
    const accountCard = f
      .locator("main section")
      .filter({
        has: f.getByRole("heading", { name: "Business accounts", exact: true }),
      });
    await accountCard
      .getByRole("button", { name: "Retry", exact: true })
      .waitFor();
    assert((await f.locator("main").innerText()).includes("Income"));
    businessFailure = false;
    await accountCard
      .getByRole("button", { name: "Retry", exact: true })
      .click();
    await settle(f);
    assert.equal(
      await accountCard
        .getByRole("button", { name: "Retry", exact: true })
        .count(),
      0,
    );
    const account503 = errors.findIndex((e) => e.includes("status of 503"));
    assert(account503 >= 0);
    expectedErrors.push(...errors.splice(account503, 1));
    check("Business independent account card retry");
    // History and real streaming transport against staging-only deterministic stub.
    await f.goto(base + "/ask");
    await settle(f);
    await f.getByRole("button", { name: "History", exact: true }).click();
    await f.getByRole("button", { name: "Budget $300 User 1" }).click();
    await settle(f);
    await f
      .getByRole("button", { name: "Jump to latest ↓", exact: true })
      .waitFor({ state: "hidden" });
    await f.locator("[data-chat-scroll]").evaluate((n) => (n.scrollTop = 0));
    await f
      .getByRole("button", { name: "Jump to latest ↓", exact: true })
      .waitFor();
    await f
      .getByRole("button", { name: "Jump to latest ↓", exact: true })
      .click();
    await f.waitForTimeout(100);
    assert(
      await f
        .locator("[data-chat-scroll]")
        .evaluate((n) => n.scrollHeight - n.scrollTop - n.clientHeight < 80),
    );
    check("history and jump to latest");
    await f.getByRole("button", { name: "Hide balances", exact: true }).click();
    await maskCheck(f, "chat markdown and history");
    await f.getByRole("button", { name: "Show balances", exact: true }).click();
    const textarea = f.getByRole("textbox", { name: "Message", exact: true });
    const initial = (await textarea.boundingBox()).height;
    await textarea.fill("One\nTwo\nThree\nFour\nFive\nSix\nSeven\nEight");
    assert((await textarea.boundingBox()).height > initial);
    assert((await textarea.boundingBox()).height <= 144);
    await textarea.fill("");
    assert.equal((await textarea.boundingBox()).height, initial);
    check("textarea growth and shrink");
    await f.setViewportSize({width:390,height:450});
    await f.evaluate(()=>{const banner=document.createElement('div');banner.id='fixture-banner';banner.style.height='50px';banner.textContent='Connection needs attention';document.querySelector('main').before(banner);});await f.waitForTimeout(100);
    let composer=await textarea.boundingBox(),nav=await f.getByRole('navigation',{name:'Mobile navigation',exact:true}).boundingBox();assert(composer.y+composer.height<=nav.y,'composer below connection notice');
    await f.evaluate(()=>document.getElementById('fixture-banner').remove());await f.waitForTimeout(100);composer=await textarea.boundingBox();assert(composer.y+composer.height<=nav.y);await f.setViewportSize({width:390,height:844});check('composer follows connection notice layout changes');
    if (!live) {
      await textarea.fill("Layout test only");
      await f.getByRole("button", { name: "Send", exact: true }).click();
      await f.getByRole("button", { name: "Stop", exact: true }).waitFor();
      await f.waitForTimeout(600);
      await f.locator("[data-chat-scroll]").evaluate((n) => (n.scrollTop = 0));
      await f
        .getByRole("button", { name: "Jump to latest ↓", exact: true })
        .waitFor();
      const top = await f
        .locator("[data-chat-scroll]")
        .evaluate((n) => n.scrollTop);
      await f.waitForTimeout(800);
      assert.equal(
        await f.locator("[data-chat-scroll]").evaluate((n) => n.scrollTop),
        top,
        "stream stole scroll",
      );
      await f
        .getByRole("button", { name: "Jump to latest ↓", exact: true })
        .click();
      await f.waitForTimeout(400);
      assert(
        await f
          .locator("[data-chat-scroll]")
          .evaluate((n) => n.scrollHeight - n.scrollTop - n.clientHeight < 80),
        "stream follows bottom",
      );
      await f.getByRole("button", { name: "Stop", exact: true }).click();
      await f.getByRole("button", { name: "Send", exact: true }).waitFor();
      check(
        "SSE incremental stream, scroll preservation, auto-follow and Stop",
      );
      await textarea.fill("Complete stub");
      await f.getByRole("button", { name: "Send", exact: true }).click();
      await f
        .getByRole("button", { name: "Send", exact: true })
        .waitFor({ timeout: 15000 });
      assert(
        (await f.locator("main").innerText()).includes("Staging reply 59"),
      );
      check("SSE completes");
    }
    await noOverflow(f, "final chat");
  }
  assert.equal(writes.length, 0, "unexpected real writes");
  assert.equal(errors.length, 0, "console errors " + errors.join("\n"));
  fs.writeFileSync(
    path.join(out, "regression.json"),
    JSON.stringify(
      {
        count: checks.length,
        checks,
        errors,
        expectedErrors,
        writes,
        mockedWrites,
        live,
      },
      null,
      2,
    ),
  );
  console.log(
    checks.length +
      " regression groups passed; no real writes, console errors or overflow",
  );
  await browser.close();
})().catch((e) => {
  fs.writeFileSync(
    path.join(out, "failure.json"),
    JSON.stringify({ error: e.stack, checks, errors, writes }, null, 2),
  );
  console.error(e);
  process.exit(1);
});
