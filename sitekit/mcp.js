// Read-only MCP server of a DIF domain, written by patterns.py site (draft, PF07).
//
// Deploy it as a Pages Function at /mcp on a host that runs functions, such as Cloudflare Pages,
// with the site folder as the static assets. It reads only the static files under data/ through the
// ASSETS binding, so it keeps no state and changes only when the site is rebuilt. It answers
// Streamable HTTP POST requests without sessions, for clients that open with initialize.

const SERVER_INFO = { name: __SERVER_NAME__, title: __TITLE__, version: "0.1.0" };
const TERMS = __TERMS__;
const BASE = __BASE__;
const SUPPORTED = ["2025-11-25", "2025-06-18", "2025-03-26"];
const INSTRUCTIONS =
  "A pattern-first domain built with the Domain Intelligence Framework. Use find_patterns for a situation, " +
  "explain_pattern for a pattern's reasons, the studies on its effects, the procedures that use it and the policies or programmes that show it, search for any item, get_item for a record and read_page for a page. " +
  "Patterns are candidates unless their status is reviewed; cite identifiers and evidence strength. " +
  "Research depth says how far the research on an item went, not how strong its evidence is; read_page of /patterns/ compares the patterns. Terms: " + TERMS;

const str = (description) => ({ type: "string", description });
const TOOLS = [
  { name: "search", description: "Search the items of the domain by words. Optionally restrict to a collection, such as patterns or claims.",
    inputSchema: { type: "object", properties: { query: str("Words to search for"), collection: str("Optional collection") }, required: ["query"] } },
  { name: "get_item", description: "Get the JSON record of an item by its identifier, with its status, release and addresses.",
    inputSchema: { type: "object", properties: { id: str("Identifier, such as the id of a pattern") }, required: ["id"] } },
  { name: "read_page", description: "Read the Markdown copy of a page of the site, by its path, such as / or /patterns/.",
    inputSchema: { type: "object", properties: { path: str("Path of the page") }, required: ["path"] } },
  { name: "list_releases", description: "List the releases of the domain with their dates, summaries and checksums.",
    inputSchema: { type: "object", properties: {} } },
  { name: "explain_pattern", description: "Explain a pattern: problem, scenario, arrangement, requirement, forces, its rationale traced to causal claims, propositions and sources, hypotheses, limits, effect evidence, cases, procedures, instruments, rules and relationships. contested_by lists what goes against a claim or pattern. A descriptive pattern has no problem, arrangement or rationale. Also gives its research depth: how far the research went, and the citation links not yet followed.",
    inputSchema: { type: "object", properties: { id: str("Pattern identifier") }, required: ["id"] } },
  { name: "find_patterns", description: "Find the patterns whose scenario and problem match a described situation, ranked by shared words, each with its evidence strength and status.",
    inputSchema: { type: "object", properties: { situation: str("A description of the situation") }, required: ["situation"] } },
];

const STOP = new Set("a an and are as at be by for from has have in is it its of on or that the their them they this to was were when which who with".split(" "));
const words = (s) => new Set((String(s).toLowerCase().match(/[a-z0-9]+/g) || []).filter((w) => w.length > 2 && !STOP.has(w)));

