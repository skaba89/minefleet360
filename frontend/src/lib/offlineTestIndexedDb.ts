/**
 * IndexedDB minimale en mémoire, pour les tests Vitest seulement (jsdom n'en fournit pas). Jamais importée par
 * l'application. Elle couvre ce qu'utilisent les files hors ligne : ouverture versionnée avec montée de version,
 * magasins à clé, index simples, add/put/get/getAll/delete/clear/count, curseurs, transactions qui se valident quand
 * plus aucune requête n'est en vol et s'annulent (avec retour arrière) sur une requête en erreur.
 */
type Value = Record<string, unknown>;
type Key = string;

interface StoreData {
  keyPath: string;
  indexes: Map<string, string>;
  rows: Map<Key, Value>;
}

interface DbData {
  version: number;
  stores: Map<string, StoreData>;
}

const clone = <T,>(value: T): T => (value === undefined ? value : (JSON.parse(JSON.stringify(value)) as T));

let commitFailure: Error | null = null;

/** Stockage plein constaté à la validation : toute transaction d'écriture est annulée jusqu'à l'appel de la fonction rendue. */
export function failWritesAtCommit(error: Error = new DOMException("Quota exceeded", "QuotaExceededError")): () => void {
  commitFailure = error;
  return () => {
    commitFailure = null;
  };
}

class FakeRequest<T = unknown> {
  result!: T;
  error: Error | null = null;
  onsuccess: ((event: unknown) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;
  onupgradeneeded: ((event: unknown) => void) | null = null;
  onblocked: ((event: unknown) => void) | null = null;
  transaction: FakeTransaction | null = null;
}

class FakeTransaction {
  oncomplete: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  error: Error | null = null;
  private pending = 0;
  private finished = false;
  private readonly snapshot: Map<string, Map<Key, Value>>;

  constructor(
    private readonly db: FakeDatabase,
    private readonly names: string[],
    readonly mode: string,
  ) {
    this.snapshot = new Map(names.map((n) => [n, new Map([...db.data.stores.get(n)!.rows].map(([k, v]) => [k, clone(v)]))]));
    // Une transaction sans requête se valide aussi.
    setTimeout(() => this.maybeCommit(), 0);
  }

  objectStore(name: string): FakeObjectStore {
    if (!this.names.includes(name)) throw new Error(`NotFoundError: ${name}`);
    return new FakeObjectStore(this, this.db.data.stores.get(name)!);
  }

  get done(): boolean {
    return this.finished;
  }

  /** Exécute une requête plus tard ; une exception passe la requête en erreur et annule la transaction. */
  schedule<T>(request: FakeRequest<T>, compute: () => T): FakeRequest<T> {
    if (this.finished) throw new Error("TransactionInactiveError");
    this.pending += 1;
    request.transaction = this;
    setTimeout(() => {
      if (this.finished) return;
      try {
        request.result = compute();
        request.onsuccess?.({ target: request });
      } catch (error) {
        request.error = error instanceof Error ? error : new Error(String(error));
        request.onerror?.({ target: request });
        this.abort(request.error);
        return;
      } finally {
        this.pending -= 1;
      }
      setTimeout(() => this.maybeCommit(), 0);
    }, 0);
    return request;
  }

  assertWritable(): void {
    if (this.mode === "readonly") throw new Error("ReadOnlyError");
  }

  abort(error: Error | null = null): void {
    if (this.finished) return;
    this.finished = true;
    this.error = error;
    for (const [name, rows] of this.snapshot) this.db.data.stores.get(name)!.rows = rows;
    if (error) this.onerror?.();
    this.onabort?.();
  }

  private maybeCommit(): void {
    if (this.finished || this.pending > 0) return;
    this.finished = true;
    if (commitFailure && this.mode === "readwrite") {
      // Quota dépassé à la validation : les requêtes ont réussi, puis la transaction est annulée (événement « abort » seul).
      this.error = commitFailure;
      for (const [name, rows] of this.snapshot) this.db.data.stores.get(name)!.rows = rows;
      this.onabort?.();
      return;
    }
    this.oncomplete?.();
  }
}

function matches(range: unknown, value: unknown): boolean {
  if (range === undefined || range === null) return true;
  if (typeof range === "object" && "only" in (range as object)) return (range as { only: unknown }).only === value;
  return range === value;
}

class FakeCursor {
  constructor(
    private readonly tx: FakeTransaction,
    private readonly store: StoreData,
    private readonly keys: Key[],
    private index: number,
    private readonly request: FakeRequest<FakeCursor | null>,
    private readonly withValue: boolean,
  ) {}

