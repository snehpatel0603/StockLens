const el = (id) => document.getElementById(id);
const clock = (time) =>
  new Date(time).toLocaleString("en-US", {
    timeZone: "America/New_York",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }) + " ET";
const node = (tag, text) => {
  const n = document.createElement(tag);
  n.textContent = text;
  return n;
};

function renderGroup(label, feed) {
  const group = document.createElement("section");
  group.append(node("h3", label));
  if (!feed?.available || !feed.items.length) {
    group.append(
      node(
        "p",
        feed?.available
          ? "No matching headlines in the past 24 hours."
          : "Feed unavailable. Retrying automatically.",
      ),
    );
    return group;
  }
  group.append(
    node(
      "small",
      feed.negative +
        " negative · " +
        feed.positive +
        " positive · " +
        feed.items.length +
        " headlines reviewed",
    ),
  );
  const more = document.createElement("details");
  more.append(node("summary", "View " + (feed.items.length - 3) + " more"));
  feed.items.forEach((item, i) => {
    const story = document.createElement("div");
    story.className = "story";
    const tone = node("b", item.tone === "Mixed" ? "Unclear" : item.tone);
    tone.className =
      item.tone === "Bearish"
        ? "negative"
        : item.tone === "Bullish"
          ? "positive"
          : "";
    const meta = node(
      "small",
      " · " +
        item.source +
        " · " +
        clock(item.time) +
        (item.focused ? "" : " · Context only"),
    );
    meta.prepend(tone);
    const title = node(item.link ? "a" : "span", item.title);
    if (item.link) {
      title.href = item.link;
      title.target = "_blank";
      title.rel = "noopener noreferrer";
    }
    story.append(meta, title);
    (i < 3 ? group : more).append(story);
  });
  if (feed.items.length > 3) group.append(more);
  return group;
}

export function newsPanel(api, onUpdate) {
  let timer,
    active,
    syndicated,
    version = 0;
  async function check() {
    clearTimeout(timer);
    if (!active || document.hidden) return;
    const id = ++version;
    let result;
    try {
      result = await api(
        (syndicated ? "public-news/" : "news/") + encodeURIComponent(active),
      );
    } catch {
      result = {};
    }
    if (id !== version) return;
    el("news-time").textContent = result.company
      ? (syndicated
          ? [
              ...new Set(
                [result.company.feed, result.market?.feed].filter(Boolean),
              ),
            ].join(" / ") || "Public news"
          : "Alpaca") +
        " · Checked " +
        clock(result.company.checked)
      : "Update unavailable";
    el("news-lists").replaceChildren(
      renderGroup(active, result.company),
      renderGroup(
        syndicated ? "Market · SPY" : "Market · SPY & QQQ",
        result.market,
      ),
    );
    onUpdate(result);
    timer = setTimeout(check, syndicated ? 600000 : 120000);
  }
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) check();
  });
  return (symbol, usePublicFeed = false) => {
    syndicated = usePublicFeed;
    active = symbol;
    version++;
    clearTimeout(timer);
    el("news").hidden = !symbol;
    el("news-time").textContent = "";
    el("news-lists").replaceChildren();
    if (symbol) check();
  };
}
