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
  const dialog = el("auth");
  const message = () => el(dialog.open ? "auth-message" : "account-message");
  el("login-button").onclick = () => dialog.showModal();
  el("dismiss").onclick = () => dialog.close();
  dialog.onclose = () => {
    el("password").value = "";
    el("auth-message").textContent = "";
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
    async function worker() {
      while (rows.length && generation === id) {
        const row = rows.shift();
        const [, price, change] = row.cells;
        const when = row.querySelector("small");
        try {
          const data = await send(
            "quote/" + encodeURIComponent(row.dataset.symbol),
          );
          if (id !== generation) return;
          const trade = data.quote;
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
        ? "Alpaca · IEX trades or daily closes. "
        : "Public feeds · Quotes may be delayed. ") +
      "Change vs prior close, adjusted for distributions on closing returns.";
    if (account.alpaca) {
      el("provider").href = "https://alpaca.markets/data";
      el("provider").textContent = "Alpaca · Personal";
    }
    await refresh();
  }
  el("signin").onsubmit = (e) => {
    e.preventDefault();
    const action = e.submitter?.value || "login";
    run(async () => {
      const credentials = {
        email: el("email").value,
        password: el("password").value,
      };
      el("password").value = "";
      const result = await send("account/" + action, "POST", credentials);
      if (result.confirmation) {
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
