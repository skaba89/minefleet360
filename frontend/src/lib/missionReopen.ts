/** D4-B (décision F3 du 31-12-2026) : réouverture proposée jusqu'à 72 h après la DERNIÈRE fin ; le serveur reste juge. */
export const REOPEN_WINDOW_MS = 72 * 3600 * 1000;

type Event = { event_type: string; occurred_at: string };

export function canStillReopen(m: { status: string; events?: Event[] | null }, now: number): boolean {
  if (m.status !== "COMPLETED") return false;
  const ends = (m.events ?? []).filter((e) => e.event_type === "COMPLETED").map((e) => Date.parse(e.occurred_at));
  return ends.length > 0 && now - Math.max(...ends) <= REOPEN_WINDOW_MS;
}
