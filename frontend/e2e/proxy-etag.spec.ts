/**
 * G03 : écritures versionnées (ETag / If-Match) à travers un vrai proxy Caddy.
 *
 * Un proxy qui compresse la réponse suffixe l'ETag ("7-zstd") ; le navigateur le renvoie tel quel dans If-Match.
 * Deux proxys devant la même API : le Caddyfile livré (infra/deploy), qui ne compresse pas /api, et un proxy qui
 * compresse tout, pour vérifier que l'application accepte encore l'ETag suffixé.
 */
import { expect, test, type Page } from "@playwright/test";

import { account, uiLogin } from "./fixtures";

const DELIVERED = process.env.MF_PROXY_DELIVERED_URL ?? "";
const COMPRESSING = process.env.MF_PROXY_COMPRESSING_URL ?? "";

interface Reply { status: number; etag: string | null; encoding: string | null; code: string | null; body: Record<string, unknown> }

/** Requête émise par le navigateur lui-même : c'est lui qui négocie la compression et relit l'ETag. */
function browserFetch(page: Page, path: string, init: { token: string; method?: string; ifMatch?: string; body?: object }): Promise<Reply> {
  return page.evaluate(async ({ path, init }) => {
    const response = await fetch(`/api/v1${path}`, {
      method: init.method ?? "GET",
      headers: {
        Authorization: `Bearer ${init.token}`,
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(init.ifMatch ? { "If-Match": init.ifMatch } : {}),
      },
      body: init.body ? JSON.stringify(init.body) : undefined,
    });
    const body = await response.json().catch(() => ({}));
    return { status: response.status, etag: response.headers.get("ETag"), encoding: response.headers.get("Content-Encoding"), code: body.code ?? null, body };
  }, { path, init });
}

for (const [name, url, suffixed] of [["livré", DELIVERED, false], ["qui compresse tout", COMPRESSING, true]] as const) {
  test(`modification versionnée à travers le proxy ${name}`, async ({ browser }) => {
    expect(url, "démarrer les proxys Caddy (job e2e-isolation)").not.toBe("");
    const page = await (await browser.newContext({ baseURL: url })).newPage();
    const admin = account("TENANT_ADMIN");
    const opened = await page.goto("/connexion");
    expect(opened!.status()).toBe(200);
    await uiLogin(page, admin); // l'interface et le cookie de session passent aussi par le proxy

    const token = await page.evaluate(async (data) => {
      const response = await fetch("/api/v1/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
      return (await response.json()).access_token as string;
    }, { workspace_code: admin.workspace, email: admin.email, password: admin.password });
    const list = await browserFetch(page, "/vehicles?page=1&page_size=1", { token });
    const vehicle = (list.body.items as { vehicle_id: string }[])[0]!;
    const path = `/vehicles/${vehicle.vehicle_id}`;

    // Caddy laisse les réponses de moins de 512 octets telles quelles : la fiche doit être assez longue.
    const initial = await browserFetch(page, path, { token });
    const padded = await browserFetch(page, path, { token, method: "PATCH", ifMatch: initial.etag!, body: { notes: "Note fictive. ".repeat(60) } });
    expect(padded.status, JSON.stringify(padded.body)).toBe(200);

    const first = await browserFetch(page, path, { token });
    expect(first.status).toBe(200);
    // Sans ce constat, l'essai passerait sans rien prouver.
    if (suffixed) {
      expect(first.encoding).toMatch(/^(zstd|gzip)$/);
      expect(first.etag).toMatch(/^(W\/)?"\d+-(zstd|gzip)"$/);
    } else {
      expect(first.encoding).toBeNull();
      expect(first.etag).toMatch(/^"\d+"$/);
    }

    const change = (ifMatch?: string) => browserFetch(page, path, { token, method: "PATCH", ifMatch, body: { model: `Essai proxy ${Date.now()}` } });
    const saved = await change(first.etag!);
    expect(saved.status, JSON.stringify(saved.body)).toBe(200);
    // Version périmée : refusée, même suffixée. Version absente : refusée aussi.
    const stale = await change(first.etag!);
    expect([stale.status, stale.code]).toEqual([409, "VERSION_CONFLICT"]);
    expect((await change()).code).toBe("IF_MATCH_REQUIRED");
    expect((await change(saved.etag!)).status).toBe(200);
  });
}
