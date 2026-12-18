/**
 * Service worker de production (`public/sw.js`) exécuté dans un environnement simulé : Cache Storage, réseau et
 * événements du cycle de vie (install, activate, fetch). Émulation seulement : le comportement d'un navigateur
 * Android réel (mise en veille, éviction du stockage) reste à vérifier sur appareil.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it, vi } from "vitest";

const ORIGIN = "https://minefleet.test";
const SOURCE = readFileSync(resolve(process.cwd(), "public/sw.js"), "utf8");

type Route = () => Response | Promise<Response>;
type Listener = (event: Record<string, unknown>) => void;
/** Ce que la page reçoit : statut et contenu, lus dès la réponse du worker. */
type Served = { status: number; ok: boolean; text: string };

const shellHtml = (version: string) =>
  `<!doctype html><html lang="fr"><head>` +
  `<script type="module" crossorigin src="/assets/index-${version}.js"></script>` +
  `<link rel="stylesheet" crossorigin href="/assets/index-${version}.css">` +
  `<link rel="icon" href="/assets/minefleet-icon.svg" type="image/svg+xml" />` +
  `</head><body><div id="root"></div></body></html>`;

const ok = (body: string, type: string) => () => new Response(body, { status: 200, headers: { "Content-Type": type } });
const offline: Route = () => {
  throw new TypeError("Failed to fetch");
};

/** Version publiée sur le serveur : shell, fichiers générés et fichiers statiques. */
function release(version: string): Record<string, Route> {
  return {
    "/index.html": ok(shellHtml(version), "text/html"),
    "/": ok(shellHtml(version), "text/html"),
    [`/assets/index-${version}.js`]: ok(`console.log("${version}")`, "text/javascript"),
    [`/assets/index-${version}.css`]: ok("body{}", "text/css"),
    "/manifest.webmanifest": ok("{}", "application/manifest+json"),
    "/assets/minefleet-icon.svg": ok("<svg/>", "image/svg+xml"),
    "/assets/mining-login.png": ok("png", "image/png"),
  };
}

function pathOf(input: unknown): string {
  const raw = typeof input === "string" ? input : (input as { url: string }).url;
  return new URL(raw, ORIGIN).pathname;
}

