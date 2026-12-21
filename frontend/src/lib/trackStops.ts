/**
 * Bords d'un arrêt de trajet (P12-14) : déduits des seules positions retenues par le serveur et des trous de
 * réception renvoyés, sans aucune estimation. Un arrêt qui touche la première ou la dernière position retenue,
 * ou qui commence juste après / s'achève juste avant une interruption de réception, a une durée **minorée** :
 * son début ou sa fin n'est pas mesuré.
 */
import { replayable, type ReplayGap, type ReplayPoint } from "./replay";

export type StopEdge = "STARTS_AT_FIRST_POSITION" | "STARTS_AFTER_GAP" | "ENDS_AT_LAST_POSITION" | "ENDS_BEFORE_GAP";

export const STOP_EDGE_TEXT: Record<StopEdge, string> = {
  STARTS_AT_FIRST_POSITION: "déjà immobile à la première position retenue : début non mesuré",
  STARTS_AFTER_GAP: "après une interruption de réception : début non mesuré",
  ENDS_AT_LAST_POSITION: "encore immobile à la dernière position retenue : fin non mesurée",
  ENDS_BEFORE_GAP: "suivi d'une interruption de réception : fin non mesurée",
};

const instant = (value: string) => Date.parse(value);

/** Bords non mesurés de chaque arrêt (même ordre que `stops`) ; liste vide = début et fin mesurés. */
export function stopEdges(
  points: ReplayPoint[],
  gaps: ReplayGap[],
  stops: { start: string; end: string }[],
): StopEdge[][] {
  const kept = replayable(points).points;
  const first = kept.length > 0 ? instant(kept[0]!.recorded_at) : Number.NaN;
  const last = kept.length > 0 ? instant(kept[kept.length - 1]!.recorded_at) : Number.NaN;
  const gapStarts = new Set(gaps.map((g) => instant(g.start)));
  const gapEnds = new Set(gaps.map((g) => instant(g.end)));
  return stops.map((s) => {
    const start = instant(s.start);
    const end = instant(s.end);
    const edges: StopEdge[] = [];
    if (start === first) edges.push("STARTS_AT_FIRST_POSITION");
    else if (gapEnds.has(start)) edges.push("STARTS_AFTER_GAP");
    if (end === last) edges.push("ENDS_AT_LAST_POSITION");
    else if (gapStarts.has(end)) edges.push("ENDS_BEFORE_GAP");
    return edges;
  });
}
