"""Create a reproducible, local-only A1-U release from an explicit file list."""
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from verify_local import ROOT, HERE, dependencies

SOURCE = ("au.py","study.py","scope137.py","agecheck.py","fixtures.py","test_au.py",
          "verify_local.py","analyze_local.py","pack.py","README.md")
EVIDENCE = ("agecheck.json","fixture-5.csv","fixture-6.csv","fixture-first.csv",
            "inputs.json","scope.csv","simulation.json","trials.csv")


def pack():
    names = dependencies() + ["A1-U/"+s for s in SOURCE] + ["A1-U/evidence/"+s for s in EVIDENCE]
    data = {f:(ROOT/f).read_bytes() for f in sorted(names)}
    manifest = "".join(f"{sha256(b).hexdigest()}  {f}\n" for f,b in data.items()).encode("utf-8")
    data["A1-U/SHA256.txt"] = manifest
    buf = BytesIO()
    with ZipFile(buf,"w") as z:
        for name, body in data.items():
            item = ZipInfo(name, (2026,12,24,0,0,0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item, body, compress_type=ZIP_DEFLATED, compresslevel=9)
    blob = buf.getvalue()
    for name, content in (("SHA256.txt",manifest),("klpm_a1u_offline.zip",blob)):
        path = HERE/name
        if path.exists():
            if path.read_bytes() != content:
                raise ValueError("Keep prior release: "+name)
        else:
            with path.open("xb") as fd:
                fd.write(content)
    print(len(data), "files", sha256(blob).hexdigest())


if __name__ == "__main__":
    pack()