/** Charge `sw.js` comme le ferait le navigateur, avec un réseau et un Cache Storage simulés. */
function bootWorker(initial: Record<string, Route>) {
  const network = { routes: { ...initial } as Record<string, Route>, calls: [] as string[], online: true };
  const fetchMock = vi.fn(async (input: unknown) => {
    const path = pathOf(input);
    network.calls.push(path);
    if (!network.online) throw new TypeError("Failed to fetch");
    const route = network.routes[path];
    if (route) return route();
    // Comme le serveur statique (Caddy) : une route de l'application est servie par index.html.
    const spa = network.routes["/index.html"];
    if (spa && !path.startsWith("/assets/") && !path.startsWith("/api/")) return spa();
    return new Response("absent", { status: 404 });
  });
  const stores = new Map<string, Map<string, Response>>();
  const cacheFor = (name: string) => {
    const entries = stores.get(name)!;
    return {
      match: async (input: unknown) => entries.get(pathOf(input))?.clone(),
      put: async (input: unknown, response: Response) => {
        entries.set(pathOf(input), response.clone());
      },
      // Comme le navigateur : tout ou rien.
      addAll: async (inputs: unknown[]) => {
        const fetched: [string, Response][] = [];
        for (const input of inputs) {
          const response = await fetchMock(input);
          if (!response.ok) throw new TypeError(`addAll: ${pathOf(input)} ${response.status}`);
          fetched.push([pathOf(input), response]);
        }
        for (const [path, response] of fetched) entries.set(path, response);
      },
      add: async (input: unknown) => {
        const response = await fetchMock(input);
        if (!response.ok) throw new TypeError(`add: ${pathOf(input)} ${response.status}`);
        entries.set(pathOf(input), response);
      },
      keys: async () => [...entries.keys()].map((path) => new Request(`${ORIGIN}${path}`)),
      delete: async (input: unknown) => entries.delete(pathOf(input)),
    };
  };
  // Cache Storage réel : chaque appel aboutit dans une tâche ultérieure (stockage hors du worker).
  const later = () => new Promise((r) => setTimeout(r, 0));
  const caches = {
    open: async (name: string) => {
      await later();
      if (!stores.has(name)) stores.set(name, new Map());
      return cacheFor(name);
    },
    keys: async () => [...stores.keys()],
    delete: async (name: string) => stores.delete(name),
    has: async (name: string) => stores.has(name),
    match: async (input: unknown) => {
      await later();
      for (const entries of stores.values()) {
        const hit = entries.get(pathOf(input));
        if (hit) return hit.clone();
      }
      return undefined;
    },
  };
  const listeners = new Map<string, Listener>();
  const self = {
    location: new URL(`${ORIGIN}/sw.js`),
    addEventListener: (type: string, listener: Listener) => listeners.set(type, listener),
    skipWaiting: vi.fn(async () => undefined),
    clients: { claim: vi.fn(async () => undefined) },
  };
  // Le worker ne doit jamais toucher à la file hors ligne : tout accès à IndexedDB fait échouer le test.
  const forbidden = new Proxy({}, {
    get() {
      throw new Error("Le service worker ne doit pas accéder à IndexedDB");
    },
  });
  Object.defineProperty(self, "indexedDB", { get: () => forbidden });
  new Function("self", "caches", "fetch", "indexedDB", SOURCE)(self, caches, fetchMock, forbidden);

  const settle = async () => {
    for (let i = 0; i < 20; i += 1) await new Promise((r) => setTimeout(r, 0));
  };

  async function lifecycle(type: "install" | "activate"): Promise<void> {
    let work: Promise<unknown> = Promise.resolve();
    listeners.get(type)!({ waitUntil: (promise: Promise<unknown>) => { work = promise; } });
    await work;
  }

  /**
   * Requête interceptée : `undefined` si le worker laisse passer (le navigateur va alors au réseau). Comme le
   * navigateur, la page lit le corps de la réponse dès que `respondWith` aboutit : un `clone()` tardif échoue.
   */
  async function request(
    path: string,
    init: { method?: string; mode?: string; destination?: string; origin?: string } = {},
  ): Promise<Served | undefined> {
    let responded: Promise<Response> | undefined;
    const pending: Promise<unknown>[] = [];
    listeners.get("fetch")!({
      request: {
        url: `${init.origin ?? ORIGIN}${path}`,
        method: init.method ?? "GET",
        mode: init.mode ?? "cors",
        destination: init.destination ?? "",
        headers: new Headers(),
      },
      respondWith: (value: Response | Promise<Response>) => { responded = Promise.resolve(value); },
      waitUntil: (promise: Promise<unknown>) => { pending.push(promise); },
    });
    const delivered = responded?.then(
      (response) => ({ status: response.status, ok: response.ok, body: response.text() }),
      () => ({ status: 0, ok: false, body: Promise.resolve("") }),
    );
    const result = delivered ? await delivered : undefined;
    const text = result ? await result.body : "";
    await Promise.allSettled(pending);
    await settle();
    return result ? { status: result.status, ok: result.ok, text } : undefined;
  }

  const navigate = (path: string) => request(path, { mode: "navigate", destination: "document" });

  /** L'application démarre-t-elle hors ligne ? Shell servi ET chacun de ses fichiers générés disponible. */
  async function bootsOffline(path = "/mes-saisies"): Promise<{ html: string; missing: string[] }> {
    network.online = false;
    const shell = await navigate(path);
    if (!shell || !shell.ok) return { html: "", missing: ["/index.html"] };
    const html = shell.text;
    const assets = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1]!);
    const missing: string[] = [];
    for (const asset of assets) {
      const destination = asset.endsWith(".js") ? "script" : asset.endsWith(".css") ? "style" : "image";
      const response = await request(asset, { destination });
      if (!response || !response.ok) missing.push(asset);
    }
    return { html, missing };
  }

  return { network, stores, self, lifecycle, request, navigate, bootsOffline, settle };
}

async function installed(version = "v1") {
  const worker = bootWorker(release(version));
  await worker.lifecycle("install");
  await worker.lifecycle("activate");
  return worker;
}

