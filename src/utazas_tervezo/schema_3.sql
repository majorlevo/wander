-- Utazástervező tároló, 3. verzió: az ajánlat érkezési/hazaérkezési ideje és a járatszám lehet ismeretlen (NULL), új oszlop: légitársaság.
-- Ok: a SerpApi-deals csak dátumot és légitársaságot ad, órát és járatszámot nem; az ismeretlen marad NULL, nem becslés.
-- SQLite nem tudja a NOT NULL-t módosítani, ezért új tábla készül; a régi tábla adatai VÁLTOZATLANUL megmaradnak
-- `ajanlat_v2_mentes` néven (nincs DROP, nincs DELETE). Az ajanlat_ar_elozmeny a név szerint hivatkozott `ajanlat`-ra mutat tovább.
PRAGMA legacy_alter_table = ON;
CREATE TABLE ajanlat_uj (
  id INTEGER PRIMARY KEY,
  forras TEXT NOT NULL,
  honnan TEXT NOT NULL,
  cel TEXT NOT NULL,
  varos TEXT NOT NULL,
  orszag TEXT,
  oi TEXT NOT NULL,
  oe TEXT,
  vi TEXT NOT NULL,
  ve TEXT,
  ar INTEGER CHECK (ar IS NULL OR ar >= 0),
  penznem TEXT,
  jarat_oda TEXT,
  jarat_vissza TEXT,
  lekerve TEXT NOT NULL,
  elso_latas TEXT NOT NULL,
  utolso_latas TEXT NOT NULL,
  legitarsasag TEXT,
  UNIQUE (forras, honnan, cel, oi, vi)
);
INSERT INTO ajanlat_uj (id, forras, honnan, cel, varos, orszag, oi, oe, vi, ve, ar, penznem, jarat_oda, jarat_vissza,
                        lekerve, elso_latas, utolso_latas, legitarsasag)
  SELECT id, forras, honnan, cel, varos, orszag, oi, oe, vi, ve, ar, penznem, jarat_oda, jarat_vissza,
         lekerve, elso_latas, utolso_latas, CASE WHEN forras = 'ryanair' THEN 'FR' ELSE NULL END
  FROM ajanlat;
ALTER TABLE ajanlat RENAME TO ajanlat_v2_mentes;
ALTER TABLE ajanlat_uj RENAME TO ajanlat;
CREATE INDEX ajanlat3_oi ON ajanlat(oi);
CREATE INDEX ajanlat3_cel ON ajanlat(cel);
CREATE TRIGGER ajanlat3_nincs_delete BEFORE DELETE ON ajanlat BEGIN SELECT RAISE(ABORT, 'nincs DELETE: a lekérdezés szűri az elavultat'); END;
PRAGMA legacy_alter_table = OFF;
