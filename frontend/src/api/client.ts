// Client HTTP de l'API MINEFLEET 360.
// Jeton d'accès gardé en mémoire uniquement (jamais localStorage) ; le jeton de rafraîchissement est un
// cookie httpOnly que le navigateur envoie seul à /api/v1/auth/refresh (ADR-003).
import { markNetworkFailure, markServerResponse } from "../lib/serverReachability";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

export const API_PREFIX = "/api/v1";

export interface ErrorBody {
  code: string;
  message_fr: string;
  details: unknown;
  request_id: string | null;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string | null;
  /** Délai demandé par le serveur (`Retry-After`, en secondes) ; null s'il n'en impose pas. */
  readonly retryAfterSeconds: number | null;

  constructor(status: number, body: ErrorBody, retryAfterSeconds: number | null = null) {
    super(body.message_fr);
    this.status = status;
    this.code = body.code;
    this.details = body.details;
    this.requestId = body.request_id;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
let onSessionLost: () => void = () => undefined;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

/**
 * Compte (`sub`) porté par un jeton d'accès, lu sans vérification de signature : le serveur reste seul juge de
 * l'authentification. Sert uniquement à ne jamais émettre ni rejouer une requête sous un autre compte que prévu
 * (tablette partagée : un autre onglet peut avoir connecté un autre compte, dont le cookie de rafraîchissement
 * remplace alors celui du premier). Les identifiants de compte sont des UUID uniques entre sociétés.
 */
function subjectOf(token: string | null): string | null {
  const part = token?.split(".")[1];
  if (!part) return null;
  try {
    const base64 = part.replace(/-/g, "+").replace(/_/g, "/");
    const payload: unknown = JSON.parse(atob(base64.padEnd(Math.ceil(base64.length / 4) * 4, "=")));
    const sub = payload && typeof payload === "object" ? (payload as { sub?: unknown }).sub : undefined;
    return typeof sub === "string" && sub.length > 0 ? sub : null;
  } catch {
    return null;
  }
}

/** Compte de la session ouverte dans cet onglet, ou null (aucune session, jeton illisible). */
export function sessionSubject(): string | null {
  return subjectOf(accessToken);
}

/** Erreur locale : la requête n'a pas été émise, car la session ouverte n'est pas celle de l'auteur attendu. */
function accountMismatch(): ApiError {
  return new ApiError(401, {
    code: "SESSION_ACCOUNT_MISMATCH",
    message_fr: "La session ouverte n'est pas celle de l'auteur de cette saisie : reconnectez-vous avec son compte.",
    details: null,
    request_id: null,
  });
}

/**
 * Après un 401 : renouvelle la session, mais seulement pour le même compte. Si le cookie de rafraîchissement
 * appartient désormais à un autre compte (connexion dans un autre onglet), la session de cet onglet est terminée :
 * rien n'est rejoué sous l'autre compte.
 */
async function renewSameAccount(sentWith: string | null): Promise<boolean> {
  if (!(await refreshSession())) {
    onSessionLost();
    return false;
  }
  const before = subjectOf(sentWith);
  if (before !== null && subjectOf(accessToken) !== before) {
    accessToken = null;
    onSessionLost();
    return false;
  }
  return true;
}

export function onSessionExpired(handler: () => void): void {
  onSessionLost = handler;
}

/**
 * Délai `Retry-After` en secondes : nombre de secondes (jusqu'à 6 chiffres) ou date HTTP (IMF-fixdate), bornée de la
 * même façon. Toute autre forme est ignorée (le backoff local s'applique).
 */
export function parseRetryAfter(header: string | null, nowMs: number = Date.now()): number | null {
  const value = header?.trim() ?? "";
  if (/^\d{1,6}$/.test(value)) return Number(value);
  if (!/^[A-Z][a-z]{2}, \d{2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2}:\d{2} GMT$/.test(value)) return null;
  const at = Date.parse(value);
  if (!Number.isFinite(at) || !Number.isFinite(nowMs)) return null;
  return Math.min(999_999, Math.max(0, Math.ceil((at - nowMs) / 1000)));
}

async function parseError(response: Response): Promise<ApiError> {
  const retryAfter = parseRetryAfter(response.headers.get("Retry-After"));
  try {
    return new ApiError(response.status, (await response.json()) as ErrorBody, retryAfter);
  } catch {
    return new ApiError(response.status, {
      code: "NETWORK_ERROR",
      message_fr: "Le serveur est injoignable ou a renvoyé une réponse inattendue.",
      details: null,
      request_id: null,
    }, retryAfter);
  }
}

/** Renouvelle le jeton d'accès via le cookie ; une seule tentative en vol à la fois. */
let lastRefreshNetworkFailure = false;

/** Vrai si le dernier rafraîchissement a échoué faute de réseau (et non parce que la session est invalide). */
export function lastRefreshFailedOffline(): boolean {
  return lastRefreshNetworkFailure;
}

export function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    const startedAt = Date.now();
    try {
      const response = await fetch(`${API_PREFIX}/auth/refresh`, {
        method: "POST",
        credentials: "same-origin",
      });
      markServerResponse(startedAt);
      lastRefreshNetworkFailure = false;
      if (!response.ok) {
        accessToken = null;
        return false;
      }
      const body = (await response.json()) as Schemas["TokenResponse"];
      accessToken = body.access_token;
      return true;
    } catch {
      markNetworkFailure();
      lastRefreshNetworkFailure = true;
      return false;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT";
  body?: unknown;
  query?: Record<string, string | number | boolean | null | undefined>;
  ifMatch?: string | null;
  idempotencyKey?: string;
  /**
   * Compte qui doit émettre la requête (saisie hors ligne rejouée) : si la session ouverte est celle d'un autre
   * compte, rien n'est envoyé et une erreur 401 `SESSION_ACCOUNT_MISMATCH` est levée.
   */
  asUser?: string;
}

export interface ApiResponse<T> {
  data: T;
  etag: string | null;
}

function buildUrl(path: string, query: RequestOptions["query"]): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== null && value !== undefined && value !== "") params.set(key, String(value));
  }
  const qs = params.toString();
  return `${API_PREFIX}${path}${qs ? `?${qs}` : ""}`;
}