  get primaryKey(): Key {
    return this.keys[this.index]!;
  }

  get key(): Key {
    return this.keys[this.index]!;
  }

  get value(): Value | undefined {
    return this.withValue ? clone(this.store.rows.get(this.primaryKey)) : undefined;
  }

  delete(): FakeRequest<undefined> {
    this.tx.assertWritable();
    const key = this.primaryKey;
    return this.tx.schedule(new FakeRequest<undefined>(), () => {
      this.store.rows.delete(key);
      return undefined;
    });
  }

  continue(): void {
    this.tx.schedule(this.request, () => {
      this.index += 1;
      return this.index < this.keys.length ? this : null;
    });
  }
}

class FakeIndex {
  constructor(
    private readonly tx: FakeTransaction,
    private readonly store: StoreData,
    private readonly keyPath: string,
  ) {}

  private keys(range: unknown): Key[] {
    return [...this.store.rows].filter(([, v]) => matches(range, v[this.keyPath])).map(([k]) => k).sort();
  }

  getAll(range?: unknown): FakeRequest<Value[]> {
    return this.tx.schedule(new FakeRequest<Value[]>(), () => this.keys(range).map((k) => clone(this.store.rows.get(k)!)));
  }

  count(range?: unknown): FakeRequest<number> {
    return this.tx.schedule(new FakeRequest<number>(), () => this.keys(range).length);
  }

  openKeyCursor(range?: unknown): FakeRequest<FakeCursor | null> {
    const request = new FakeRequest<FakeCursor | null>();
    const keys = this.keys(range);
    return this.tx.schedule(request, () => (keys.length ? new FakeCursor(this.tx, this.store, keys, 0, request, false) : null));
  }
}

class FakeObjectStore {
  constructor(
    private readonly tx: FakeTransaction,
    private readonly store: StoreData,
  ) {}

  createIndex(name: string, keyPath: string): void {
    this.store.indexes.set(name, keyPath);
  }

  index(name: string): FakeIndex {
    const keyPath = this.store.indexes.get(name);
    if (!keyPath) throw new Error(`NotFoundError: index ${name}`);
    return new FakeIndex(this.tx, this.store, keyPath);
  }

  private keyOf(value: Value): Key {
    const key = value[this.store.keyPath];
    if (typeof key !== "string" || !key) throw new Error("DataError: clé absente");
    return key;
  }

  add(value: Value): FakeRequest<Key> {
    this.tx.assertWritable();
    const copy = clone(value);
    return this.tx.schedule(new FakeRequest<Key>(), () => {
      const key = this.keyOf(copy);
      if (this.store.rows.has(key)) throw new Error("ConstraintError: clé déjà présente");
      this.store.rows.set(key, copy);
      return key;
    });
  }

  put(value: Value): FakeRequest<Key> {
    this.tx.assertWritable();
    const copy = clone(value);
    return this.tx.schedule(new FakeRequest<Key>(), () => {
      const key = this.keyOf(copy);
      this.store.rows.set(key, copy);
      return key;
    });
  }

  get(key: Key): FakeRequest<Value | undefined> {
    return this.tx.schedule(new FakeRequest<Value | undefined>(), () => clone(this.store.rows.get(key)));
  }

  getAll(): FakeRequest<Value[]> {
    return this.tx.schedule(new FakeRequest<Value[]>(), () => [...this.store.rows.keys()].sort().map((k) => clone(this.store.rows.get(k)!)));
  }

  count(): FakeRequest<number> {
    return this.tx.schedule(new FakeRequest<number>(), () => this.store.rows.size);
  }

  delete(key: Key): FakeRequest<undefined> {
    this.tx.assertWritable();
    return this.tx.schedule(new FakeRequest<undefined>(), () => {
      this.store.rows.delete(key);
      return undefined;
    });
  }

  clear(): FakeRequest<undefined> {
    this.tx.assertWritable();
    return this.tx.schedule(new FakeRequest<undefined>(), () => {
      this.store.rows.clear();
      return undefined;
    });
  }

  openCursor(): FakeRequest<FakeCursor | null> {
    const request = new FakeRequest<FakeCursor | null>();
    const keys = [...this.store.rows.keys()].sort();
    return this.tx.schedule(request, () => (keys.length ? new FakeCursor(this.tx, this.store, keys, 0, request, true) : null));
  }
}

class FakeDatabase {
  upgrading: FakeTransaction | null = null;

