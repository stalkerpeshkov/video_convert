import webbrowser
import os
import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from engine import ROOT, APP_NAME, MODES, Settings, convert, Cancelled

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
except ImportError:
    TkinterDnD = None

CONFIG = Path(os.getenv("LOCALAPPDATA",Path.home()))/"LTP"/"converter.json"


def worker(jobs, folder, stop, events):
    for key,src,cfg in jobs:
        if stop.is_set():
            break
        def report(*data):
            events.put(("progress",key,data))
        try:
            out,method,before,after = convert(src,folder or src.parent/"converted",cfg,stop,report)
            events.put(("done",key,(out,method,before,after)))
        except Cancelled:
            events.put(("cancel",key,None))
            break
        except Exception as exc:
            events.put(("error",key,str(exc)))
    events.put(("end",None,None))


class App:
    def __init__(self, root):
        self.root = root
        root.title(APP_NAME)
        if os.name == "nt":
            root.iconbitmap(default=str(ROOT/"converter.ico"))
        root.minsize(810,590)
        root.geometry("930x660")
        root.protocol("WM_DELETE_WINDOW",self.close)
        self.busy = self.closing = False
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.paths, self.outputs, self.errors = {}, {}, {}
        try:
            prefs = json.loads(CONFIG.read_text(encoding="utf8"))
            if not isinstance(prefs,dict):
                prefs = {}
        except (OSError,ValueError):
            prefs = {}
        self.dark = prefs.get("dark",True)
        self.cfg = MODES[3]
        self.fixed = {}
        self.custom = Settings()
        try:
            self.custom = self.validate(*prefs.get("custom",[]))
        except (ValueError,TypeError):
            pass
        self.folder = None
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.theme(False)
        body = ttk.Frame(root,padding=22)
        body.pack(fill="both",expand=True)
        def row():
            widget = ttk.Frame(body)
            widget.pack(fill="x",pady=5)
            return widget
        def button(frame,title,cmd,side="left",accent=False):
            widget = ttk.Button(frame,text=title,command=cmd,style="Accent.TButton" if accent else "TButton")
            widget.pack(side=side,padx=3)
            return widget
        top = row()
        ttk.Label(top,text=APP_NAME,font=("Segoe UI",19,"bold")).pack(side="left")
        button(top,"Сменить тему",self.theme,"right")
        bar = row()
        self.spec = ttk.Label(bar,style="Muted.TLabel")
        self.spec.pack(side="left")
        self.show_cfg()
        self.controls = [button(bar,"Параметры",self.options,"right")]
        line = row()
        self.controls += [button(line,"+  Добавить видео",self.pick),button(line,"Убрать",self.remove),
                          button(line,"Очистить",lambda:self.remove(True))]
        self.controls.append(button(line,"Сравнить 4 режима",self.compare))
        self.open_btn = button(line,"Открыть папку",self.open_folder,"right")
        holder = ttk.Frame(body)
        self.tree = ttk.Treeview(holder,columns=("file","state","mode","size"),show="headings",height=7)
        for col,title,width in zip(self.tree["columns"],["Файл","Статус","Обработка","Размер, МБ"],[245,110,230,155]):
            self.tree.heading(col,text=title,anchor="w")
            self.tree.column(col,width=width,minwidth=65)
        scroll = ttk.Scrollbar(holder,command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        holder.pack(fill="both",expand=True,pady=8)
        scroll.pack(side="right",fill="y")
        self.tree.pack(fill="both",expand=True)
        self.tree.bind("<Double-1>",self.details)
        self.tree.bind("<Delete>",lambda e:self.remove())
        if TkinterDnD:
            self.tree.drop_target_register(DND_FILES)
            self.tree.dnd_bind("<<Drop>>",lambda e:self.add(root.tk.splitlist(e.data)))
            self.tree.heading("file",text="Файл  ·  перетащите сюда")
        line = row()
        self.where = ttk.Label(line,text="Сохранение в converted рядом с исходником",style="Muted.TLabel")
        self.controls += [button(line,"Выбрать папку",self.destination,"right"),
                          button(line,"По умолчанию",lambda:self.destination(True),"right")]
        self.where.pack(side="left",fill="x",expand=True)
        self.status = ttk.Label(row(),text="Добавьте файлы для последовательной обработки")
        self.status.pack(anchor="w")
        self.progress = ttk.Progressbar(body)
        self.progress.pack(fill="x",pady=6)
        line = row()
        self.start_btn = button(line,"Конвертировать",self.start,"right",True)
        self.controls.append(self.start_btn)
        self.cancel = button(line,"Остановить",self.stop.set,"right")
        self.cancel.state(["disabled"])
        self.summary = ttk.Label(line,text="MP4  /  H.264 + AAC")
        self.summary.pack(side="left")
        footer = row()
        for title, url, side in (
            ("Репозиторий на GitHub", "https://github.com/stalkerpeshkov/video_convert", "left"),
            ("Telegram-канал автора", "https://t.me/blogpeshika", "right"),
        ):
            link = ttk.Label(footer, text=title, style="Link.TLabel", cursor="hand2", takefocus=True)
            link.pack(side=side, padx=3)
            for event in ("<Button-1>", "<Return>", "<space>"):
                link.bind(event, lambda e, target=url: self.open_link(target))
        root.after(80,self.poll)

    def open_link(self, url):
        try:
            if webbrowser.open(url, new=2):
                return
        except (OSError, webbrowser.Error):
            pass
        messagebox.showwarning("Не удалось открыть браузер", url, parent=self.root)

    def theme(self,toggle=True):
        if toggle:
            self.dark = not self.dark
        bg,card,fg,muted = (("#141b26","#202c3b","#f1f5fb","#b1c1d5") if self.dark else
                            ("#f2f5fa","#ffffff","#14253c","#425671"))
        s = self.style
        s.configure(".",background=bg,foreground=fg,font=("Segoe UI",10),borderwidth=0)
        s.configure("Muted.TLabel",foreground=muted)
        s.configure("TButton",background=card,padding=(12,9))
        s.configure("Accent.TButton",background="#1460cb",foreground="white")
        s.map("TButton",background=[("active","#205fae")],foreground=[("disabled","#8494a8"),("active","white")])
        s.configure("Treeview",background=card,fieldbackground=card,rowheight=34)
        s.map("Treeview",background=[("selected","#215ba4")],foreground=[("selected","white")])
        s.configure("Treeview.Heading",background=bg,foreground=muted,padding=7)
        s.configure("Horizontal.TProgressbar",background="#249f99",troughcolor=card)
        s.configure("Link.TLabel", background=bg, foreground="#94c7ff" if self.dark else "#1556ac",
                    font=("Segoe UI", 10, "underline"), padding=(0,4))
        s.map("Link.TLabel", background=[("focus","#205fae")], foreground=[("focus","white")])
        self.root.configure(bg=bg)

    @staticmethod
    def validate(v,a,p):
        if p not in ("main","baseline") or not 100<=int(v)<=50000 or not 32<=int(a)<=320:
            raise ValueError
        return Settings(int(v),int(a),p)

    def show_cfg(self):
        c = self.cfg
        if c.compatible:
            self.spec.config(text=f"До {1080 if c.full_hd else 720}p · {'Авто (NVENC / CPU)' if c.gpu else 'CPU'}  |  30 FPS · H.264 Main · AAC")
            return
        self.spec.config(text=f"{'Авто · исходное разрешение' if c==Settings() else 'Свой профиль'}   ·   H.264 {c.profile.title()}  ≤ {c.video} Кбит/с   |   AAC  ≤ {c.audio} Кбит/с")

    def options(self):
        win = tk.Toplevel(self.root)
        win.title("Параметры")
        win.transient(self.root)
        win.grab_set()
        box = ttk.Frame(win,padding=18)
        box.pack()
        c = self.custom
        fields = [tk.StringVar(value=x) for x in (c.video,c.audio,c.profile)]
        for i,name in enumerate(["Видео, Кбит/с","Звук, Кбит/с","Профиль H.264"]):
            ttk.Label(box,text=name).grid(row=i,column=0,pady=6,sticky="w")
            w = tk.Entry(box,textvariable=fields[i]) if i<2 else tk.OptionMenu(box,fields[i],"main","baseline")
            w.grid(row=i,column=1)
        def save(custom):
            if custom:
                try:
                    self.custom = self.validate(*(x.get() for x in fields))
                except ValueError:
                    messagebox.showerror("Проверьте значения","Видео 100–50000, звук 32–320 Кбит/с",parent=win)
                    return
            self.cfg = self.custom if custom else Settings()
            self.show_cfg()
            win.destroy()
        ttk.Button(box,text="Авто · как в исходнике",command=lambda:save(False)).grid(row=3,column=0)
        ttk.Button(box,text="Применить свои",command=lambda:save(True)).grid(row=3,column=1)

        def compatibility(mode):
            self.cfg = mode
            self.show_cfg()
            win.destroy()

        ttk.Label(box,text="Фиксированные режимы · 30 FPS · H.264 Main + AAC").grid(
            row=4,column=0,columnspan=2,pady=(16,6))
        for i, mode in enumerate(MODES):
            ttk.Button(box,text=mode.tag,command=lambda m=mode:compatibility(m)).grid(
                row=5+i//2,column=i%2,padx=3,pady=3,sticky="ew")

    def compare(self):
        if self.busy:
            return
        if any(k not in self.outputs for k in self.paths):
            messagebox.showinfo("Сравнение","Завершите или очистите очередь. Затем выберите один исходник для сравнения.")
            return
        name = filedialog.askopenfilename(title="Выберите исходное видео для четырёх режимов")
        if not name:
            return
        for mode in MODES:
            key = self.tree.insert("","end",values=(mode.tag+" · "+Path(name).name,"В очереди","",""))
            self.paths[key] = Path(name)
            self.fixed[key] = mode
        self.status.config(text="Четыре отдельных задания · нажмите «Конвертировать»")

    def destination(self,reset=False):
        path = None if reset else filedialog.askdirectory()
        if path or reset:
            self.folder = Path(path) if path else None
            self.where.config(text=path or "Сохранение в converted рядом с исходником")

    def pick(self):
        self.add(filedialog.askopenfilenames(filetypes=[("Видео","*.mp4 *.mov *.avi *.mkv *.webm *.ts *.wmv *.m4v *.flv"),("Все","*")]))

    def add(self,paths):
        if self.busy:
            return
        for name in paths:
            p = Path(name)
            if p.is_file() and p not in self.paths.values():
                self.paths[self.tree.insert("","end",values=(p.name,"В очереди","",""))]=p
        self.status.config(text=f"Файлов в списке — {len(self.paths)}")

    def remove(self,all_rows=False):
        if self.busy:
            return
        for k in list(self.paths) if all_rows else self.tree.selection():
            self.tree.delete(k)
            self.fixed.pop(k,None)
            self.paths.pop(k)
            self.outputs.pop(k,None)
            self.errors.pop(k,None)
        self.status.config(text=f"Файлов в списке — {len(self.paths)}")
        self.progress["value"]=0
        self.summary.config(text="")

    def details(self,event):
        k=self.tree.identify_row(event.y)
        if k in self.errors:
            messagebox.showerror(self.paths[k].name,self.errors[k])
        elif k in self.paths:
            messagebox.showinfo("Файл",str(self.outputs.get(k,self.paths[k])))

    def open_folder(self):
        k = self.tree.focus()
        path = self.outputs.get(k) or next(reversed(self.outputs.values()),None)
        if path:
            try:
                os.startfile(str(path.parent))
            except (AttributeError,OSError) as exc:
                messagebox.showinfo("Папка",str(path.parent))
        else:
            messagebox.showinfo("Папка","Папка будет доступна после сохранения первого результата.")

    def start(self):
        jobs=[(k,p,self.fixed.get(k,self.cfg)) for k,p in self.paths.items() if k not in self.outputs]
        if self.busy or not jobs:
            self.status.config(text="Добавьте новые файлы или уберите готовые из списка и добавьте заново.")
            return
        self.busy=True
        self.stop.clear()
        self.errors.clear()
        self.count=len(jobs)
        self.finished=0
        for k,_,_ in jobs:
            self.tree.set(k,"state","В очереди")
        for w in self.controls:
            w.state(["disabled"])
        self.cancel.state(["!disabled"])
        threading.Thread(target=worker,args=(jobs,self.folder,self.stop,self.events)).start()

    def poll(self):
        while not self.events.empty():
            kind,k,data=self.events.get()
            if kind=="progress":
                method,pct,detail=data
                self.tree.see(k)
                self.tree.set(k,"state",f"{pct:.0f}%" if pct is not None else "В работе")
                self.tree.set(k,"mode",method)
                self.progress["value"]=100*(self.finished+(pct or 0)/100)/self.count
                self.status.config(text=f"Файл {self.finished+1} из {self.count}   ·   {method}   {detail}")
                self.summary.config(text=f"Общий прогресс  {int(self.progress['value'])}%")
            elif kind=="end":
                self.busy=False
                for w in self.controls:
                    w.state(["!disabled"])
                self.cancel.state(["disabled"])
                self.progress["value"]=100*self.finished/self.count
                self.status.config(text=("Остановлено" if self.stop.is_set() else "Обработка завершена")+
                    (" · Двойной щелчок по ошибке покажет причину" if self.errors else ""))
                self.summary.config(text=f"Готово {self.finished-len(self.errors)} из {self.count}  ·  Ошибок {len(self.errors)}")
                self.start_btn.config(text="Повторить ошибки" if self.errors and not self.stop.is_set() else "Конвертировать")
                if self.closing:
                    return self.close()
            elif kind=="cancel":
                self.tree.set(k,"state","Отменено")
            else:
                self.finished+=1
                if kind=="error":
                    self.errors[k]=data
                    self.tree.set(k,"state","Ошибка")
                    self.tree.set(k,"mode","Дважды нажмите для деталей")
                else:
                    out,method,b,a=data
                    self.outputs[k]=out
                    self.tree.item(k,values=(out.name,"Готово",method,
                        f"{b/1e6:.1f} → {a/1e6:.1f} ({100*(a/b-1):+.0f}%)"))
        self.root.after(80,self.poll)

    def close(self):
        if self.busy:
            if messagebox.askyesno("Закрыть","Остановить очередь и выйти?"):
                self.closing=True
                self.stop.set()
            return
        try:
            CONFIG.parent.mkdir(parents=True,exist_ok=True)
            c=self.custom
            CONFIG.write_text(json.dumps(dict(dark=self.dark,custom=[c.video,c.audio,c.profile])),encoding="utf8")
        except OSError:
            pass
        self.root.destroy()


if __name__=="__main__":
    import sys
    def launch():
        if os.name == "nt":
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Peshik.VideoConverter.Desktop")
        root = TkinterDnD.Tk() if TkinterDnD else tk.Tk()
        app = App(root)
        if "--self-test" in sys.argv:
            from engine import tool, run
            folder = Path.cwd()
            src = folder/"sample.mov"
            if not TkinterDnD:
                raise RuntimeError("Drag and drop unavailable")
            app.theme()
            run([tool("ffmpeg"),"-nostdin","-v","error","-f","lavfi","-i",
                 "testsrc2=size=320x240:rate=24","-t","2","-c:v","mpeg4",str(src)],app.stop,timeout=30)
            app.add([src])
            app.start()
            def check():
                if app.busy:
                    root.after(200,check)
                else:
                    (folder/"result.txt").write_text("OK" if app.outputs else str(app.errors),encoding="utf8")
                    root.destroy()
            check()
        root.mainloop()
    if "--self-test" in sys.argv:
        import traceback
        try:
            launch()
        except Exception:
            Path("result.txt").write_text(traceback.format_exc(),encoding="utf8")
            sys.exit(1)
    else:
        launch()
