"""Charge concurrente, connexions, écritures et exports sur une base DEMO (API LOCALE uniquement).

Usage :
    python scripts/perf_load.py --accounts comptes-demo.tsv [--api http://127.0.0.1:8000]
        [--levels 1,5,10,20,40] [--duration 30] [--exports]
        [--mix demo|exploitation] [--login-levels 1,5,10] [--write-levels 1,5,10] [--write-shared 0]
        [--denied-levels 5,20] [--denied-role MECHANIC] [--pg-sample] [--slow-ms 200]

Ouvre une session AUDITOR (lecture seule, portée société) par société DEMO du fichier, puis, pour chaque
niveau de concurrence, fait tourner N utilisateurs simulés pendant `--duration` secondes : chacun enchaîne
sans pause des écrans tirés au hasard dans un mélange réaliste, en alternant les sociétés. Imprime en
Markdown le débit, les temps de réponse et les erreurs par niveau, puis le temps de chaque écran au niveau le
plus élevé. Deux mélanges :
- `demo` (défaut, mesures de novembre) : listes, tableaux de bord, coût complet ; un appel par écran ;
- `exploitation` : parcours principaux d'un exploitant (tableau de bord d'exploitation et ses compteurs,
  tour de contrôle, flotte en direct, missions, carburant, qualité des données) ; un écran peut enchaîner
  plusieurs appels, comme le navigateur, et son temps est la somme de ces appels.
`--exports` mesure ensuite les exports CSV tels que le navigateur les fait (pages de 200 lignes jusqu'à
5 000). `--login-levels` mesure la connexion (`POST /auth/login`, mot de passe argon2id) sous concurrence :
chaque connexion ouvre une session en base, comme dans l'application. `--pg-sample` relève toutes les 100 ms
`pg_stat_activity` avec le rôle applicatif (variables MF_DB_HOST, MF_DB_PORT, MF_DB_NAME, MF_APP_PASSWORD) :
connexions ouvertes, actives, en transaction inactive, attentes de verrou, et requêtes vues en cours depuis
plus de `--slow-ms` (texte paramétré `$1`, jamais de valeur). Sans `--write-levels`, aucune écriture métier
(pas de trajet GPS, qui serait journalisé). `--write-levels` mesure une écriture représentative avec un compte
DISPATCHER : suspension (motif codé) puis reprise de missions ASSIGNED, avec If-Match ; la mission revient à
son état initial, mais événements et audit s'accumulent (base DEMO seulement). `--write-shared K` fait
partager K missions à tous les utilisateurs : un conflit de version est alors attendu, jamais une erreur 5xx.
`--denied-levels` envoie des requêtes refusées (403 audité) sans pause avec un compte `--denied-role`.
Les chiffres dépendent de la machine : les publier avec elle.
"""

import argparse
import json
import os
import random
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from perf_demo import LOCAL
from perf_demo import request as _request

q = urllib.parse.urlencode

Screen = tuple[str, tuple[str, ...], int]


def request(api: str, path: str, token: str | None = None, body: dict | None = None) -> tuple[int, bytes]:
    """Comme perf_demo.request, mais une connexion coupée (processus API tué, délai) compte « 0 »."""
    try:
        return _request(api, path, token, body)
    except OSError:  # URLError, ConnectionResetError, RemoteDisconnected, TimeoutError
        return 0, b""


def _period(days: int) -> dict[str, str]:
    now = datetime.now(UTC).replace(microsecond=0)
    return {"period_start": (now - timedelta(days=days)).isoformat(), "period_end": now.isoformat()}