describe("service worker : cycle de vie", () => {
  it("installe un shell complet puis prend la main sans attendre", async () => {
    const worker = await installed();
    expect(worker.self.skipWaiting).toHaveBeenCalledOnce();
    expect(worker.self.clients.claim).toHaveBeenCalledOnce();
    const { html, missing } = await worker.bootsOffline();
    expect(html).toContain("/assets/index-v1.js");
    expect(missing).toEqual([]);
  });

  it("une installation sans shell échoue entièrement : l'ancien worker reste en place", async () => {
    const worker = bootWorker({ ...release("v1"), "/index.html": () => new Response("indisponible", { status: 503 }) });
    await expect(worker.lifecycle("install")).rejects.toThrow();
    expect(worker.self.skipWaiting).not.toHaveBeenCalled();
  });

  it("une installation interrompue (fichier généré injoignable) échoue au lieu de garder un shell incomplet", async () => {
    const worker = bootWorker({ ...release("v1"), "/assets/index-v1.js": offline });
    await expect(worker.lifecycle("install")).rejects.toThrow();
    expect(worker.self.skipWaiting).not.toHaveBeenCalled();
  });

  it("l'activation supprime les caches des versions précédentes du worker", async () => {
    const worker = bootWorker(release("v2"));
    worker.stores.set("minefleet-shell-v0", new Map([["/index.html", new Response(shellHtml("v0"))]]));
    await worker.lifecycle("install");
    await worker.lifecycle("activate");
    expect(worker.stores.size).toBe(1);
    expect([...worker.stores.keys()][0]).not.toBe("minefleet-shell-v0");
  });
});

describe("service worker : données authentifiées jamais mises en cache", () => {
  it.each([
    ["/api/v1/auth/me", "GET", ""],
    ["/api/v1/hse/incidents?site_id=s1", "GET", ""],
    ["/api/v1/evidence/abc/content", "GET", "image"],
    ["/api/v1/hse/incidents", "POST", ""],
    ["/api/v1/auth/logout", "POST", ""],
    // Surfaces des phases 9 et 11 (P11-21) : rapports, cockpits, API analytique, synthèse IA.
    ["/api/v1/reports/export?report=DIRECTION", "GET", ""],
    ["/api/v1/cockpits?period_days=30", "GET", ""],
    ["/api/v1/analytics/fuel/export?from=2026-12-01&to=2026-12-07", "GET", ""],
    ["/api/v1/data-quality/summary", "GET", ""],
  ])("%s (%s) n'est ni servi ni conservé par le worker", async (path, method, destination) => {
    const worker = await installed();
    worker.network.routes[path.split("?")[0]!] = ok(JSON.stringify({ secret: "compte-a" }), "application/json");
    expect(await worker.request(path, { method, destination })).toBeUndefined();
    for (const entries of worker.stores.values()) {
      expect([...entries.keys()].some((key) => key.startsWith("/api/"))).toBe(false);
    }
  });

  it("une navigation directe vers /api n'est jamais remplacée par le shell en cache", async () => {
    const worker = await installed();
    expect(await worker.navigate("/api/v1/auth/me")).toBeUndefined();
  });

  it("les mutations et les requêtes vers une autre origine passent sans le worker", async () => {
    const worker = await installed();
    expect(await worker.request("/connexion", { method: "POST", mode: "navigate", destination: "document" })).toBeUndefined();
    expect(await worker.request("/tiles/1/2/3.png", { origin: "https://tiles.example.org", destination: "image" })).toBeUndefined();
  });

  it("le cache ne contient que le shell statique : rien de propre à un compte ne survit à la déconnexion", async () => {
    const worker = await installed();
    await worker.navigate("/mes-saisies");
    await worker.request("/api/v1/auth/me", { destination: "" });
    const keys = [...worker.stores.values()].flatMap((entries) => [...entries.keys()]);
    expect(keys.every((key) => key === "/index.html" || key === "/manifest.webmanifest" || key.startsWith("/assets/"))).toBe(true);
  });
});

