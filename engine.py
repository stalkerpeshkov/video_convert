"""Local conversion. No Tk dependencies."""
import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Thread

VERSION = "3.0.5"
APP_NAME = f"Конвертер для работяг {VERSION}"
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
OPTIONS = dict(stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.PIPE,
               creationflags=sp.CREATE_NO_WINDOW if os.name == "nt" else 0,
               text=True, encoding="utf-8", errors="replace")


def tool(name):
    path = ROOT / "ffmpeg" / (name + (".exe" if os.name == "nt" else ""))
    if path.is_file():
        return str(path)
    if not getattr(sys, "frozen", False) and shutil.which(name):
        return shutil.which(name)
    raise RuntimeError(f"Отсутствует {name}. Проверьте комплект сборки.")


class Cancelled(Exception):
    pass


class MediaError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    video: int = 2500
    audio: int = 128
    profile: str = "main"
    compatible: bool = False
    full_hd: bool = False
    gpu: bool = False

    @property
    def tag(self):
        return f"{1080 if self.full_hd else 720}p · {'NVENC' if self.gpu else 'CPU'}"


MODES = tuple(Settings(compatible=True, full_hd=hd, gpu=gpu)
              for hd in (False,True) for gpu in (False,True))


def run(args, stop, progress=None, timeout=None):
    if stop.is_set():
        raise Cancelled
    deadline = time.monotonic() + timeout if timeout else None
    with sp.Popen(args, **OPTIONS) as p:
        errors = []
        def drain():
            for line in p.stderr:
                errors.append(line.strip())
                del errors[:-6]
        reader = Thread(target=drain)
        reader.start()
        lines = []
        def read():
            for line in p.stdout:
                if progress is None:
                    lines.append(line)
                elif line.startswith("out_time_us="):
                    value = line.partition("=")[2].strip()
                    if value.isdigit():
                        progress(int(value)/1e6)
        output = Thread(target=read)
        output.start()
        try:
            while p.poll() is None:
                if stop.wait(.08):
                    raise Cancelled
                if deadline and time.monotonic() > deadline:
                    raise MediaError("Превышено время анализа")
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()
            reader.join()
            output.join()
        if stop.is_set():
            raise Cancelled
        if p.returncode:
            raise MediaError("\n".join(errors)[-700:] or f"Код ошибки {p.returncode}")
        return "".join(lines)


def probe(path, stop):
    info = json.loads(run([tool("ffprobe"), "-v","error","-of","json",
        "-show_entries","format=duration:stream=index,codec_type,codec_name,profile,bit_rate,pix_fmt,duration,width,height,level,color_range,avg_frame_rate,r_frame_rate,channels,sample_rate:stream_disposition=attached_pic",
        str(path)], stop, timeout=60))
    streams = info.get("streams", [])
    v = next((s for s in streams if s["codec_type"] == "video" and
              not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in streams if s["codec_type"] == "audio"), None)
    if not v:
        raise MediaError("Видеодорожка не найдена")
    return v, a, float(info.get("format", {}).get("duration") or v.get("duration") or 0)


def matches(v, a, cfg):
    def fits(s, limit):
        return 0 < int(s.get("bit_rate") or 0) <= limit*1000
    return (v.get("codec_name") == "h264" and
            v.get("profile","").lower().removeprefix("constrained ") == cfg.profile
            and v.get("pix_fmt") in ("yuv420p", "yuvj420p") and fits(v,cfg.video),
            not a or (a.get("codec_name") == "aac" and fits(a,cfg.audio)))


def publish(tmp, folder, stem):
    for i in range(1, 10001):
        dest = folder / (stem + (f" ({i})" if i > 1 else "") + ".mp4")
        try:
            if os.name == "nt":
                tmp.rename(dest)  # Windows refuses an existing destination
            else:
                os.link(tmp, dest)
            return dest
        except FileExistsError:
            continue
    raise MediaError("Не удалось подобрать свободное имя")


