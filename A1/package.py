"""Pack only the offline kit. No remote launcher or raw per-request archive."""
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from verify import DEPS, HERE, ROOT, check_inputs


def build():
    check_inputs(True)
    paths = list(DEPS)
    paths += ["A1/" + f for f in (
        "README.md", "a1.py", "audit.py", "paired.py", "replay137.py", "test_a1.py",
        "verify.py", "package.py", "evidence/historical.json", "evidence/simulation.json",
        "evidence/summary137.csv", "evidence/shadow137.csv")]
    data = {f: (ROOT / f).read_bytes() for f in sorted(paths)}
    content = "".join(f"{sha256(b).hexdigest()}  {name}\n" for name, b in data.items()).encode()
    data["A1/SHA256.txt"] = content
    buffer = BytesIO()
    with ZipFile(buffer, "w") as z:
        for name, body in data.items():
            info = ZipInfo(name, (2026, 12, 24, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, body, compress_type=ZIP_DEFLATED, compresslevel=9)
    bundle = buffer.getvalue()
    for name, body in (("SHA256.txt", content), ("klpm_a1_offline.zip", bundle)):
        path = HERE / name
        if not path.exists():
            with path.open("xb") as f:
                f.write(body)
        elif path.read_bytes() != body:
            raise ValueError(f"Existing release differs: {path}. Keep the prior release.")
    print(sha256(bundle).hexdigest(), " klpm_a1_offline.zip")


if __name__ == "__main__":
    build()