export async function request<T>(path: string, options: RequestOptions = {}, retried = false): Promise<ApiResponse<T>> {
  if (options.asUser !== undefined && subjectOf(accessToken) !== options.asUser) throw accountMismatch();
  const sentWith = accessToken;
  const headers: Record<string, string> = { Accept: "application/json" };
  if (sentWith) headers.Authorization = `Bearer ${sentWith}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.ifMatch) headers["If-Match"] = options.ifMatch;
  if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
  let response: Response;
  const startedAt = Date.now();
  try {
    response = await fetch(buildUrl(path, options.query), {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      credentials: "same-origin",
    });
  } catch {
    markNetworkFailure();
    throw new ApiError(0, {
      code: "NETWORK_ERROR",
      message_fr: "Connexion au serveur impossible. Vérifiez le réseau puis réessayez.",
      details: null,
      request_id: null,
    });
  }
  markServerResponse(startedAt);
  if (response.status === 401 && !retried && !path.startsWith("/auth/")) {
    // Le rejeu revérifie `asUser` : une saisie ne repart jamais sous un autre compte.
    if (await renewSameAccount(sentWith)) return request<T>(path, options, true);
  }
  if (!response.ok) throw await parseError(response);
  const data = response.status === 204 ? (undefined as T) : ((await response.json()) as T);
  return { data, etag: response.headers.get("ETag") };
}

/**
 * Échange binaire authentifié (preuves photo) : envoi d'un fichier brut ou lecture d'un contenu protégé.
 * Le jeton reste en mémoire ; aucune URL publique ni signée n'est exposée.
 */
export async function binaryRequest(
  path: string,
  options: { method?: "GET" | "POST"; body?: Blob; contentType?: string; filename?: string } = {},
  retried = false,
): Promise<Response> {
  const sentWith = accessToken;
  const headers: Record<string, string> = {};
  if (sentWith) headers.Authorization = `Bearer ${sentWith}`;
  if (options.contentType) headers["Content-Type"] = options.contentType;
  if (options.filename) headers["X-Filename"] = options.filename;
  let response: Response;
  const startedAt = Date.now();
  try {
    response = await fetch(`${API_PREFIX}${path}`, {
      method: options.method ?? "GET",
      headers,
      body: options.body,
      credentials: "same-origin",
    });
  } catch {
    markNetworkFailure();
    throw new ApiError(0, {
      code: "NETWORK_ERROR",
      message_fr: "Connexion au serveur impossible. Vérifiez le réseau puis réessayez.",
      details: null,
      request_id: null,
    });
  }
  markServerResponse(startedAt);
  if (response.status === 401 && !retried) {
    if (await renewSameAccount(sentWith)) return binaryRequest(path, options, true);
  }
  if (!response.ok) throw await parseError(response);
  return response;
}

export async function get<T>(path: string, query?: RequestOptions["query"]): Promise<T> {
  return (await request<T>(path, { query })).data;
}

// --- Appels typés depuis le schéma OpenAPI (chemins, paramètres, corps, réponses) --------------------
// Un paramètre de requête inconnu (ex. `search` au lieu de `q`) est une erreur de compilation.

type Method = "get" | "post" | "patch" | "put";
export type ApiPath = keyof paths extends infer K ? (K extends `/api/v1${infer R}` ? R : never) : never;
type Operation<P extends ApiPath, M extends Method> = NonNullable<paths[`/api/v1${P}`][M]>;
type MethodsOf<P extends ApiPath> = {
  [M in Method]: paths[`/api/v1${P}`][M] extends undefined ? never : M;
}[Method];
type QueryOf<O> = O extends { parameters: { query?: infer Q } } ? NonNullable<Q> : never;
type PathOf<O> = O extends { parameters: { path: infer T } } ? T : never;
type BodyOf<O> = O extends { requestBody?: { content: { "application/json": infer B } } } ? B : never;
type Success<R> = R extends { 200: { content: { "application/json": infer J } } }
  ? J
  : R extends { 201: { content: { "application/json": infer J } } }
    ? J
    : undefined;
export type ResponseOf<P extends ApiPath, M extends Method> = Operation<P, M> extends { responses: infer R }
  ? Success<R>
  : never;

export interface CallOptions<O> {
  path?: PathOf<O>;
  query?: QueryOf<O>;
  body?: BodyOf<O>;
  ifMatch?: string | null;
  idempotencyKey?: string;
}

/** Appel typé : `call("get", "/vehicles/{vehicle_id}", { path: { vehicle_id } })`. */
export function call<P extends ApiPath, M extends MethodsOf<P>>(
  method: M,
  template: P,
  options: CallOptions<Operation<P, M>> = {},
): Promise<ApiResponse<ResponseOf<P, M>>> {
  const params = (options.path ?? {}) as Record<string, string>;
  const path = template.replace(/\{(\w+)\}/g, (_, name: string) => encodeURIComponent(params[name] ?? ""));
  return request<ResponseOf<P, M>>(path, {
    method: method.toUpperCase() as RequestOptions["method"],
    query: options.query as RequestOptions["query"],
    body: options.body,
    ifMatch: options.ifMatch,
    idempotencyKey: options.idempotencyKey,
  });
}

/** Lecture typée renvoyant directement le corps. */
export async function read<P extends ApiPath>(
  template: P,
  options: CallOptions<Operation<P, "get">> = {},
): Promise<ResponseOf<P, "get">> {
  const response = await call<P, MethodsOf<P>>("get" as MethodsOf<P>, template, options as never);
  return response.data as ResponseOf<P, "get">;
}

/** Une interdiction persistante ne doit pas ouvrir une boucle de reconnexion SSE. */
export class GpsStreamAccessDenied extends Error {
  constructor() {
    super("Accès au flux GPS refusé");
    this.name = "GpsStreamAccessDenied";
  }
}

/**
 * GPS SSE avec Bearer en en-tête : EventSource natif n'accepte pas les en-têtes.
 * Chaque événement snapshot remplace l'état entier afin que reconnexions et
 * changements de périmètre ne conservent aucune position non autorisée.
 */
export async function streamGpsSnapshots<T>(
  siteId: string | null,
  onSnapshot: (positions: T[]) => void,
  signal: AbortSignal,
  retried = false,
): Promise<void> {
  if (!accessToken) {
    if (!await refreshSession()) throw new Error("Session GPS indisponible");
  }
  const params = new URLSearchParams();
  if (siteId) params.set("site_id", siteId);
  const url = `${API_PREFIX}/vehicles/gps/stream${params.size ? "?" + params.toString() : ""}`;
  const sentWith = accessToken;
  const response = await fetch(url, {
    headers: { Authorization: `Bearer ${sentWith}`, Accept: "text/event-stream" },
    credentials: "same-origin",
    cache: "no-store",
    signal,
  });
  if (response.status === 401 && !retried) {
    if (await renewSameAccount(sentWith)) return streamGpsSnapshots(siteId, onSnapshot, signal, true);
  }
  if (response.status === 401 || response.status === 403 || response.status === 404) {
    throw new GpsStreamAccessDenied();
  }
  if (!response.ok || !response.body || !response.headers.get("content-type")?.includes("text/event-stream")) {
    throw new Error("Flux GPS indisponible");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      if (buffer.length > 5_000_000) throw new Error("Trame GPS trop volumineuse");
      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const event = frame.split("\n").find((line) => line.startsWith("event: "))?.slice(7);
        if (event === "session-ended") {
          onSessionLost();
          throw new GpsStreamAccessDenied();
        }
        if (event === "unavailable") throw new Error("Flux GPS temporairement indisponible");
        if (event === "snapshot") {
          const data = frame.split("\n").filter((line) => line.startsWith("data: ")).map((line) => line.slice(6)).join("\n");
          const parsed: unknown = JSON.parse(data);
          if (!Array.isArray(parsed)) throw new Error("Snapshot GPS invalide");
          onSnapshot(parsed as T[]);
        }
        boundary = buffer.indexOf("\n\n");
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