def _mix(name: str = "demo") -> list[Screen]:
    """(écran, appels, poids) : les listes et tableaux de bord dominent, le coût complet reste occasionnel."""
    if name == "exploitation":
        return _exploitation_mix()
    return [
        ("Parc (liste)", ("/vehicles?" + q({"page_size": 50}),), 4),
        ("Missions (50)", ("/missions?" + q({"page_size": 50}),), 4),
        ("Pesées (50)", ("/weighing-tickets?" + q({"page_size": 50}),), 3),
        ("Indicateurs 7 j", ("/dispatch-indicators?" + q(_period(7)),), 2),
        ("Dernières positions GPS", ("/vehicles/gps/latest",), 4),
        ("Carburant (tableau de bord)", ("/fuel/dashboard",), 2),
        ("HSE (synthèse 90 j)", ("/hse/summary?" + q({"days": 90}),), 1),
        ("Fiabilité atelier", ("/maintenance/reliability",), 1),
        ("Coût complet 30 j", ("/costs/vehicles",), 1),
    ]


def _exploitation_mix() -> list[Screen]:
    """Écrans d'un exploitant, avec les appels que fait l'interface (FleetDashboard, ControlTowerPage…)."""
    now = datetime.now(UTC).replace(microsecond=0)
    month = {"from": (now - timedelta(days=30)).isoformat(), "to": now.isoformat()}
    counters = tuple(
        "/vehicles?" + q({"status": status, "page_size": 1})
        for status in ("AVAILABLE", "IN_MAINTENANCE", "IMMOBILIZED", "OUT_OF_SERVICE")
    )
    modules = (
        "/work-orders?" + q({"page_size": 1, "open_only": "true"}),
        "/fuel/anomaly-cases?" + q({"page_size": 1}),
        "/hse/incidents?" + q({"page_size": 1, "open_only": "true"}),
        "/missions?" + q({"page_size": 1, "open_only": "true"}),
    )
    return [
        (
            "Tableau de bord d'exploitation (10 appels)",
            (*counters, "/vehicles?" + q({"page_size": 5}), "/vehicles/gps/latest", *modules),
            3,
        ),
        ("Tour de contrôle (25 signaux)", ("/control-tower/signals?" + q({"page_size": 25}),), 2),
        ("Flotte en direct (dernières positions GPS)", ("/vehicles/gps/latest",), 4),
        ("Parc (liste, ≤ 200)", ("/vehicles?" + q({"page_size": 200}),), 1),
        ("Missions (50)", ("/missions?" + q({"page_size": 50}),), 3),
        ("Carburant (tableau de bord 30 j)", ("/fuel/dashboard?" + q(month),), 2),
        ("Qualité des données 30 j", ("/data-quality/report?" + q({"period_days": 30}),), 1),
        ("Indicateurs d'exploitation 7 j", ("/dispatch-indicators?" + q(_period(7)),), 1),
    ]


def _auditor_accounts(path: str) -> list[dict[str, str]]:
    accounts = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 5 and parts[1] == "AUDITOR" and parts[2] == "-":
                accounts.append({"workspace_code": parts[0], "email": parts[3], "password": parts[4]})
    if not accounts:
        raise SystemExit("aucun compte AUDITOR dans le fichier")
    return accounts


def sessions(path: str, api: str) -> list[str]:
    tokens = []
    for body in _auditor_accounts(path):
        status, raw = request(api, "/auth/login", body=body)
        if status != 200:
            raise SystemExit(f"connexion refusée pour {body['workspace_code']} ({status})")
        tokens.append(json.loads(raw)["access_token"])
    return tokens


def pct(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(p * (len(ordered) - 1)))]