describe("service worker : nouvelle version déployée", () => {
  it("une mise à jour interrompue par la perte du réseau ne remplace pas le shell hors ligne par un shell incomplet", async () => {
    const worker = await installed("v1");
    // Version v2 publiée : la page se charge, puis le réseau tombe avant le téléchargement de son script.
    worker.network.routes = { ...release("v2"), "/assets/index-v2.js": offline };
    await worker.navigate("/");
    await worker.request("/assets/index-v2.css", { destination: "style" });
    await worker.request("/assets/index-v2.js", { destination: "script" });
    // Rechargement hors ligne : l'application doit démarrer (shell et fichiers cohérents).
    const { missing } = await worker.bootsOffline();
    expect(missing).toEqual([]);
  });

  it("une mise à jour complète devient le shell hors ligne de la nouvelle version", async () => {
    const worker = await installed("v1");
    worker.network.routes = release("v2");
    // Chargement normal de la page : le navigateur demande ensuite ses fichiers générés.
    await worker.navigate("/");
    await worker.request("/assets/index-v2.css", { destination: "style" });
    await worker.request("/assets/index-v2.js", { destination: "script" });
    const { html, missing } = await worker.bootsOffline();
    expect(html).toContain("/assets/index-v2.js");
    expect(missing).toEqual([]);
  });

  it("une page servie en 200 qui n'est pas le shell (maintenance, erreur d'un intermédiaire) ne le remplace pas", async () => {
    const worker = await installed("v1");
    worker.network.routes = { "/": ok("<html><body>Maintenance en cours</body></html>", "text/html") };
    await worker.navigate("/");
    const { html, missing } = await worker.bootsOffline();
    expect(html).toContain("/assets/index-v1.js");
    expect(missing).toEqual([]);
  });

  it("un fichier généré servi comme page HTML (repli du serveur sur index.html) ne valide pas la nouvelle version", async () => {
    const worker = await installed("v1");
    // Serveur qui renvoie index.html en 200 pour un fichier absent : le script v2 n'est pas un script.
    worker.network.routes = { ...release("v2"), "/assets/index-v2.js": ok(shellHtml("v2"), "text/html") };
    await worker.navigate("/");
    const { html, missing } = await worker.bootsOffline();
    expect(html).toContain("/assets/index-v1.js");
    expect(missing).toEqual([]);
  });

  it("un serveur indisponible (502/503/504) pendant un déploiement laisse ouvrir le shell en cache", async () => {
    const worker = await installed("v1");
    for (const status of [502, 503, 504]) {
      worker.network.routes = { "/mes-saisies": () => new Response("Bad gateway", { status }) };
      const response = await worker.navigate("/mes-saisies");
      expect(response?.status).toBe(200);
      expect(response?.text).toContain("/assets/index-v1.js");
    }
  });

  it("une page absente (404) en ligne reste la réponse du serveur", async () => {
    const worker = await installed("v1");
    worker.network.routes = { "/inconnu": () => new Response("absent", { status: 404 }) };
    expect((await worker.navigate("/inconnu"))?.status).toBe(404);
  });

  it("en ligne, la navigation reste servie par le réseau (jamais une ancienne version en cache)", async () => {
    const worker = await installed("v1");
    worker.network.routes = release("v2");
    const response = await worker.navigate("/mes-saisies");
    expect(response?.text).toContain("/assets/index-v2.js");
  });

  it("un fichier chargé par la page (image importée par le code) est gardé pour le hors-ligne", async () => {
    const worker = await installed("v1");
    worker.network.routes["/assets/engin-abc123.png"] = ok("png", "image/png");
    expect((await worker.request("/assets/engin-abc123.png", { destination: "image" }))?.ok).toBe(true);
    worker.network.online = false;
    expect((await worker.request("/assets/engin-abc123.png", { destination: "image" }))?.ok).toBe(true);
  });

  it("un fichier généré déjà en cache n'est pas retéléchargé à chaque navigation", async () => {
    const worker = await installed("v1");
    worker.network.calls.length = 0;
    await worker.navigate("/");
    await worker.navigate("/mes-saisies");
    expect(worker.network.calls.filter((path) => path.startsWith("/assets/index-v1"))).toEqual([]);
  });
});
