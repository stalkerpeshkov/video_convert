import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path
from urllib.request import urlopen

URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
NAMES = ("ffmpeg.exe", "ffprobe.exe")


def prepare(base):
    folder = base/"ffmpeg"
    folder.mkdir(exist_ok=True)
    if all((folder/name).is_file() for name in NAMES):
        return
    print("Загрузка FFmpeg Essentials и FFprobe с gyan.dev...", flush=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        with urlopen(URL+".sha256", timeout=60) as response:
            expected = response.read(512).decode().strip().split()[0].lower()
        archive = Path(tmp)/"tools.zip"
        digest = hashlib.sha256()
        with urlopen(URL, timeout=120) as response, archive.open("wb") as out:
            while block := response.read(1024*1024):
                out.write(block)
                digest.update(block)
                print(f"\rПолучено {out.tell()/1048576:.1f} МБ", end="", flush=True)
        print()
        if digest.hexdigest() != expected:
            raise ValueError("SHA-256 архива не совпадает. Повторите сборку.")
        with zipfile.ZipFile(archive) as z:
            for name in NAMES:
                member, = [p for p in z.namelist() if p.endswith("/bin/"+name)]
                with z.open(member) as src, (Path(tmp)/name).open("wb") as dest:
                    shutil.copyfileobj(src, dest)
        for name in NAMES:
            if not (folder/name).exists():
                (Path(tmp)/name).rename(folder/name)
        print("SHA-256 проверена. FFmpeg и FFprobe готовы.")
