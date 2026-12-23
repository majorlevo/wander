-- Utazástervező tároló, 2. verzió: ajánlat-tár (a gyorsítótártól független, a dátumablak eltolódása nem veszíti el a régi árat).
-- Kulcs: forrás + honnan + cél + oda-indulás + vissza-indulás. Nincs DELETE: az elavultat a lekérdezés szűri.
-- elso_latas / utolso_latas: az ajánlat első/utolsó látásának ideje (UTC; a forrás lekérésének ideje, nem az írásé).
CREATE TABLE ajanlat (
  id INTEGER PRIMARY KEY,
  forras TEXT NOT NULL,
  honnan TEXT NOT NULL,
  cel TEXT NOT NULL,
  varos TEXT NOT NULL,
  orszag TEXT,
  oi TEXT NOT NULL,
  oe TEXT NOT NULL,
  vi TEXT NOT NULL,
  ve TEXT NOT NULL,
  ar INTEGER CHECK (ar IS NULL OR ar >= 0),
  penznem TEXT,
  jarat_oda TEXT,
  jarat_vissza TEXT,
  lekerve TEXT NOT NULL,
  elso_latas TEXT NOT NULL,
  utolso_latas TEXT NOT NULL,
  UNIQUE (forras, honnan, cel, oi, vi)
);
CREATE TABLE ajanlat_ar_elozmeny (
  id INTEGER PRIMARY KEY,
  ajanlat_id INTEGER NOT NULL REFERENCES ajanlat(id),
  ar INTEGER NOT NULL CHECK (ar >= 0),
  penznem TEXT,
  ar_ideje TEXT NOT NULL
);
CREATE INDEX ajanlat_oi ON ajanlat(oi);
CREATE INDEX ajanlat_cel ON ajanlat(cel);
CREATE INDEX ajanlat_elozmeny_aj ON ajanlat_ar_elozmeny(ajanlat_id);
CREATE TRIGGER ajanlat_nincs_delete BEFORE DELETE ON ajanlat BEGIN SELECT RAISE(ABORT, 'nincs DELETE: a lekérdezés szűri az elavultat'); END;
CREATE TRIGGER ajanlat_elozmeny_nincs_delete BEFORE DELETE ON ajanlat_ar_elozmeny BEGIN SELECT RAISE(ABORT, 'nincs DELETE'); END;