  constructor(readonly data: DbData) {}

  get objectStoreNames(): { contains: (name: string) => boolean } {
    return { contains: (name) => this.data.stores.has(name) };
  }

  get version(): number {
    return this.data.version;
  }

  createObjectStore(name: string, options: { keyPath: string }): FakeObjectStore {
    if (!this.upgrading) throw new Error("InvalidStateError: hors montée de version");
    this.data.stores.set(name, { keyPath: options.keyPath, indexes: new Map(), rows: new Map() });
    return new FakeObjectStore(this.upgrading, this.data.stores.get(name)!);
  }

  transaction(names: string | string[], mode: string = "readonly"): FakeTransaction {
    const list = Array.isArray(names) ? names : [names];
    for (const name of list) if (!this.data.stores.has(name)) throw new Error(`NotFoundError: ${name}`);
    return new FakeTransaction(this, list, mode);
  }

  close(): void {}
}

const databases = new Map<string, DbData>();

/** Accès direct au contenu d'une base, pour préparer ou vérifier un test (données « anciennes » comprises). */
export function fakeRows(dbName: string, store: string): Value[] {
  return [...(databases.get(dbName)?.stores.get(store)?.rows.values() ?? [])].map(clone);
}

/** Crée une base dans un état donné (par exemple la version 1 d'une file hors ligne). */
export function seedFakeDatabase(dbName: string, version: number, stores: Record<string, { keyPath: string; rows: Value[] }>): void {
  databases.set(dbName, {
    version,
    stores: new Map(
      Object.entries(stores).map(([name, s]) => [
        name,
        { keyPath: s.keyPath, indexes: new Map(), rows: new Map(s.rows.map((r) => [String(r[s.keyPath]), clone(r)])) },
      ]),
    ),
  });
}

export const fakeIndexedDb = {
  open(name: string, version?: number): FakeRequest<FakeDatabase> {
    const request = new FakeRequest<FakeDatabase>();
    setTimeout(() => {
      let data = databases.get(name);
      const oldVersion = data?.version ?? 0;
      const target = version ?? (oldVersion || 1);
      if (target < oldVersion) {
        request.error = new Error("VersionError");
        request.onerror?.({ target: request });
        return;
      }
      if (!data) {
        data = { version: 0, stores: new Map() };
        databases.set(name, data);
      }
      const db = new FakeDatabase(data);
      request.result = db;
      if (target === oldVersion) {
        request.onsuccess?.({ target: request });
        return;
      }
      const before = new Map([...data.stores].map(([k, s]) => [k, { ...s, indexes: new Map(s.indexes), rows: new Map(s.rows) }]));
      data.version = target;
      const tx = new FakeTransaction(db, [...data.stores.keys()], "versionchange");
      db.upgrading = tx;
      // Les magasins créés pendant la montée de version rejoignent la transaction.
      const objectStore = tx.objectStore.bind(tx);
      tx.objectStore = (storeName: string) =>
        data.stores.has(storeName) ? new FakeObjectStore(tx, data.stores.get(storeName)!) : objectStore(storeName);
      request.transaction = tx;
      tx.oncomplete = () => {
        db.upgrading = null;
        request.transaction = null;
        request.onsuccess?.({ target: request });
      };
      tx.onabort = () => {
        db.upgrading = null;
        data.version = oldVersion;
        data.stores = before;
        request.error = tx.error ?? new Error("AbortError");
        request.onerror?.({ target: request });
      };
      try {
        request.onupgradeneeded?.({ target: request, oldVersion, newVersion: target });
      } catch (error) {
        tx.abort(error instanceof Error ? error : new Error(String(error)));
      }
    }, 0);
    return request;
  },
};

/** Installe la base factice comme `indexedDB` global ; renvoie la fonction qui la retire et vide les bases. */
export function installFakeIndexedDb(): () => void {
  const scope = globalThis as Record<string, unknown>;
  const previous = { indexedDB: scope.indexedDB, IDBKeyRange: scope.IDBKeyRange };
  databases.clear();
  scope.indexedDB = fakeIndexedDb;
  scope.IDBKeyRange = { only: (value: unknown) => ({ only: value }) };
  return () => {
    databases.clear();
    scope.indexedDB = previous.indexedDB;
    scope.IDBKeyRange = previous.IDBKeyRange;
  };
}