class PgSampler:
    """Relevé périodique de pg_stat_activity (rôle applicatif : il ne voit que ses propres connexions)."""

    QUERY = """
        select state, wait_event_type, extract(epoch from now() - query_start) * 1000,
               left(regexp_replace(query, '\\s+', ' ', 'g'), 160)
        from pg_stat_activity
        where datname = current_database() and usename = current_user and pid <> pg_backend_pid()
    """

    def __init__(self, slow_ms: float, interval: float = 0.1) -> None:
        self.slow_ms = slow_ms
        self.interval = interval
        self._conn = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.reset()

    def connect(self) -> None:
        import psycopg  # dépendance du backend ; importée seulement avec --pg-sample

        self._conn = psycopg.connect(
            host=os.environ.get("MF_DB_HOST", "localhost"),
            port=os.environ.get("MF_DB_PORT", "5432"),
            dbname=os.environ["MF_DB_NAME"],
            user=os.environ.get("MF_APP_USER", "mf_app"),
            password=os.environ["MF_APP_PASSWORD"],
            autocommit=True,
        )

    def reset(self) -> None:
        self.samples = 0
        self.max_total = 0
        self.max_active = 0
        self.max_idle_in_tx = 0
        self.lock_waits = 0
        self.slow: dict[str, float] = {}

    def observe(self, rows: list[tuple]) -> None:
        """Une ligne = (état, type d'attente, durée en cours en ms, texte paramétré)."""
        self.samples += 1
        self.max_total = max(self.max_total, len(rows))
        self.max_active = max(self.max_active, sum(1 for r in rows if r[0] == "active"))
        self.max_idle_in_tx = max(self.max_idle_in_tx, sum(1 for r in rows if r[0] == "idle in transaction"))
        self.lock_waits += sum(1 for r in rows if r[0] == "active" and r[1] == "Lock")
        for state, _, ms, text in rows:
            if state == "active" and ms is not None and float(ms) >= self.slow_ms:
                self.slow[text] = max(self.slow.get(text, 0.0), float(ms))

    def _loop(self) -> None:
        assert self._conn is not None
        while not self._stop.is_set():
            self.observe(self._conn.execute(self.QUERY).fetchall())
            self._stop.wait(self.interval)

    def start(self) -> None:
        if self._conn is None:
            self.connect()
        self.reset()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> dict:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        return {
            "samples": self.samples,
            "max_total": self.max_total,
            "max_active": self.max_active,
            "max_idle_in_tx": self.max_idle_in_tx,
            "lock_waits": self.lock_waits,
            "slow": dict(self.slow),
        }


def run_level(api: str, tokens: list[str], users: int, duration: float, mix: list[Screen]) -> dict:
    """N utilisateurs sans pause ; un écran = ses appels en séquence ; temps d'écran = somme des appels."""
    labels = [m[0] for m in mix]
    paths = {m[0]: m[1] for m in mix}
    weights = [m[2] for m in mix]
    samples: dict[str, list[float]] = defaultdict(list)
    calls: list[float] = []
    errors: dict[str, int] = defaultdict(int)
    route_errors: dict[str, int] = defaultdict(int)
    lock = threading.Lock()
    stop_at = time.perf_counter() + duration

    def user(index: int) -> None:
        rnd = random.Random(index)  # noqa: S311 — tirage d'écrans, pas de sécurité
        token = tokens[index % len(tokens)]
        while time.perf_counter() < stop_at:
            label = rnd.choices(labels, weights)[0]
            screen = 0.0
            for path in paths[label]:
                start = time.perf_counter()
                status, _ = request(api, path, token)
                elapsed = (time.perf_counter() - start) * 1000
                screen += elapsed
                with lock:
                    calls.append(elapsed)
                    if status != 200:
                        errors[str(status)] += 1
                        route_errors[f"{path.split('?')[0]} {status}"] += 1
            with lock:
                samples[label].append(screen)

    began = time.perf_counter()
    with ThreadPoolExecutor(max_workers=users) as pool:
        list(pool.map(user, range(users)))
    wall = time.perf_counter() - began
    every = [v for values in samples.values() for v in values]
    return {
        "users": users,
        "wall": wall,
        "all": every,
        "calls": calls,
        "by_route": samples,
        "errors": dict(errors),
        "route_errors": dict(route_errors),
    }


