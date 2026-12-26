"""Atomi JSON-fájlírás (600-as joggal) a közös moduloknak."""
import json
import os
import tempfile
from pathlib import Path


def ir_json(cel, adat) -> None:
    """A fájl vagy a régi, vagy a teljes új tartalmat mutatja, félkészet soha."""
    cel = Path(cel)
    cel.parent.mkdir(parents=True, exist_ok=True)
    fd, ideiglenes = tempfile.mkstemp(dir=cel.parent, prefix=f".{cel.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(adat, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(ideiglenes, cel)
    finally:
        if os.path.exists(ideiglenes):  # csak sikertelen írás után marad
            os.unlink(ideiglenes)
