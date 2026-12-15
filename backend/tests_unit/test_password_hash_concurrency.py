"""Lot 19 (charge HTTP) : nombre borné de calculs argon2id simultanés par processus.

Chaque calcul réserve 64 Mio. Sans borne, 10 connexions simultanées dépassaient la limite mémoire de l'API
(768 Mio, docker-compose.prod.yml) : 8 processus tués par le noyau en 20 s lors de la mesure locale du
15 décembre 2026 (docs/PERFORMANCE_HTTP_LOCAL_2026-12.md).
"""

import threading
import time

import pytest

from app.core import security

LIMIT = 2


class _SlowHasher:
    """Remplace argon2 : mesure le nombre de calculs en cours à un instant donné."""

    def __init__(self) -> None:
        self.running = 0
        self.peak = 0
        self.lock = threading.Lock()

    def _work(self) -> None:
        with self.lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
        time.sleep(0.05)
        with self.lock:
            self.running -= 1

    def hash(self, password: str) -> str:
        self._work()
        return "hash"

    def verify(self, password_hash: str, password: str) -> bool:
        self._work()
        return True


def test_concurrent_password_hashes_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _SlowHasher()
    monkeypatch.setattr(security, "_hasher", fake)
    calls = [lambda: security.verify_password("h", "p"), lambda: security.hash_password("p")] * 6
    threads = [threading.Thread(target=call) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert fake.peak <= LIMIT
    assert fake.peak >= 1


def test_verify_password_still_checks_the_hash() -> None:
    stored = security.hash_password("Mot-de-passe-fictif-2026")
    assert security.verify_password(stored, "Mot-de-passe-fictif-2026")
    assert not security.verify_password(stored, "autre")
    assert not security.verify_password(None, "Mot-de-passe-fictif-2026")