def run_logins(api: str, accounts: list[dict[str, str]], users: int, duration: float) -> dict:
    """Connexions successives sans pause : chaque utilisateur simulé se reconnecte dès la réponse reçue."""
    values: list[float] = []
    errors: dict[str, int] = defaultdict(int)
    lock = threading.Lock()
    stop_at = time.perf_counter() + duration

    def user(index: int) -> None:
        body = accounts[index % len(accounts)]
        while time.perf_counter() < stop_at:
            start = time.perf_counter()
            status, _ = request(api, "/auth/login", body=body)
            elapsed = (time.perf_counter() - start) * 1000
            with lock:
                values.append(elapsed)
                if status != 200:
                    errors[str(status)] += 1

    began = time.perf_counter()
    with ThreadPoolExecutor(max_workers=users) as pool:
        list(pool.map(user, range(users)))
    return {"users": users, "wall": time.perf_counter() - began, "all": values, "errors": dict(errors)}


def _accounts(path: str, role: str) -> list[dict[str, str]]:
    """Comptes d'un rôle, quelle que soit leur portée (société « - » ou site)."""
    found = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 5 and parts[1] == role:
                found.append({"workspace_code": parts[0], "email": parts[3], "password": parts[4]})
    if not found:
        raise SystemExit(f"aucun compte {role} dans le fichier")
    return found


def send_event(api: str, token: str, mission_id: str, version: str, body: dict) -> tuple[int, str, str]:
    """POST d'un événement de mission avec If-Match ; renvoie (statut, nouvel ETag, code d'erreur stable)."""
    url = f"{api}/api/v1/missions/{mission_id}/events"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")  # noqa: S310
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("If-Match", version)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 — API locale vérifiée
            resp.read()
            return resp.status, resp.headers.get("ETag", ""), ""
    except urllib.error.HTTPError as exc:
        try:
            code = str(json.loads(exc.read() or b"{}").get("code", ""))
        except ValueError:
            code = ""
        return exc.code, "", code


def writable_missions(api: str, tokens: list[str], needed: int) -> list[tuple[str, str, str]]:
    """Missions suspendables (ASSIGNED, puis en cours) de chaque DISPATCHER : (jeton, identifiant, ETag).

    La reprise d'une mission en cours repasse le contrôle d'éligibilité (affectation, documents), comme en
    exploitation : un refus métier (409) reste possible et compté à part.
    """
    found: list[tuple[str, str, str]] = []
    for status in ("ASSIGNED", "EN_ROUTE_EMPTY", "LOADING", "EN_ROUTE_LOADED", "UNLOADING"):
        for token in tokens:
            got, raw = request(api, "/missions?" + q({"status": status, "page_size": 200}), token)
            if got != 200:
                raise SystemExit(f"liste des missions : statut {got}")
            found += [(token, m["mission_id"], f'"{m["row_version"]}"') for m in json.loads(raw)["items"]]
    return found[:needed]


def run_writes(api: str, missions: list[tuple[str, str, str]], users: int, duration: float) -> dict:
    """Écriture représentative : suspension (motif codé) puis reprise d'une mission ASSIGNED, sans pause.

    Chaque utilisateur simulé travaille sur sa propre mission (`len(missions) == users`) ou, si la liste est
    plus courte, partage une mission avec d'autres : un conflit de version (409/412) est alors attendu, jamais
    une erreur 5xx. La mission revient à son état initial à chaque cycle ; événements et audit s'accumulent.
    """
    values: list[float] = []
    errors: dict[str, int] = defaultdict(int)
    lock = threading.Lock()
    versions = {mission_id: version for _, mission_id, version in missions}
    stop_at = time.perf_counter() + duration

    def user(index: int) -> None:
        token, mission_id, _ = missions[index % len(missions)]
        events = (
            {"event_type": "SUSPENDED", "reason_code": "PLAN_CHANGED"},
            {"event_type": "RESUMED"},
        )
        step = 0
        while time.perf_counter() < stop_at:
            with lock:
                version = versions[mission_id]
            start = time.perf_counter()
            status, new_etag, code = send_event(api, token, mission_id, version, events[step % 2])
            elapsed = (time.perf_counter() - start) * 1000
            with lock:
                values.append(elapsed)
                if status == 200:
                    versions[mission_id] = new_etag
                else:
                    errors[f"{status} {code}".strip()] += 1
            if status == 200:
                step += 1
            else:
                # Conflit ou état déjà changé par un autre : relire la mission avant de réessayer.
                got, raw = request(api, f"/missions/{mission_id}", token)
                if got == 200:
                    body = json.loads(raw)
                    with lock:
                        versions[mission_id] = f'"{body["row_version"]}"'
                    step = 1 if body["status"] == "SUSPENDED" else 0
        if step % 2 == 1:  # remise en état hors mesure : la mission ne reste pas suspendue
            with lock:
                version = versions[mission_id]
            send_event(api, token, mission_id, version, events[1])

    began = time.perf_counter()
    with ThreadPoolExecutor(max_workers=users) as pool:
        list(pool.map(user, range(users)))
    return {"users": users, "wall": time.perf_counter() - began, "all": values, "errors": dict(errors)}


