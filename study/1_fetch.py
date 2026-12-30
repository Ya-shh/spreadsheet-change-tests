"""Download the public data (391 MB) from Hugging Face, check it and unpack it. Nothing in it is run here."""

import hashlib, os, urllib.request, zipfile
from common import DATA

BASE = "https://huggingface.co/datasets/KAKA22/SpreadsheetBench-v2/resolve/639f0bb8ddcc547cc35d40b8270458935cc8da64"
FILES = {
    "tasks": ("spreadsheetbench-v2.zip", "17147ef9578cd57ce76c9a719d19da7821f3e5cb0d8f776c820f699fdcdb761c"),
    "corrected": (
        "spreadsheetbench-v2-verified.zip",
        "217f73179be93137f0c56e33c926e2ac9501398b6db506d2f14c017912d06d1c",
    ),
    "runs": ("trajectory_example.zip", "73217eb9b75cc09f6a49397692560fecd0d5e073d7fd5d3c2727af686b1a3e36"),
}

for folder, (name, want) in FILES.items():
    path = f"{DATA}/zips/{name}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        urllib.request.urlretrieve(f"{BASE}/{name}", path)
    got = hashlib.sha256(open(path, "rb").read()).hexdigest()
    if got != want:
        os.remove(path)
        raise SystemExit(f"{name}: checksum does not match. The file was deleted; start this script again to download it.")
    target, n = os.path.realpath(f"{DATA}/{folder}"), 0
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            out = os.path.realpath(os.path.join(target, i.filename))
            if i.is_dir() or not out.startswith(target + os.sep) or "__MACOSX" in out:
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            open(out, "wb").write(z.read(i))
            n += 1
    print(folder, n, "files")