async function asset(env, request, path) {
  const r = await env.ASSETS.fetch(new URL(BASE + path.replace(/^\//, ""), request.url));
  return r.ok ? r : null;
}
async function data(env, request, name) {
  const r = await asset(env, request, "data/" + name);
  if (!r) throw new Error("data file missing: " + name);
  return r.json();
}
const text = (value) => ({ content: [{ type: "text", text: typeof value === "string" ? value : JSON.stringify(value, null, 2) }] });
const fail = (message) => ({ content: [{ type: "text", text: message }], isError: true });

async function call(name, args, env, request) {
  args = args || {};
  if (name === "search") {
    const q = words(args.query || "");
    if (!q.size) return fail("Give some words to search for.");
    const rs = await data(env, request, "search.json");
    const hits = [];
    for (const r of rs) {
      if (args.collection && r.collection !== args.collection) continue;
      const w = words(r.id + " " + r.title + " " + r.text);
      let s = 0;
      for (const x of q) if (w.has(x)) s++;
      if (s) hits.push({ score: s, id: r.id, collection: r.collection, title: r.title, url: r.url });
    }
    hits.sort((a, b) => b.score - a.score);
    return text({ results: hits.slice(0, 20), terms: TERMS });
  }
  if (name === "get_item") {
    const r = await asset(env, request, "id/" + String(args.id || "") + ".json");
    return r ? text(await r.text()) : fail("No item has the identifier " + args.id);
  }
  if (name === "read_page") {
    let p = String(args.path || "/").split("#")[0];
    if (p.startsWith(BASE)) p = "/" + p.slice(BASE.length);
    p = p.replace(/\/+$/, "");
    for (const c of p ? [p + ".md", p + "/index.md"] : ["/index.md"]) {
      const r = await asset(env, request, c);
      if (r) return text(await r.text());
    }
    return fail("No page at " + args.path);
  }
  if (name === "list_releases") return text(await data(env, request, "releases/index.json"));
  if (name === "explain_pattern") {
    const all = await data(env, request, "explain.json");
    const e = all[String(args.id || "").toUpperCase()];
    if (!e) return fail("No pattern has the identifier " + args.id + ". Patterns: " + Object.keys(all).join(", "));
    const { words: _, ...rest } = e;
    return text({ ...rest, terms: TERMS });
  }
  if (name === "find_patterns") {
    const q = words(args.situation || "");
    const all = await data(env, request, "explain.json");
    const ranked = Object.values(all).map((e) => {
      const w = new Set(e.words);
      let s = 0;
      for (const x of q) if (w.has(x)) s++;
      return { score: s, id: e.id, name: e.name, kind: e.kind, strength: e.strength, contested_by: e.contested_by, research_depth: e.research_depth && e.research_depth.summary, status: e.status, scenario: e.scenario, address: e.address };
    }).filter((x) => x.score).sort((a, b) => b.score - a.score);
    return text({ patterns: ranked.slice(0, 8), note: "Ranked by shared words only. Read each pattern's scenario before you apply it.", terms: TERMS });
  }
  return null;
}

async function answer(msg, env, request) {
  const done = (result) => ({ jsonrpc: "2.0", id: msg.id, result });
  const error = (code, message) => ({ jsonrpc: "2.0", id: msg.id ?? null, error: { code, message } });
  if (!msg || msg.jsonrpc !== "2.0" || typeof msg.method !== "string") return error(-32600, "Invalid request");
  if (msg.id === undefined) return null; // a notification
  switch (msg.method) {
    case "initialize": {
      const asked = msg.params && msg.params.protocolVersion;
      return done({ protocolVersion: SUPPORTED.includes(asked) ? asked : SUPPORTED[0], capabilities: { tools: { listChanged: false } },
                    serverInfo: SERVER_INFO, instructions: INSTRUCTIONS });
    }
    case "ping": return done({});
    case "tools/list": return done({ tools: TOOLS });
    case "tools/call": {
      try {
        const r = await call(msg.params && msg.params.name, msg.params && msg.params.arguments, env, request);
        return r ? done(r) : error(-32602, "Unknown tool");
      } catch (e) {
        return done(fail(String(e.message || e)));
      }
    }
    default: return error(-32601, "Method not found");
  }
}

export async function onRequest(context) {
  const { request, env } = context;
  const origin = request.headers.get("Origin");
  if (origin && !origin.startsWith("https://")) return new Response("Origin not allowed", { status: 403 });
  if (request.method !== "POST") {
    return new Response(JSON.stringify({ server: SERVER_INFO, note: "POST JSON-RPC requests to this address. " + INSTRUCTIONS }),
      { status: 405, headers: { "Content-Type": "application/json", Allow: "POST" } });
  }
  let body;
  try { body = await request.json(); } catch { return Response.json({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } }, { status: 400 }); }
  const batch = Array.isArray(body);
  const out = (await Promise.all((batch ? body : [body]).map((m) => answer(m, env, request)))).filter(Boolean);
  if (!out.length) return new Response(null, { status: 202 });
  return Response.json(batch ? out : out[0]);
}
