import os
import sys
import shutil
import tempfile
import subprocess
from datetime import datetime
from pathlib import Path
from engine import VERSION, APP_NAME

base = Path(__file__).resolve().parent
os.chdir(base)
if os.name != "nt":
    raise SystemExit("Запустите сборку на Windows x64")
from fetch import prepare, URL
try:
    prepare(base)
except Exception as exc:
    raise SystemExit(f"Ошибка загрузки: {exc}\nСкачайте {URL} и скопируйте ffmpeg.exe и ffprobe.exe из bin в {base / 'ffmpeg'}")
args = []
for name in ("ffmpeg.exe","ffprobe.exe"):
    path = base/"ffmpeg"/name
    if not path.is_file():
        raise SystemExit(f"Добавьте {path} из папки bin сборки FFmpeg Essentials")
    args.extend(["--add-binary",f"{path};ffmpeg"])
python = sys.executable
subprocess.run([python,"-m","unittest","-v","test_engine"],check=True)
dest = base/"dist"/datetime.now().strftime("%Y%m%d-%H%M%S")
name = APP_NAME
subprocess.run([python,"-m","PyInstaller","--clean","--onefile","--windowed",
    "--icon","converter.ico","--add-data","converter.ico;.",
    "--noupx","--name",name,"--collect-all","tkinterdnd2","--distpath",str(dest),
    *args,"video_converter.py"],check=True)
exe = dest/(name+".exe")
with tempfile.TemporaryDirectory() as tmp:
    local = Path(tmp)/exe.name
    shutil.copyfile(exe,local)
    result = subprocess.run([str(local),"--self-test"],cwd=tmp,timeout=180)
    report = Path(tmp)/"result.txt"
    msg = report.read_text(encoding="utf8") if report.exists() else "Нет отчёта"
    if result.returncode or msg!="OK":
        raise SystemExit("Автопроверка не пройдена. "+msg)
print("SELF-TEST OK", VERSION, exe)
if not os.environ.get("CI"):
    os.startfile(str(dest))
