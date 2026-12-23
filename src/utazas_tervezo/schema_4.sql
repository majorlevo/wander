-- Utazástervező tároló, 4. verzió: a mentett személyek két új mezője (Wander app). Meglévő sor nem változik, nincs DELETE.
-- gluten: 1 = gluténmentesen eszik, 0 = nem, NULL = nincs megadva. tempo: a személy kedvelt napi tempója.
ALTER TABLE utas ADD COLUMN gluten INTEGER CHECK (gluten IS NULL OR gluten IN (0, 1));
ALTER TABLE utas ADD COLUMN tempo TEXT CHECK (tempo IS NULL OR tempo IN ('laza', 'kozepes', 'feszes'));