def convert(src, folder, cfg, stop, report):
    src = Path(src).resolve()
    before = src.stat().st_size
    report("Анализ", None, "")
    v,a,duration = probe(src,stop)
    cv,ca = matches(v,a,cfg)
    if cfg.compatible:
        cv, ca = False, False
    folder.mkdir(parents=True, exist_ok=True)
    estimate = duration * (cfg.video + (cfg.audio if a else 0))*125
    if shutil.disk_usage(folder).free < (before if cv and ca else estimate)*1.02:
        raise MediaError("Недостаточно места по предварительной оценке")
    ff = tool("ffmpeg")
    video_rate, audio_rate = int(cfg.video*.96), int(cfg.audio*.94)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".ltp-") as scratch:
        tmp = Path(scratch)/"part.mp4"
        gpu_error = None
        codecs = ("copy",) if cv else ("h264_nvenc", "libx264")
        if cfg.compatible:
            width,height,level = (1920,1080,40) if cfg.full_hd else (1280,720,31)
            if not cfg.gpu:
                codecs = ("libx264",)
            video_rate, audio_rate = 2100, 112
        for codec in codecs:
            label = {"copy":"Копия видео", "libx264":"CPU · x264",
                     "h264_nvenc":"GPU · NVENC"}[codec]
            label += (" + AAC" if not ca else " + копия звука" if a else " · без звука")
            if gpu_error:
                label = "NVENC → " + label
            report(label, 0 if duration else None, "")
            args = [ff,"-nostdin","-hide_banner","-v","error","-xerror","-y",
                    "-progress","pipe:1","-nostats","-i",str(src),"-map",f"0:{v['index']}"]
            if a:
                args += ["-map",f"0:{a['index']}"]
            args += ["-c:v",codec]
            if codec != "copy":
                args += ["-vf","pad=ceil(iw/2)*2:ceil(ih/2)*2","-pix_fmt","yuv420p",
                         "-profile:v",cfg.profile,"-maxrate",f"{video_rate}k",
                         "-bufsize",f"{video_rate*2}k"]
                if codec == "libx264":
                    args += ["-preset","medium","-crf","19"]
                else:
                    args += ["-preset","p6","-rc","vbr","-cq","19","-b:v",f"{int(video_rate*.95)}k"]
                if cfg.profile == "baseline":
                    args += ["-bf","0"]
            if cfg.compatible:
                if 0 < duration < 15:
                    # Keep the initial VBV burst inside the short clip average budget.
                    args[args.index("-bufsize")+1] = f"{max(160,int(duration*250))}k"
                args[args.index("-vf")+1] = (
                    f"fps=30,scale=w='min({width},iw)':h='min({height},ih)':"
                    "force_original_aspect_ratio=decrease:force_divisible_by=2:"
                    "in_range=auto:out_range=tv,format=yuv420p")
                args += ["-level:v",f"{level/10:.1f}","-color_range","tv","-g","60","-bf","0",
                         "-refs","2","-video_track_timescale","90000",
                         "-map_metadata","-1","-map_chapters","-1","-tag:v","avc1"]
                if a:
                    args += ["-profile:a","aac_low","-ar","48000","-af","aresample=async=1:first_pts=0"]
            if a:
                args += ["-c:a","copy"] if ca else ["-c:a","aac","-ac","2","-b:a",f"{audio_rate}k"]
            args += ["-movflags","+faststart",str(tmp)]
            start = time.monotonic()
            elapsed = 0
            def progress(t):
                nonlocal elapsed
                elapsed = max(elapsed,t)
                speed = t/max(.01,time.monotonic()-start)
                eta = int(max(0,duration-t)/speed) if speed and duration else None
                detail = f"{speed:.1f}×" + (f" · осталось ≈ {eta//60}:{eta%60:02}" if eta is not None else "")
                report(label, min(99,100*t/duration) if duration else None, detail)
            try:
                run(args,stop,progress)
            except MediaError as exc:
                reason = str(exc).lower()
                gpu_issue = any(x in reason for x in ("nvenc","cuda","nvidia","no capable devices"))
                # out_time_us may advance on audio before the first video packet.
                init_failed = any(message in reason for message in (
                    "could not open encoder before eof",
                    "error while opening encoder",
                    "cannot load nvcuda",
                    "no capable devices found",
                ))
                if (codec == "h264_nvenc" and gpu_issue and
                        (elapsed == 0 or init_failed) and "no space left" not in reason):
                    gpu_error = str(exc)
                    report("NVENC недоступен", None, "Переход на CPU")
                    continue
                if gpu_error:
                    raise MediaError(f"NVENC: {gpu_error}\nCPU: {exc}") from exc
                raise
            report("Проверка MP4",99,"")
            ov,oa,length = probe(tmp,stop)
            if bool(a)!=bool(oa) or length <= 0 or (duration and length < duration-max(2,duration*.002)):
                raise MediaError("Проверьте длительность или дорожки исходника")
            good_v,good_a = matches(ov,oa,cfg)
            if cfg.compatible:
                if (ov.get("pix_fmt") != "yuv420p" or ov.get("level") != level or
                    ov.get("avg_frame_rate") != "30/1" or ov.get("r_frame_rate") != "30/1" or
                    ov.get("width",0)>width or ov.get("height",0)>height or
                    (oa and (oa.get("profile")!="LC" or oa.get("channels")!=2 or oa.get("sample_rate")!="48000"))):
                    raise MediaError(f"Проверка режима совместимости: {ov} {oa}")
                report("Проверка декодирования",99,"")
                run([ff,"-nostdin","-v","error","-xerror","-i",str(tmp),"-f","null","-"],stop)
            if good_v and good_a:
                if stop.is_set():
                    raise Cancelled
                size = tmp.stat().st_size
                stem = src.stem
                if cfg.compatible:
                    actual = "NVENC" if codec=="h264_nvenc" else ("CPU-fallback" if gpu_error else "CPU")
                    stem = f"{ov['width']}x{ov['height']}_{actual}_{stem}"
                return publish(tmp,folder,stem), label, before, size
            details = ["MP4 не прошёл проверку. Автоповтор отключён."]
            if not good_v:
                details.append(f"Видео: {ov.get('codec_name')} {ov.get('profile')} {ov.get('pix_fmt')}, "
                               f"{ov.get('bit_rate','?')} бит/с. Нужно H.264 {cfg.profile} yuv420p или yuvj420p до {cfg.video*1000} бит/с.")
            if not good_a:
                details.append(f"Звук: {oa.get('codec_name')}, {oa.get('bit_rate','?')} бит/с. "
                               f"Нужно AAC до {cfg.audio*1000} бит/с.")
            raise MediaError("\n".join(details))
