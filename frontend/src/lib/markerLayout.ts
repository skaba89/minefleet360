/**
 * Disposition à l'écran des marqueurs d'engins proches (WCAG 2.5.8, cible d'au moins 24 px non recouverte).
 *
 * La position géographique d'un engin n'est JAMAIS modifiée : seul un décalage en pixels est calculé pour
 * l'affichage. Deux issues, toujours signalées à l'écran :
 * - écartement : les marqueurs qui se recouvrent sont disposés en cercle autour de leur centre ; chacun garde un
 *   trait vers sa position mesurée et son libellé accessible indique qu'il est affiché à l'écart ;
 * - regroupement : au-delà de `maxSpread` engins (et tant que la carte peut encore zoomer), un seul bouton
 *   indique le nombre d'engins et zoome sur eux.
 */

/** Marqueur à placer : (x, y) = point d'ancrage en pixels (bas-centre du marqueur, position mesurée projetée). */
export interface MarkerBox {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface MarkerCluster {
  ids: string[];
  /** Point d'ancrage du bouton de regroupement (bas-centre), moyenne des points d'ancrage des engins. */
  x: number;
  y: number;
}

export interface MarkerLayout {
  /** Décalage d'affichage (pixels) des seuls marqueurs écartés de leur position mesurée. */
  offsets: Map<string, [number, number]>;
  clusters: MarkerCluster[];
}

/** Bouton de regroupement : cercle de 44 px (zone tactile du garde-fou responsive). */
export const CLUSTER_SIZE = 44;

interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

interface Placed {
  rects: Rect[];
  offsets: [string, [number, number]][];
  cluster: MarkerCluster | null;
}

function rectOf(box: MarkerBox, dx = 0, dy = 0): Rect {
  const x = box.x + dx;
  const y = box.y + dy;
  return { left: x - box.width / 2, right: x + box.width / 2, top: y - box.height, bottom: y };
}

function overlap(a: Rect, b: Rect, gap: number): boolean {
  return a.left < b.right + gap && b.left < a.right + gap && a.top < b.bottom + gap && b.top < a.bottom + gap;
}

function place(members: MarkerBox[], gap: number, maxSpread: number, allowClusters: boolean): Placed {
  if (members.length === 1) return { rects: [rectOf(members[0]!)], offsets: [], cluster: null };
  const cx = members.reduce((sum, m) => sum + m.x, 0) / members.length;
  const cy = members.reduce((sum, m) => sum + m.y, 0) / members.length;
  if (allowClusters && members.length > maxSpread) {
    const half = CLUSTER_SIZE / 2;
    return {
      rects: [{ left: cx - half, right: cx + half, top: cy - CLUSTER_SIZE, bottom: cy }],
      offsets: [],
      cluster: { ids: members.map((m) => m.id).sort(), x: cx, y: cy },
    };
  }
  // Cercle autour du centre des marqueurs : deux voisins sont séparés d'au moins la diagonale du plus grand,
  // donc leurs rectangles ne se recouvrent pas, quel que soit l'angle.
  const stride = Math.max(...members.map((m) => Math.hypot(m.width, m.height))) + gap;
  const k = members.length;
  const radius = k === 2 ? stride / 2 : stride / (2 * Math.sin(Math.PI / k));
  // Ordre et orientation tirés des positions réelles : chaque engin reste du côté où il se trouve.
  const angleOf = (m: MarkerBox) => (Math.hypot(m.x - cx, m.y - cy) < 0.5 ? Number.POSITIVE_INFINITY : Math.atan2(m.y - cy, m.x - cx));
  const ordered = [...members].sort((a, b) => angleOf(a) - angleOf(b) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const first = angleOf(ordered[0]!);
  const start = Number.isFinite(first) ? first : -Math.PI / 2;
  const rects: Rect[] = [];
  const offsets: [string, [number, number]][] = [];
  ordered.forEach((m, i) => {
    const angle = start + (2 * Math.PI * i) / k;
    const dx = cx + radius * Math.cos(angle) - m.x;
    const dy = cy + radius * Math.sin(angle) - m.y;
    rects.push(rectOf(m, dx, dy));
    offsets.push([m.id, [dx, dy]]);
  });
  return { rects, offsets, cluster: null };
}

export function layoutMarkers(
  boxes: MarkerBox[],
  { gap = 4, maxSpread = 8, allowClusters }: { gap?: number; maxSpread?: number; allowClusters: boolean },
): MarkerLayout {
  let groups: MarkerBox[][] = boxes.map((box) => [box]);
  let placed = groups.map((g) => place(g, gap, maxSpread, allowClusters));
  // Fusion répétée : un cercle ou un regroupement peut à son tour recouvrir un voisin.
  for (let pass = 0; pass < boxes.length; pass++) {
    const parent = groups.map((_, i) => i);
    const root = (i: number): number => (parent[i] === i ? i : (parent[i] = root(parent[i]!)));
    let merged = false;
    for (let a = 0; a < groups.length; a++) {
      for (let b = a + 1; b < groups.length; b++) {
        if (root(a) === root(b)) continue;
        if (placed[a]!.rects.some((ra) => placed[b]!.rects.some((rb) => overlap(ra, rb, gap)))) {
          parent[root(b)] = root(a);
          merged = true;
        }
      }
    }
    if (!merged) break;
    const next = new Map<number, MarkerBox[]>();
    groups.forEach((g, i) => next.set(root(i), [...(next.get(root(i)) ?? []), ...g]));
    groups = [...next.values()];
    placed = groups.map((g) => place(g, gap, maxSpread, allowClusters));
  }
  const offsets = new Map<string, [number, number]>();
  const clusters: MarkerCluster[] = [];
  for (const p of placed) {
    for (const [id, offset] of p.offsets) offsets.set(id, offset);
    if (p.cluster) clusters.push(p.cluster);
  }
  return { offsets, clusters };
}
