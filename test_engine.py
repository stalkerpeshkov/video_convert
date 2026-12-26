from engine import *
import unittest
from threading import Event


class Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stop = Event()
        self.src = self.root/"Тест видео.mov"
        self.events = []

    def test_compatible(self):
        self.make("libx264")
        out,method,_,_=self.go(cfg=Settings(compatible=True))
        v,a,_=probe(out,self.stop)
        self.assertEqual((v["avg_frame_rate"],v["level"],a["profile"]),("30/1",31,"LC"))
        self.assertIn("CPU",method)

    def test_full_range_copy(self):
        run([tool("ffmpeg"),"-v","error","-f","lavfi","-i","testsrc2=size=320x240:duration=2",
             "-c:v","libx264","-profile:v","main","-color_range","pc",str(self.src)],self.stop)
        out,method,_,_=self.go()
        self.assertIn("Копия видео",method)
        def hashes(path):
            return run([tool("ffmpeg"),"-v","error","-i",str(path),"-f","framemd5","-"],self.stop)
        self.assertEqual(hashes(self.src),hashes(out))
        self.assertEqual(probe(out,self.stop)[0]["pix_fmt"],probe(self.src,self.stop)[0]["pix_fmt"])

    def test_screenshot(self):
        v=dict(codec_name="h264",profile="Main",pix_fmt="yuvj420p",bit_rate="2315888")
        self.assertTrue(matches(v,None,Settings())[0])
        for change in (dict(bit_rate="2500001"),dict(profile="High"),dict(pix_fmt="yuv422p")):
            self.assertFalse(matches(v|change,None,Settings())[0])

    def make(self,video="mpeg4",audio="pcm_s16le"):
        args = [tool("ffmpeg"),"-v","error","-f","lavfi","-i","testsrc2=size=320x240:rate=24"]
        if audio:
            args += ["-f","lavfi","-i","sine","-c:a",audio]
        if video=="libx264":
            args += ["-profile:v","main"]
        run(args+["-t","3","-c:v",video,str(self.src)],self.stop)

    def go(self,src=None,cfg=Settings()):
        return convert(src or self.src,self.root,cfg,self.stop,lambda *x:self.events.append(x))

    def test_copy_and_collision(self):
        self.make()
        out,mode,_,_=self.go()
        self.assertTrue(any(x[2] and "×" in x[2] for x in self.events))
        data=out.read_bytes()
        other,mode,_,_=self.go(out)
        self.assertIn("Копия видео + копия",mode)
        self.assertNotEqual(out,other)
        self.assertEqual(out.read_bytes(),data)
        self.assertFalse(list(self.root.glob(".ltp-*")))
        print(self.events[:6])

    def test_audio_only(self):
        self.make("libx264")
        self.assertEqual(self.go()[1],"Копия видео + AAC")

    def test_silent(self):
        self.make(audio=None)
        out=self.go(cfg=Settings(profile="baseline"))[0]
        self.assertIsNone(probe(out,self.stop)[1])

    def test_bad(self):
        self.src.write_bytes(b"bad")
        with self.assertRaises(MediaError):
            self.go()
        self.assertFalse(list(self.root.glob("*.mp4")))

    def test_cancel(self):
        self.make()
        def cancel(label,*args):
            if label!="Анализ":
                self.stop.set()
        with self.assertRaises(Cancelled):
            convert(self.src,self.root,Settings(),self.stop,cancel)
        self.assertEqual(list(self.root.iterdir()),[self.src])

    def test_unknown(self):
        self.assertFalse(matches(dict(codec_name="h264",profile="Main",pix_fmt="yuv420p"),None,Settings())[0])



class RetryTests(unittest.TestCase):
    def simulate(self, mode):
        from unittest.mock import patch
        calls=[]
        def fake(args,stop,cb):
            calls.append(args[args.index("-c:v")+1])
            if mode in ("audio_first", "disk") and len(calls)==1:
                cb(0.128)
                error = "[h264_nvenc] Could not open encoder before EOF"
                if mode=="disk":
                    error += " No space left on device"
                raise MediaError(error)
            if mode=="late":
                cb(12)
            if mode!="invalid":
                raise MediaError("h264_nvenc failed" if len(calls)==1 else "CPU failed")
        invalid=dict(index=0,codec_name="h264",profile="Main",pix_fmt="yuv420p",bit_rate="2510000")
        with tempfile.TemporaryDirectory() as tmp, patch("engine.run",fake), patch("engine.probe",return_value=(invalid,None,60)):
            with self.assertRaises(MediaError) as err:
                convert(Path(__file__),Path(tmp),Settings(),Event(),lambda *x:None)
            if mode=="invalid":
                self.assertIn("2510000",str(err.exception))
            self.assertFalse(list(Path(tmp).iterdir()))
        return calls

    def test_nvenc_open_failure_after_audio_progress(self):
        self.assertEqual(self.simulate("audio_first"),["h264_nvenc","libx264"])

    def test_disk_error_never_retries(self):
        self.assertEqual(self.simulate("disk"),["h264_nvenc"])

    def test_validation_no_retry(self):
        self.assertEqual(self.simulate("invalid"),["h264_nvenc"])

    def test_late_no_retry(self):
        self.assertEqual(self.simulate("late"),["h264_nvenc"])

    def test_init_only_once(self):
        self.assertEqual(self.simulate("init"),["h264_nvenc","libx264"])

class Comparison(unittest.TestCase):
    def test_four_jobs(self):
        from video_converter import worker
        from queue import Queue
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            src = folder/"Исходник.mp4"
            e = Event()
            run([tool("ffmpeg"),"-v","error","-f","lavfi","-i","testsrc2=size=1920x1080:rate=60:duration=3",
                 "-c:v","libx264","-preset","ultrafast",str(src)],e)
            q=Queue()
            worker(list((i,src,c) for i,c in enumerate(MODES)),folder,e,q)
            results=[]
            while not q.empty():
                kind,i,data=q.get()
                self.assertNotEqual(kind,"error",data)
                if kind=="done":
                    out=data[0]
                    v,_,_=probe(out,e)
                    self.assertEqual((v["width"],v["height"],v["level"]),(1920,1080,40) if i>=2 else (1280,720,31))
                    self.assertEqual(v["avg_frame_rate"],"30/1")
                    self.assertTrue(("NVENC_" in out.name or "CPU-fallback_" in out.name) if i%2 else "CPU_" in out.name)
                    results.append(out.name)
            print(results)
            self.assertEqual(len(set(results)),4)

if __name__=="__main__":
    unittest.main()
