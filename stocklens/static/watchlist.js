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

export function watchlist(load) {
  let symbols = new Set(),
    signedIn = false,
    busy = false;
  function update() {
    const symbol = el("ticker").textContent;
    el("save-stock").hidden = !signedIn || !symbol;
    el("save-stock").textContent = symbols.has(symbol) ? "✓ Saved" : "＋ Watch";
    el("save-stock").disabled = busy || symbols.has(symbol);
  }
  function reset() {
    signedIn = false;
    symbols.clear();
    el("saved").replaceChildren();
    el("account-email").textContent = "";
    el("session").hidden = true;
    el("signin").hidden = false;
    update();
  }
  async function run(action) {
    if (busy) return;
    busy = true;
    el("account-message").textContent = "";
    el("accounts")
      .querySelectorAll("button")
      .forEach((b) => (b.disabled = true));
    update();
    try {
      await action();
    } catch (error) {
      if (error.status === 401) reset();
      el("account-message").textContent = error.message;
    } finally {
      busy = false;
      el("accounts")
        .querySelectorAll("button")
        .forEach((b) => (b.disabled = false));
      update();
    }
  }
  async function refresh() {
    const rows = await send("watchlist");
    symbols = new Set(rows.map((row) => row.symbol));
    el("saved").replaceChildren();
    if (!rows.length)
      el("saved").textContent =
        "No stocks saved yet. Add a ticker or select Watch on a report.";
    for (const symbol of symbols) {
      const chip = document.createElement("span");
      const open = document.createElement("button");
      open.textContent = symbol;
      open.onclick = () => load(symbol);
      const remove = document.createElement("button");
      remove.textContent = "×";
      remove.setAttribute("aria-label", "Remove " + symbol);
      remove.onclick = () =>
        run(async () => {
          await send("watchlist/" + encodeURIComponent(symbol), "DELETE");
          await refresh();
        });
      chip.append(open, remove);
      el("saved").append(chip);
    }
  }
  async function init() {
    const account = await send("account");
    if (!account.enabled) return;
    el("team-notice").hidden = !account.team_notice;
    el("accounts").hidden = false;
    if (!account.email) {
      reset();
      return;
    }
    el("team-notice").hidden = true;
    signedIn = true;
    el("signin").hidden = true;
    el("session").hidden = false;
    el("account-email").textContent = account.email;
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
        el("account-message").textContent =
          "Check your email to confirm your account, then sign in.";
        return;
      }
      await init();
    });
  };
  el("signout").onclick = () =>
    run(async () => {
      await send("account", "DELETE");
      el("signin").reset();
      reset();
      await init();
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
  run(init);
  return update;
}