def run_denied(api: str, token: str, users: int, duration: float) -> dict:
    """Refus d'autorisation en rafale : un compte sans `audit.event.read` relit le journal d'audit sans pause.

    Le 403 attendu est audité dans sa propre transaction ; toute autre réponse est comptée comme erreur.
    """
    values: list[float] = []
    errors: dict[str, int] = defaultdict(int)
    lock = threading.Lock()
    stop_at = time.perf_counter() + duration

    def user(_: int) -> None:
        while time.perf_counter() < stop_at:
            start = time.perf_counter()
            status, _body = request(api, "/audit-events?" + q({"page_size": 1}), token)
            elapsed = (time.perf_counter() - start) * 1000
            with lock:
                values.append(elapsed)
                if status != 403:
                    errors[str(status)] += 1

    began = time.perf_counter()
    with ThreadPoolExecutor(max_workers=users) as pool:
        list(pool.map(user, range(users)))
    return {"users": users, "wall": time.perf_counter() - began, "all": values, "errors": dict(errors)}


def summary_row(label: object, values: list[float], wall: float, errors: dict[str, int]) -> str:
    text = ", ".join(f"{k} × {v}" for k, v in sorted(errors.items())) or "aucune"
    return (
        f"| {label} | {len(values)} | {len(values) / wall:.1f} | {statistics.median(values):.0f} "
        f"| {pct(values, 0.95):.0f} | {pct(values, 0.99):.0f} | {max(values):.0f} | {text} |"
    )


def pg_cells(pg: dict | None) -> str:
    if pg is None:
        return ""
    return f" {pg['max_total']} | {pg['max_active']} | {pg['max_idle_in_tx']} | {pg['lock_waits']} |"


def export_pages(api: str, token: str, path: str) -> tuple[int, int, float, float]:
    """Comme fetchAllPages : pages de 200, arrêt à 5 000 lignes ou à la dernière page."""
    rows, pages, slowest = 0, 0, 0.0
    started = time.perf_counter()
    total = None
    while rows < min(total if total is not None else 10**9, 5000):
        pages += 1
        sep = "&" if "?" in path else "?"
        t0 = time.perf_counter()
        status, raw = request(api, f"{path}{sep}" + q({"page": pages, "page_size": 200}), token)
        slowest = max(slowest, (time.perf_counter() - t0) * 1000)
        if status != 200:
            raise SystemExit(f"export {path} : statut {status}")
        body = json.loads(raw)
        total = body["total"]
        rows += len(body["items"])
        if len(body["items"]) < 200:
            break
    return rows, pages, (time.perf_counter() - started) * 1000, slowest


