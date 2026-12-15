// v2 : le shell hors ligne n'est remplacé que par une version complète (voir `keepShell`). Le changement de nom purge
// à l'activation les caches des versions précédentes, y compris un shell v1 resté incomplet.
const CACHE_NAME = "minefleet-shell-v2";
const STATIC_FILES = [
  "/manifest.webmanifest",
  "/assets/minefleet-icon.svg",
  "/assets/mining-login.png",
];

/** Fichiers générés (Vite) qu'un index.html référence. */
function shellAssets(html) {
  return [...new Set([...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((match) => match[1]))];
}

/** Fichier généré téléchargé pour de bon : une page HTML (repli d'un serveur, page d'erreur) n'en est pas un. */
async function fetchAsset(path) {
  const response = await fetch(path, { cache: "no-cache" });
  const type = response.headers.get("Content-Type") || "";
  if (!response.ok || type.includes("text/html")) throw new Error(`Fichier ${path} indisponible.`);
  return response;
}

/**
 * Garde un index.html comme shell hors ligne seulement s'il est complet : il charge un script de l'application et
 * chacun de ses fichiers est en cache. Une mise à jour interrompue par la perte du réseau, ou une page servie en 200
 * qui n'est pas le shell (maintenance, erreur d'un intermédiaire), laissent donc le shell précédent intact : sinon
 * l'application ne démarrait plus hors ligne. Les fichiers versionnés déjà en cache ne sont pas retéléchargés, et
 * rien n'est écrit tant que tous ne sont pas téléchargés.
 */
async function keepShell(response) {
  const html = await response.clone().text();
  const assets = shellAssets(html);
  if (!assets.some((path) => path.endsWith(".js"))) throw new Error("Shell MINEFLEET invalide.");
  const cache = await caches.open(CACHE_NAME);
  const missing = [];
  for (const path of assets) if (!(await cache.match(path))) missing.push(path);
  const fetched = await Promise.all(missing.map(async (path) => [path, await fetchAsset(path)]));
  for (const [path, asset] of fetched) await cache.put(path, asset);
  await cache.put("/index.html", response);
}

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const indexResponse = await fetch("/index.html", { cache: "no-cache" });
    if (!indexResponse.ok) throw new Error("Le shell MINEFLEET est indisponible.");
    const cache = await caches.open(CACHE_NAME);
    await cache.addAll(STATIC_FILES);
    await keepShell(indexResponse);
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) => Promise.all(names.filter((name) => name !== CACHE_NAME).map((name) => caches.delete(name))))
      .then(() => self.clients.claim()),
  );
});

function cachedShell() {
  return caches.match("/index.html", { ignoreVary: true });
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);

  // Les données authentifiées et les mutations restent exclusivement gérées par l'API.
  if (request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;

  if (request.mode === "navigate") {
    const network = fetch(request);
    // Le shell est mis à jour en arrière-plan ; un échec (réseau perdu, page qui n'est pas le shell) garde l'ancien.
    event.waitUntil(network.then((response) => (response.ok ? keepShell(response.clone()) : undefined)).catch(() => undefined));
    event.respondWith(
      network
        .then(async (response) => {
          // Serveur indisponible (déploiement, passerelle) : le shell en cache ouvre quand même les saisies locales.
          if (response.status >= 500) return (await cachedShell()) ?? response;
          return response;
        })
        .catch(async () => (await cachedShell()) ?? Response.error()),
    );
    return;
  }

  if (["script", "style", "image", "font"].includes(request.destination)) {
    event.respondWith(
      caches.match(request, { ignoreVary: true }).then((cached) => cached ?? fetch(request).then((response) => {
        // Copie prise AVANT de rendre la réponse : la page lit aussitôt le corps, un clone tardif échouerait.
        const type = response.headers.get("Content-Type") || "";
        if (response.ok && !type.includes("text/html")) {
          const copy = response.clone();
          event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.put(request, copy)).catch(() => undefined));
        }
        return response;
      })),
    );
  }
});
