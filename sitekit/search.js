// Scripts of a DIF domain site: sorting of table columns that carry sort keys, and the search page.

// A column whose cells all carry data-sort gets a button in its heading. The first press puts the
// smallest value first, so the items with the thinnest research come to the top.
(function () {
  for (const table of document.querySelectorAll(".table table")) {
    const body = table.tBodies[0];
    const rows = body ? [...body.rows] : [];
    if (rows.length < 2) continue;
    [...table.tHead.rows[0].cells].forEach((th, c) => {
      const keys = new Map(rows.map((r) => [r, r.cells[c].querySelector("[data-sort]")]));
      if ([...keys.values()].some((k) => !k)) return;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "sort";
      button.append(...th.childNodes);
      th.append(button);
      th.setAttribute("aria-sort", "none");
      button.addEventListener("click", () => {
        const up = th.getAttribute("aria-sort") !== "ascending";
        const value = (r) => Number(keys.get(r).dataset.sort);
        rows.sort((a, b) => (up ? value(a) - value(b) : value(b) - value(a)));
        th.setAttribute("aria-sort", up ? "ascending" : "descending");
        body.append(...rows);
      });
    });
  }
})();

// Search over data/search.json. Only the search page has the box it needs.
(function () {
  const base = __BASE__;
  const box = document.getElementById("q");
  const list = document.getElementById("results");
  if (!box || !list) return;
  let records = null;
  const words = (s) => (s.toLowerCase().match(/[a-z0-9]+/g) || []).filter((w) => w.length > 1);
  async function load() {
    if (!records) records = await (await fetch(base + "data/search.json")).json();
    return records;
  }
  async function run() {
    const q = words(box.value);
    list.replaceChildren();
    if (!q.length) return;
    const rs = await load();
    const scored = [];
    for (const r of rs) {
      const t = (r.id + " " + r.title + " " + r.text).toLowerCase();
      let s = 0;
      for (const w of q) if (t.includes(w)) s += r.title.toLowerCase().includes(w) ? 3 : 1;
      if (q.length === 1 && r.id.toLowerCase() === q[0]) s += 10;
      if (s) scored.push([s, r]);
    }
    scored.sort((a, b) => b[0] - a[0]);
    for (const [, r] of scored.slice(0, 30)) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = r.url;
      a.textContent = r.title;
      li.append(a, " (" + r.collection.replace("-", " ") + ")");
      list.append(li);
    }
    if (!scored.length) list.innerHTML = "<li>No item matches.</li>";
  }
  box.addEventListener("input", run);
  const q = new URLSearchParams(location.search).get("q");
  if (q) { box.value = q; run(); }
})();
