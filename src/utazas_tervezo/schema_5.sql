-- Utazástervező tároló, 5. verzió: megállók (körút), szakaszok, egyirányú árak, kaland-napló. Csak hozzáad: meglévő oszlop és
-- sor értéke nem változik (kivéve az új, üres megallo_id kitöltését). Visszaállítás: a migráció előtti másolat
-- (`utazas.sqlite.v4-mentes`) visszamásolása a régi kóddal.
CREATE TABLE megallo (
  id INTEGER PRIMARY KEY,
  ut_id INTEGER NOT NULL REFERENCES ut(id),
  sorrend INTEGER NOT NULL,
  cel TEXT,
  nev TEXT,
  tol TEXT,
  ig TEXT,
  created_at TEXT NOT NULL,
  archived_at TEXT
);
CREATE INDEX megallo_ut ON megallo(ut_id);
ALTER TABLE elem ADD COLUMN megallo_id INTEGER REFERENCES megallo(id);
ALTER TABLE elem ADD COLUMN honnan TEXT;
ALTER TABLE elem ADD COLUMN hova TEXT;
ALTER TABLE elem ADD COLUMN mod TEXT;
INSERT INTO megallo (ut_id, sorrend, cel, tol, ig, created_at) SELECT id, 1, cel, kezdet, veg, created_at FROM ut ORDER BY id;
UPDATE elem SET megallo_id = (SELECT m.id FROM megallo m WHERE m.ut_id = elem.ut_id) WHERE tipus IN ('szallas', 'utazas');
CREATE TABLE egyiranyu (
  id INTEGER PRIMARY KEY,
  forras TEXT NOT NULL,
  honnan TEXT NOT NULL,
  hova TEXT NOT NULL,
  nap TEXT NOT NULL,
  indul TEXT,
  erkezik TEXT,
  ar INTEGER CHECK (ar IS NULL OR ar >= 0),
  penznem TEXT,
  jarat TEXT,
  lekerve TEXT NOT NULL,
  UNIQUE (forras, honnan, hova, nap)
);
CREATE TABLE kaland (
  id INTEGER PRIMARY KEY,
  kulcs TEXT NOT NULL UNIQUE,
  adat TEXT NOT NULL,
  ar_per_nap INTEGER,
  kiadva TEXT NOT NULL,
  allapot TEXT NOT NULL DEFAULT 'uj',
  ut_id INTEGER REFERENCES ut(id),
  kartyan TEXT
);
CREATE TRIGGER megallo_nincs_delete BEFORE DELETE ON megallo BEGIN SELECT RAISE(ABORT, 'nincs DELETE: archived_at'); END;
CREATE TRIGGER egyiranyu_nincs_delete BEFORE DELETE ON egyiranyu BEGIN SELECT RAISE(ABORT, 'nincs DELETE'); END;
CREATE TRIGGER kaland_nincs_delete BEFORE DELETE ON kaland BEGIN SELECT RAISE(ABORT, 'nincs DELETE'); END;
