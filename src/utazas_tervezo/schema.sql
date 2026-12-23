-- Utazástervező tároló, 1. verzió. Nincs DELETE (triggerek tiltják): archived_at jelöli az eltávolítottat.
-- Ár mindig a lekérés idejével (ar NOT NULL => ar_ideje NOT NULL); hiányzó adat NULL, nem becslés.
CREATE TABLE utas (
  id INTEGER PRIMARY KEY,
  nev TEXT NOT NULL,
  eletkor INTEGER CHECK (eletkor IS NULL OR eletkor BETWEEN 0 AND 120),
  etkezes TEXT,
  megjegyzes TEXT,
  created_at TEXT NOT NULL,
  archived_at TEXT
);
CREATE TABLE ut (
  id INTEGER PRIMARY KEY,
  cim TEXT NOT NULL,
  cel TEXT,
  kezdet TEXT,
  veg TEXT,
  created_at TEXT NOT NULL,
  archived_at TEXT
);
CREATE TABLE ut_utas (
  ut_id INTEGER NOT NULL REFERENCES ut(id),
  utas_id INTEGER NOT NULL REFERENCES utas(id),
  archived_at TEXT,
  PRIMARY KEY (ut_id, utas_id)
);
CREATE TABLE megkotes (
  id INTEGER PRIMARY KEY,
  ut_id INTEGER NOT NULL REFERENCES ut(id),
  utas_id INTEGER REFERENCES utas(id),
  kulcs TEXT NOT NULL,
  ertek TEXT,
  created_at TEXT NOT NULL,
  archived_at TEXT
);
CREATE TABLE elem (
  id INTEGER PRIMARY KEY,
  ut_id INTEGER NOT NULL REFERENCES ut(id),
  tipus TEXT NOT NULL CHECK (tipus IN ('utazas', 'szallas', 'program', 'etkezes')),
  cim TEXT NOT NULL,
  kezdet TEXT,
  veg TEXT,
  rogzitett INTEGER NOT NULL DEFAULT 0 CHECK (rogzitett IN (0, 1)),
  ar INTEGER CHECK (ar IS NULL OR ar >= 0),
  ar_ideje TEXT,
  forras TEXT,
  link TEXT,
  created_at TEXT NOT NULL,
  archived_at TEXT,
  CHECK (ar IS NULL OR ar_ideje IS NOT NULL)
);
CREATE TABLE ar_elozmeny (
  id INTEGER PRIMARY KEY,
  elem_id INTEGER NOT NULL REFERENCES elem(id),
  ar INTEGER NOT NULL CHECK (ar >= 0),
  ar_ideje TEXT NOT NULL,
  forras TEXT
);
CREATE INDEX elem_ut ON elem(ut_id);
CREATE INDEX ar_elozmeny_elem ON ar_elozmeny(elem_id);
CREATE TRIGGER utas_nincs_delete BEFORE DELETE ON utas BEGIN SELECT RAISE(ABORT, 'nincs DELETE: archived_at'); END;
CREATE TRIGGER ut_nincs_delete BEFORE DELETE ON ut BEGIN SELECT RAISE(ABORT, 'nincs DELETE: archived_at'); END;
CREATE TRIGGER ut_utas_nincs_delete BEFORE DELETE ON ut_utas BEGIN SELECT RAISE(ABORT, 'nincs DELETE: archived_at'); END;
CREATE TRIGGER megkotes_nincs_delete BEFORE DELETE ON megkotes BEGIN SELECT RAISE(ABORT, 'nincs DELETE: archived_at'); END;
CREATE TRIGGER elem_nincs_delete BEFORE DELETE ON elem BEGIN SELECT RAISE(ABORT, 'nincs DELETE: archived_at'); END;
CREATE TRIGGER ar_elozmeny_nincs_delete BEFORE DELETE ON ar_elozmeny BEGIN SELECT RAISE(ABORT, 'nincs DELETE: archived_at'); END;
