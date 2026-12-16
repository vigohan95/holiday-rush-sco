"""Stage contest data with the same column mapping and load lock as the local install."""
import io
from pathlib import Path
import sys
import tempfile
import urllib.request
import zipfile

from setup import load_dataset as loader

REV = "90f15b90705043aab2cd79092db925acc3604a62"
URL = f"https://codeload.github.com/isc-chlangle/sc-developer-contest-setup/zip/{REV}"
FINGERPRINT = "7a491209bfb2164e675d1efcda43692a4f6aab19cdccde3fa85f7453f14013f9"


def prepare(data, dest):
    box = dest / "csv"
    box.mkdir(parents=True)
    want, cols = {}, {}
    for name, table, mapping in loader.PLAN:
        cols[name], want[table] = loader.stage(data / f"{name}.csv", box / f"{name}.csv", mapping)
    fp = loader.fingerprint(box)
    if fp != FINGERPRINT or sum(want.values()) != 30938:
        raise ValueError("Unexpected SCO dataset or staging format")
    loader.write_plan(box, want, cols)
    # An IRIS terminal continues after errors. Only a successful install can print the marker.
    script = loader.session_script(fp, "/tmp/hr-load-demo", False, nonce="desk")
    script += """
set ready=0 if ($namespace="SC")&&($get(rc,-1)=0) { set sc=$system.OBJ.LoadDir("/opt/desk/src","ck",,1) if sc=1 { set sc=$system.OBJ.Load("/opt/desk/Desk.cls","ck") if sc=1 { set ready=##class(HolidayRush.Desk).Install() } } }
if $get(ready)=1 write !,"HR_DESK_READY",!
halt
"""
    (dest / "install.script").write_text(script, encoding="utf-8", newline="\n")
    print(f"{len(want)} tables, {sum(want.values())} rows, {fp}")


def fetch(dest):
    with urllib.request.urlopen(URL, timeout=60) as response:
        archive = zipfile.ZipFile(io.BytesIO(response.read()))
    with archive, tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        for name, _, _ in loader.PLAN:
            path = f"sc-developer-contest-setup-{REV}/dataset/{name}.csv"
            (data / f"{name}.csv").write_bytes(archive.read(path))
        prepare(data, dest)


if __name__ == "__main__":
    fetch(Path(sys.argv[1]))