def parse_levels(raw: str, parser: argparse.ArgumentParser, option: str) -> list[int]:
    levels = [int(x) for x in raw.split(",") if x.strip()]
    if not levels or any(not 1 <= level <= 100 for level in levels):
        parser.error(f"{option} must be between 1 and 100")
    return levels


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--accounts", required=True)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--levels", default="1,5,10,20,40", help="lecture (vide : aucune)")
    parser.add_argument("--duration", type=float, default=30)
    parser.add_argument("--exports", action="store_true")
    parser.add_argument("--mix", choices=("demo", "exploitation"), default="demo")
    parser.add_argument("--login-levels", default="", help="connexions simultanées (vide : aucune mesure)")
    parser.add_argument("--pg-sample", action="store_true", help="relevé pg_stat_activity (rôle applicatif)")
    parser.add_argument("--slow-ms", type=float, default=200, help="seuil des requêtes SQL relevées")
    parser.add_argument("--write-levels", default="", help="écritures simultanées (vide : aucune écriture)")
    parser.add_argument("--denied-levels", default="", help="refus 403 simultanés (vide : aucun)")
    parser.add_argument(
        "--denied-role", default="MECHANIC", help="rôle sans audit.event.read ni second facteur"
    )
    parser.add_argument(
        "--write-shared", type=int, default=0, help="nombre de missions partagées (0 : une par utilisateur)"
    )
    args = parser.parse_args()
    if not LOCAL.match(args.api):
        raise SystemExit("API locale uniquement")
    levels = parse_levels(args.levels, parser, "levels") if args.levels else []
    login_levels = parse_levels(args.login_levels, parser, "login-levels") if args.login_levels else []
    write_levels = parse_levels(args.write_levels, parser, "write-levels") if args.write_levels else []
    denied_levels = parse_levels(args.denied_levels, parser, "denied-levels") if args.denied_levels else []
    if not 1 <= args.duration <= 600:
        parser.error("duration must be between 1 and 600 seconds")
    sampler = PgSampler(args.slow_ms) if args.pg_sample else None
    accounts = _auditor_accounts(args.accounts)
    tokens = sessions(args.accounts, args.api)
    mix = _mix(args.mix)
    pg_head = " Connexions PG max | actives max | en transaction inactive max | attentes de verrou |"
    pg_sep = "---:|---:|---:|---:|" if sampler else ""
    pg_head = pg_head if sampler else ""
    head = "| Utilisateurs simultanés | {u} | {u}/s | p50 (ms) | p95 (ms) | p99 (ms) | max (ms) | Erreurs |"
    sep = "|---:|---:|---:|---:|---:|---:|---:|---|"
    slow: dict[str, float] = {}

    def measured(pg: dict | None) -> None:
        if pg:
            for text, ms in pg["slow"].items():
                slow[text] = max(slow.get(text, 0.0), ms)

    if levels:
        print(f"### Lecture ({args.mix}) — {len(tokens)} sociétés, {args.duration:.0f} s par niveau\n")
        print(head.format(u="Écrans") + pg_head)
        print(sep + pg_sep)
    last = None
    failed = False
    for users in levels:
        if sampler:
            sampler.start()
        r = run_level(args.api, tokens, users, args.duration, mix)
        pg = sampler.stop() if sampler else None
        measured(pg)
        failed = failed or bool(r["errors"])
        if not r["all"]:
            raise SystemExit("no latency samples collected")
        print(summary_row(users, r["all"], r["wall"], r["errors"]) + pg_cells(pg), flush=True)
        if len(r["calls"]) != len(r["all"]):
            row = summary_row("↳ appels HTTP", r["calls"], r["wall"], r["route_errors"])
            print(row + (" | | | |" if sampler else ""), flush=True)
        last = r
    if last is not None:
        print(f"\n#### Par écran à {last['users']} utilisateurs simultanés\n")
        print("| Écran | Affichages | p50 (ms) | p95 (ms) | p99 (ms) |")
        print("|---|---:|---:|---:|---:|")
        for label, _, _ in mix:
            values = last["by_route"].get(label, [])
            if values:
                p50, p95, p99 = statistics.median(values), pct(values, 0.95), pct(values, 0.99)
                print(f"| {label} | {len(values)} | {p50:.0f} | {p95:.0f} | {p99:.0f} |")
    if login_levels:
        print("\n### Connexion (`POST /auth/login`, comptes AUDITOR), sans pause\n")
        print(head.format(u="Connexions") + pg_head)
        print(sep + pg_sep)
        for users in login_levels:
            if sampler:
                sampler.start()
            r = run_logins(args.api, accounts, users, args.duration)
            pg = sampler.stop() if sampler else None
            measured(pg)
            failed = failed or bool(r["errors"])
            if r["all"]:
                print(summary_row(users, r["all"], r["wall"], r["errors"]) + pg_cells(pg), flush=True)
    if write_levels:
        # DISPATCHER (portée site) : rôle qui saisit l'avancement des missions, hors rôles à second facteur.
        writers = []
        for account in _accounts(args.accounts, "DISPATCHER"):
            status, raw = request(args.api, "/auth/login", body=account)
            if status != 200:
                raise SystemExit(f"connexion DISPATCHER refusée ({status})")
            writers.append(json.loads(raw)["access_token"])
        shared = (
            f"{args.write_shared} missions partagées" if args.write_shared else "une mission par utilisateur"
        )
        print(f"\n### Écriture : suspension puis reprise ({len(writers)} comptes DISPATCHER, {shared})\n")
        print(head.format(u="Écritures") + pg_head)
        print(sep + pg_sep)
        for users in write_levels:
            missions = writable_missions(args.api, writers, args.write_shared or users)
            if len(missions) < (args.write_shared or users):
                raise SystemExit(f"{len(missions)} missions suspendables seulement")
            if sampler:
                sampler.start()
            r = run_writes(args.api, missions, users, args.duration)
            pg = sampler.stop() if sampler else None
            measured(pg)
            failed = failed or any(not k.startswith(("409", "412")) for k in r["errors"])
            if r["all"]:
                print(summary_row(users, r["all"], r["wall"], r["errors"]) + pg_cells(pg), flush=True)
    if denied_levels:
        account = _accounts(args.accounts, args.denied_role)[0]
        status, raw = request(args.api, "/auth/login", body=account)
        if status != 200:
            raise SystemExit(f"connexion {args.denied_role} refusée ({status})")
        denied_token = json.loads(raw)["access_token"]
        print(f"\n### Refus 403 audités en rafale ({args.denied_role} → journal d'audit)\n")
        print(head.format(u="Refus") + pg_head)
        print(sep + pg_sep)
        for users in denied_levels:
            if sampler:
                sampler.start()
            r = run_denied(args.api, denied_token, users, args.duration)
            pg = sampler.stop() if sampler else None
            measured(pg)
            failed = failed or bool(r["errors"])
            if r["all"]:
                print(summary_row(users, r["all"], r["wall"], r["errors"]) + pg_cells(pg), flush=True)
    if sampler:
        print(f"\n### Requêtes SQL en cours depuis plus de {args.slow_ms:.0f} ms (relevé 100 ms)\n")
        if not slow:
            print("Aucune.")
        else:
            print("| Durée max observée (ms) | Requête (160 premiers caractères, paramètres `$n`) |")
            print("|---:|---|")
            for text, ms in sorted(slow.items(), key=lambda kv: -kv[1])[:15]:
                print(f"| {ms:.0f} | `{text.replace('|', '¦')}` |")
    if args.exports:
        print("\n### Exports CSV (pages de 200 lignes, plafond 5 000), première société\n")
        print("| Export | Lignes | Pages | Durée totale (ms) | Page la plus lente (ms) |")
        print("|---|---:|---:|---:|---:|")
        for label, path in (
            ("Pneus", "/tyres"),
            ("Inspections HSE", "/hse/inspections"),
            ("Incidents HSE", "/hse/incidents"),
            ("Missions (référence, sans export UI)", "/missions"),
        ):
            rows, pages, total_ms, slowest = export_pages(args.api, tokens[0], path)
            print(f"| {label} | {rows} | {pages} | {total_ms:.0f} | {slowest:.0f} |", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
