import { highlights } from "./highlights.js";
import { factsFor, watchFacts } from "./facts.js";
// The browser holds only an HttpOnly session cookie. Saved symbols live in Postgres.
const el = (id) => document.getElementById(id);
async function send(path, method = "GET", body) {
  const response = await fetch("/api/" + path, {
    method,
    cache: "no-store",
    headers: { "X-StockLens": "1", "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw Error("Account service unavailable.");
  const data = await response.json();
  if (!response.ok)
    throw Object.assign(Error(data.detail || "Please retry."), {
      status: response.status,
    });
  return data;
}

import { usd, pct, sign, zone } from "./charts.js";

export function watchlist(load) {
  let symbols = new Set(),
    signedIn = false,
    busy = false,
    generation = 0;
  const overview = highlights(load, send);
  const dialog = el("auth");
  const message = () => el(dialog.open ? "auth-message" : "account-message");
  el("login-button").onclick = () => dialog.showModal();
  el("dismiss").onclick = () => dialog.close();
  dialog.onclose = () => {
    el("password").value = "";
    el("auth-message").textContent = "";
    el("auth-message").classList.remove("confirmed");
  };
  document.addEventListener("click", (e) => {
    if (!el("profile").contains(e.target)) el("profile").open = false;
  });
  function update() {
    const symbol = el("ticker").textContent;
    el("save-stock").hidden = !signedIn || !symbol;
    el("save-stock").textContent = symbols.has(symbol) ? "✓ Saved" : "＋ Watch";
    el("save-stock").disabled = busy || symbols.has(symbol);
    for (const row of el("saved").rows)
      row.classList.toggle("selected", row.dataset.symbol === symbol);
  }
  function reset() {
    generation++;
    signedIn = false;
    overview.show(false);
    symbols.clear();
    el("saved").replaceChildren();
    for (const id of ["handle", "avatar", "account-email", "account-feed"])
      el(id).textContent = "";
    el("session").hidden = el("profile").hidden = true;
    el("login-button").hidden = false;
    update();
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    message().textContent = "";
    const buttons = document.querySelectorAll(
      "#signin button,#session button,#signout",
    );
    buttons.forEach((b) => (b.disabled = true));
    update();
    try {
      await action();
    } catch (error) {
      if (error.status === 401 && signedIn) reset();
      message().textContent = error.message;
    } finally {
      busy = false;
      buttons.forEach((b) => (b.disabled = false));
      update();
    }
  }
  async function prices() {
    const id = ++generation;
    const rows = Array.from(el("saved").rows);
    el("refresh").classList.add("fetching");
    for (const row of rows) {
      const item = {
        ...row.summary,
        symbol: row.dataset.symbol,
        finished: false,
        news: null,
        checking: false,
      };
      row.summary = item;
      row.updateHighlight = (trade, change) =>
        overview.quote(row, row.summary.data, trade, change);
      factsFor(item.symbol).then((facts) => {
        item.facts = facts;
        overview.schedule();
      });
    }
    overview.schedule();
    async function worker() {
      while (rows.length && generation === id) {
        const row = rows.shift();
        const [, price, change] = row.cells;
        const when = row.querySelector("small");
        try {
          const data = await send(
            "quote/" + encodeURIComponent(row.dataset.symbol) + "?screen=true",
          );
          if (id !== generation) return;
          row.dataset.day = data.as_of || "";
          row.dataset.close = data.last_close || "";
          const trade = data.quote;
          if (
            row.dataset.time &&
            Date.parse(row.dataset.time) > Date.parse(trade?.time || 0) &&
            row.dataset.day === row.dataset.previous &&
            row.lastTrade
          ) {
            overview.quote(
              row,
              data,
              row.lastTrade,
              row.lastTrade.price / data.last_close - 1,
            );
            continue;
          }
          row.lastTrade = trade;
          overview.quote(row, data, trade, data.session_return);
          row.dataset.time = trade?.time || "";
          const stamp = trade
            ? new Date(trade.time).toLocaleString("en-US", {
                timeZone: "America/New_York",
                month: "short",
                day: "numeric",
                hour: "numeric",
                minute: "2-digit",
                hour12: false,
              }) + " ET"
            : data.as_of;
          when.textContent = trade
            ? stamp
            : stamp
              ? "Close · " + stamp
              : "No close";
          row.title = (trade?.source || data.source) + " · " + when.textContent;
          price.textContent = usd(trade?.price ?? data.last_close);
          const delta = data.session_return;
          change.textContent = delta == null ? "—" : sign(delta) + pct(delta);
          change.className = delta == null ? "" : zone(delta);
        } catch (error) {
          if (generation !== id) return;
          if (error.status === 401) {
            reset();
            message().textContent = "Session expired. Sign in again.";
            return;
          }
          overview.quote(row, null, null, null);
          price.textContent = change.textContent = "—";
          when.textContent = "Unavailable";
          row.title = error.message;
        }
      }
    }
    await Promise.all([worker(), worker()]);
    if (generation === id) el("refresh").classList.remove("fetching");
  }
  async function refresh() {
    const rows = await send("watchlist");
    symbols = new Set(rows.map((row) => row.symbol));
    el("saved").replaceChildren();
    overview.show(signedIn && symbols.size > 0);
    el("count").textContent = symbols.size;
    el("empty-list").hidden = !!symbols.size;
    for (const symbol of symbols) {
      const row = el("saved").insertRow();
      row.dataset.symbol = symbol;
      const open = document.createElement("button");
      open.textContent = symbol;
      open.onclick = () => {
        load(symbol);
        if (matchMedia("(max-width:960px)").matches)
          document.querySelector(".desk").scrollIntoView();
      };
      const when = document.createElement("small");
      when.textContent = "Loading…";
      row.insertCell().append(open, when);
      row.insertCell().textContent = "…";
      row.insertCell().textContent = "—";
      watchFacts(row);
      const remove = document.createElement("button");
      remove.textContent = "×";
      remove.setAttribute("aria-label", "Remove " + symbol);
      remove.onclick = () =>
        run(async () => {
          await send("watchlist/" + encodeURIComponent(symbol), "DELETE");
          await refresh();
        });
      row.insertCell().append(remove);
    }
    prices();
  }
  async function init() {
    const account = await send("account");
    if (!account.enabled) return;
    el("accounts").hidden = false;
    el("team-notice").hidden = !account.team_notice;
    if (!account.email) {
      reset();
      return;
    }
    signedIn = true;
    el("login-button").hidden = true;
    el("profile").hidden = el("session").hidden = false;
    el("handle").textContent = account.email.split("@")[0];
    el("account-email").textContent = account.email;
    el("avatar").textContent = account.email[0].toUpperCase();
    el("account-feed").textContent = account.alpaca
      ? "Personal · Alpaca"
      : "Public feeds";
    el("feed-note").textContent =
      (account.alpaca
        ? "IEX · 5s during market hours. "
        : "Public feeds · Quotes may be delayed. ") +
      "52W low and high. EPS vs estimates, newest first. ↑ Beat · = Met · ↓ Miss. Dates below symbols are earnings dates.";
    if (account.alpaca) {
      startLive(send);
      el("provider").href = "https://alpaca.markets/data";
      el("provider").textContent = "Alpaca · Personal";
    }
    await refresh();
  }
  el("signin").onsubmit = (e) => {
    e.preventDefault();
    const action = e.submitter?.value || "login";
    run(async () => {
      message().classList.remove("confirmed");
      const credentials = {
        email: el("email").value,
        password: el("password").value,
      };
      el("password").value = "";
      const result = await send("account/" + action, "POST", credentials);
      if (action === "signup" && result.confirmation) {
        message().classList.add("confirmed");
        message().textContent =
          "Check your email to confirm your account, then sign in.";
        return;
      }
      location.reload();
    });
  };
  el("signout").onclick = () =>
    run(async () => {
      generation++;
      await send("account", "DELETE");
      reset();
      location.replace("/");
    });
  function save(symbol) {
    run(async () => {
      await send("watchlist/" + encodeURIComponent(symbol), "PUT");
      el("watch-code").value = "";
      await refresh();
    });
  }
  el("add-stock").onsubmit = (e) => {
    e.preventDefault();
    save(el("watch-code").value.trim());
  };
  el("save-stock").onclick = () => save(el("ticker").textContent);
  el("refresh").onclick = () => run(refresh);
  setInterval(() => {
    if (
      signedIn &&
      !busy &&
      !document.hidden &&
      !el("refresh").classList.contains("fetching")
    )
      prices();
  }, 300000);
  run(init);
  return update;
}

// Keep display ticks independent of daily report state and model inputs.
export function startLive(request) {
  let pending = false,
    timer,
    stopped = false;
  const status = el("live-status");
  const stamp = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
  function reportSymbol() {
    return el("company").hidden ? "" : el("ticker").textContent;
  }
  function notice(text, paused = false) {
    status.hidden = !text;
    status.textContent = text;
    status.classList.toggle("paused", paused);
  }
  async function tick() {
    if (pending || stopped) return;
    clearTimeout(timer);
    let delay = 5000;
    pending = true;
    try {
      if (document.hidden) return;
      const current = reportSymbol();
      const rows = Array.from(el("saved").rows);
      const codes = [
        ...new Set(
          [current, ...rows.map((row) => row.dataset.symbol)].filter(Boolean),
        ),
      ];
      for (let offset = 0; offset < codes.length; offset += 50) {
        const batch = codes.slice(offset, offset + 50);
        const data = await request(
          "live?symbols=" + encodeURIComponent(batch.join(",")),
        );
        if (!data.open) {
          notice("Market closed · Updates resume at the next session", true);
          delay = 60000;
          break;
        }
        if (offset === 0 && current && current === reportSymbol()) {
          const trade = data.trades[current];
          if (trade) {
            el("price").textContent = usd(trade.price);
            el("quote-date").textContent =
              "Alpaca IEX · " + stamp.format(new Date(trade.time)) + " ET";
            document.dispatchEvent(
              new CustomEvent("stock-trade", {
                detail: { symbol: current, trade },
              }),
            );
            notice("Checking for trades every 5s");
          } else notice("No current IEX trade · Checking every 5s", true);
        }
        for (const row of rows) {
          const trade = data.trades[row.dataset.symbol];
          if (
            !trade ||
            !row.isConnected ||
            Date.parse(row.dataset.time) > Date.parse(trade.time)
          )
            continue;
          row.dataset.time = trade.time;
          row.dataset.previous = data.previous;
          row.lastTrade = trade;
          row.cells[1].textContent = usd(trade.price);
          const when = stamp.format(new Date(trade.time)) + " ET";
          row.querySelector("small").textContent = when;
          row.title = "Alpaca IEX · " + when;
          const change = row.cells[2];
          if (
            row.dataset.day === data.previous &&
            Number(row.dataset.close) > 0
          ) {
            const delta = trade.price / Number(row.dataset.close) - 1;
            row.updateHighlight?.(trade, delta);
            change.textContent = sign(delta) + pct(delta);
            change.className = zone(delta);
          } else {
            row.updateHighlight?.(trade, null);
            change.textContent = "—";
            change.className = "";
          }
        }
      }
    } catch (error) {
      if (error.status === 401 || error.status === 403) {
        stopped = true;
        location.reload();
        return;
      }
      notice("Price updates paused · Retrying shortly", true);
      delay = 15000;
    } finally {
      pending = false;
      if (!stopped) timer = setTimeout(tick, delay);
    }
  }
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) tick();
  });
  tick();
}
