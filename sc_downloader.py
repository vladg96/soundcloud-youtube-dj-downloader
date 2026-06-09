#!/usr/bin/env python3
"""
SC Downloader — find SoundCloud tracks, stream-preview them instantly (scrub anywhere),
download them, and send them to rekordbox.

Legit use only: your own uploads, download-enabled tracks, or audio you hold rights to.
Engine: yt-dlp + ffmpeg.  Player: mpv (streams, seek-able).  BPM: bpm-tools.
"""

import os
import json
import time
import socket
import shutil
import tempfile
import threading
import subprocess
import urllib.parse
import xml.etree.ElementTree as ET
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

BREW_BIN = "/opt/homebrew/bin"
if BREW_BIN not in os.environ.get("PATH", ""):
    os.environ["PATH"] = BREW_BIN + os.pathsep + os.environ.get("PATH", "")

DEFAULT_OUTDIR = os.path.expanduser("~/Music/SoundCloud")
RB_XML = os.path.expanduser("~/Music/SoundCloud/rekordbox.xml")
SEARCH_N = 25
BPM_WINDOW = 120  # analyse only the first N seconds for BPM (fast even on long mixes)

QUALITIES = {
    "Best quality": [],
    "MP3 · 320k": ["-x", "--audio-format", "mp3", "--audio-quality", "320K"],
    "MP3 · 128k (smaller)": ["-x", "--audio-format", "mp3", "--audio-quality", "128K"],
}
KIND = {"mp3": "MP3 File", "wav": "WAV File", "flac": "FLAC File", "m4a": "M4A File",
        "aac": "AAC File", "opus": "OPUS File", "aiff": "AIFF File", "ogg": "OGG File"}


def find_exe(name):
    return shutil.which(name) or os.path.join(BREW_BIN, name)


def fmt_time(secs):
    try:
        secs = int(float(secs))
    except (TypeError, ValueError):
        return "0:00"
    return f"{secs // 60}:{secs % 60:02d}"


class Mpv:
    """Minimal mpv wrapper: streams a URL, supports pause/seek via the JSON IPC socket."""
    def __init__(self):
        self.sock_path = os.path.join(tempfile.gettempdir(), f"scdl-mpv-{os.getpid()}.sock")
        self.proc = None
        self.conn = None

    def start(self):
        if self.proc:
            return
        try:
            os.unlink(self.sock_path)
        except OSError:
            pass
        try:
            self.proc = subprocess.Popen(
                [find_exe("mpv"), "--idle=yes", "--no-video", "--no-terminal", "--really-quiet",
                 "--force-window=no", "--cache=yes", "--input-ipc-server=" + self.sock_path],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            return
        for _ in range(80):
            if os.path.exists(self.sock_path):
                try:
                    self.conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    self.conn.connect(self.sock_path)
                    return
                except OSError:
                    pass
            time.sleep(0.05)

    def _cmd(self, args):
        if not self.conn:
            return
        try:
            self.conn.sendall((json.dumps({"command": args}) + "\n").encode())
        except OSError:
            pass

    def play(self, url):
        self._cmd(["loadfile", url, "replace"])
        self._cmd(["set_property", "pause", False])

    def pause(self, flag):
        self._cmd(["set_property", "pause", bool(flag)])

    def seek(self, pos):
        self._cmd(["seek", float(pos), "absolute"])

    def stop(self):
        self._cmd(["stop"])

    def quit(self):
        self._cmd(["quit"])
        try:
            if self.conn:
                self.conn.close()
        except OSError:
            pass
        if self.proc:
            try:
                self.proc.terminate()
            except Exception:
                pass


def probe(path):
    info = {"title": None, "artist": None, "duration": None, "kbps": None, "sr": None, "codec": None}
    try:
        out = subprocess.check_output([
            find_exe("ffprobe"), "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=codec_name,bit_rate,sample_rate",
            "-show_entries", "format=bit_rate,duration:format_tags=title,artist",
            "-of", "json", path], text=True)
        data = json.loads(out)
        st = (data.get("streams") or [{}])[0]
        fmt = data.get("format", {})
        tags = fmt.get("tags", {})
        info["title"] = tags.get("title") or tags.get("TITLE")
        info["artist"] = tags.get("artist") or tags.get("ARTIST")
        info["duration"] = fmt.get("duration")
        info["codec"] = st.get("codec_name")
        br = st.get("bit_rate") or fmt.get("bit_rate")
        if br:
            info["kbps"] = round(int(br) / 1000)
        if st.get("sample_rate"):
            info["sr"] = int(st["sample_rate"])
    except Exception:
        pass
    if not info["title"]:
        info["title"] = os.path.splitext(os.path.basename(path))[0]
    return info


class App:
    def __init__(self, root):
        self.root = root
        self.results = {}
        self.downloaded = []
        self.seq = 0

        self.mpv = Mpv()
        threading.Thread(target=self.mpv.start, daemon=True).start()

        # player state
        self.stream_ready = False
        self.duration = 0.0
        self.state = "stopped"      # stopped | playing | paused
        self.play_offset = 0.0
        self.play_wall = 0.0
        self.pos = 0.0
        self.user_seeking = False

        root.title("SC Downloader")
        root.geometry("860x720")
        root.minsize(720, 600)
        try:
            ttk.Style().theme_use("aqua")
        except tk.TclError:
            pass

        outer = ttk.Frame(root, padding=14)
        outer.pack(fill="both", expand=True)

        hdr = ttk.Frame(outer); hdr.pack(fill="x")
        ttk.Label(hdr, text="Find a track", font=("", 15, "bold")).pack(side="left")
        ttk.Label(hdr, text="     Source:").pack(side="left")
        self.source_var = tk.StringVar(value="SoundCloud")
        for s in ("SoundCloud", "YouTube"):
            ttk.Radiobutton(hdr, text=s, value=s, variable=self.source_var,
                            command=self._source_changed).pack(side="left", padx=2)
        srow = ttk.Frame(outer); srow.pack(fill="x", pady=(6, 2))
        self.search_var = tk.StringVar()
        se = ttk.Entry(srow, textvariable=self.search_var, font=("", 13))
        se.pack(side="left", fill="x", expand=True, ipady=4); se.focus()
        se.bind("<Return>", lambda e: self.search())
        ttk.Button(srow, text="Search", command=self.search).pack(side="left", padx=(8, 0))

        prow = ttk.Frame(outer); prow.pack(fill="x")
        ttk.Label(prow, text="or paste a link:", foreground="#888").pack(side="left")
        self.url_var = tk.StringVar()
        pe = ttk.Entry(prow, textvariable=self.url_var)
        pe.pack(side="left", fill="x", expand=True, padx=6)
        pe.bind("<Return>", lambda e: self.load_url(self.url_var.get().strip()))
        ttk.Button(prow, text="Open", command=lambda: self.load_url(self.url_var.get().strip())).pack(side="left")

        lst = ttk.Frame(outer); lst.pack(fill="both", expand=True, pady=(10, 8))
        cols = ("title", "artist", "len", "bpm")
        self.tree = ttk.Treeview(lst, columns=cols, show="headings", selectmode="browse")
        for c, txt, w, anc in (("title", "Track", 380, "w"), ("artist", "Artist", 200, "w"),
                               ("len", "Length", 70, "center"), ("bpm", "BPM", 70, "center")):
            self.tree.heading(c, text=txt); self.tree.column(c, width=w, anchor=anc)
        self.tree.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(lst, command=self.tree.yview); sb.pack(side="right", fill="y")
        self.tree["yscrollcommand"] = sb.set
        self.tree.bind("<Double-1>", lambda e: self.play_selected())

        pf = ttk.LabelFrame(outer, text="Player", padding=10)
        pf.pack(fill="x")
        prow1 = ttk.Frame(pf); prow1.pack(fill="x")
        self.play_btn = ttk.Button(prow1, text="▶", width=4, command=self.toggle_play)
        self.play_btn.pack(side="left")
        self.now_lbl = ttk.Label(prow1, text="Double-click a track to play", foreground="#555")
        self.now_lbl.pack(side="left", padx=10)
        prow2 = ttk.Frame(pf); prow2.pack(fill="x", pady=(8, 0))
        self.time_cur = ttk.Label(prow2, text="0:00", width=6); self.time_cur.pack(side="left")
        self.seek_var = tk.DoubleVar(value=0)
        self.seek = ttk.Scale(prow2, from_=0, to=100, orient="horizontal",
                              variable=self.seek_var, command=self._on_scale_move)
        self.seek.pack(side="left", fill="x", expand=True, padx=8)
        self.seek.bind("<ButtonPress-1>", lambda e: setattr(self, "user_seeking", True))
        self.seek.bind("<ButtonRelease-1>", self._on_scale_release)
        self.time_tot = ttk.Label(prow2, text="0:00", width=6); self.time_tot.pack(side="left")

        act = ttk.Frame(outer); act.pack(fill="x", pady=(12, 0))
        ttk.Label(act, text="Quality:").pack(side="left")
        self.quality_var = tk.StringVar(value="Best quality")
        ttk.Combobox(act, textvariable=self.quality_var, values=list(QUALITIES.keys()),
                     state="readonly", width=18).pack(side="left", padx=(4, 12))
        self.yt_aiff_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(act, text="YouTube → AIFF (CDJ-ready)", variable=self.yt_aiff_var).pack(side="left", padx=(0, 12))
        ttk.Button(act, text="⬇  Save to library", command=self.save_selected).pack(side="left")
        self.sim_btn = ttk.Button(act, text="Find similar", command=self.find_similar)
        self.sim_btn.pack(side="left", padx=8)
        self.rb_btn = ttk.Button(act, text="Send to rekordbox", command=self.add_to_rekordbox, state="disabled")
        self.rb_btn.pack(side="left")

        fr = ttk.Frame(outer); fr.pack(fill="x", pady=(8, 0))
        self.folder_lbl = ttk.Label(fr, text=f"Saving to: {DEFAULT_OUTDIR}", foreground="#888")
        self.folder_lbl.pack(side="left")
        ttk.Button(fr, text="Change…", command=self.change_folder).pack(side="left", padx=8)
        ttk.Button(fr, text="Open folder", command=self.open_folder).pack(side="left")

        cv = ttk.Frame(outer); cv.pack(fill="x", pady=(6, 0))
        ttk.Label(cv, text="Convert files to:").pack(side="left")
        self.convert_var = tk.StringVar(value="AIFF (CDJ-friendly)")
        ttk.Combobox(cv, textvariable=self.convert_var, state="readonly", width=20,
                     values=["AIFF (CDJ-friendly)", "WAV", "FLAC", "ALAC (Apple Lossless)"]).pack(side="left", padx=(4, 8))
        ttk.Button(cv, text="Choose files & convert…", command=self.convert_files).pack(side="left")
        ttk.Label(cv, text="(format compatibility for rekordbox/CDJ — not higher quality)",
                  foreground="#888").pack(side="left", padx=8)

        srow2 = ttk.Frame(outer); srow2.pack(fill="x", pady=(10, 0))
        self.status = tk.StringVar(value="Search for a track to get started.")
        ttk.Label(srow2, textvariable=self.status).pack(side="left")
        self.prog = ttk.Progressbar(srow2, mode="indeterminate", length=140)
        self.prog.pack(side="right")

        self.outdir = DEFAULT_OUTDIR
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(150, self._tick)

    # ---------- helpers ----------
    def busy(self, on, msg=None):
        self.prog.start(12) if on else self.prog.stop()
        if msg:
            self.status.set(msg)

    def selected(self):
        iid = self.tree.focus()
        return self.results.get(iid), iid

    def _source_changed(self):
        yt = self.source_var.get() == "YouTube"
        self.sim_btn.config(state="disabled" if yt else "normal")
        self.status.set("YouTube selected — search, preview and download work; "
                        "‘Find similar’ is SoundCloud-only." if yt
                        else "SoundCloud selected.")

    def change_folder(self):
        d = filedialog.askdirectory(initialdir=self.outdir)
        if d:
            self.outdir = d; self.folder_lbl.config(text=f"Saving to: {d}")

    def open_folder(self):
        os.makedirs(self.outdir, exist_ok=True); subprocess.Popen(["open", self.outdir])

    # ---------- search ----------
    def search(self):
        q = self.search_var.get().strip()
        if not q:
            return
        self.busy(True, f"Searching for “{q}”…")

        prefix = "scsearch" if self.source_var.get() == "SoundCloud" else "ytsearch"

        def work():
            entries = []
            try:
                out = subprocess.check_output(
                    [find_exe("yt-dlp"), "--flat-playlist", "-J", f"{prefix}{SEARCH_N}:{q}"],
                    stderr=subprocess.DEVNULL, text=True)
                entries = (json.loads(out).get("entries") or [])
            except Exception:
                pass
            self.root.after(0, lambda: self._fill(entries, f"{len(entries)} result(s) for “{q}”."))

        threading.Thread(target=work, daemon=True).start()

    def load_url(self, url):
        if not url:
            return
        if not any(d in url for d in ("soundcloud.com", "youtube.com", "youtu.be")):
            messagebox.showinfo("Link", "Please paste a SoundCloud or YouTube link."); return
        self.busy(True, "Loading link…")

        def work():
            e = {}
            try:
                d = json.loads(subprocess.check_output(
                    [find_exe("yt-dlp"), "--no-playlist", "-J", url],
                    stderr=subprocess.DEVNULL, text=True))
                e = {"title": d.get("title"), "uploader": d.get("uploader"),
                     "duration": d.get("duration"), "url": d.get("webpage_url") or url}
            except Exception:
                pass
            self.root.after(0, lambda: self._fill([e] if e else [], "Loaded link." if e else "Couldn't read that link."))

        threading.Thread(target=work, daemon=True).start()

    def _fill(self, entries, msg):
        self.busy(False, msg)
        self.tree.delete(*self.tree.get_children())
        self.results.clear()
        for e in entries:
            url = e.get("url") or e.get("webpage_url")
            if not url:
                continue
            iid = self.tree.insert("", "end", values=(
                e.get("title", "?"), e.get("uploader", ""), fmt_time(e.get("duration")), ""))
            src = "YouTube" if ("youtube.com" in url or "youtu.be" in url) else "SoundCloud"
            self.results[iid] = {"url": url, "title": e.get("title", "?"), "source": src,
                                 "uploader": e.get("uploader", ""), "duration": e.get("duration")}
        if self.results:
            first = next(iter(self.results))
            self.tree.selection_set(first); self.tree.focus(first)

    # ---------- streaming preview ----------
    def play_selected(self):
        info, iid = self.selected()
        if not info:
            return
        self.seq += 1
        seq = self.seq
        self._stop_audio()
        self.stream_ready = False
        self.now_lbl.config(text=f"Loading: {info['title']}", foreground="#555")
        self.busy(True, "Buffering…")

        def work():
            try:
                stream = subprocess.check_output(
                    [find_exe("yt-dlp"), "-f", "bestaudio/best", "-S", "abr", "-g",
                     "--no-playlist", info["url"]],
                    stderr=subprocess.DEVNULL, text=True).splitlines()[0].strip()
            except Exception:
                self.root.after(0, lambda: self.busy(False, "Couldn't load that track."))
                return
            dur = info.get("duration")
            if not dur:
                try:
                    dur = float(subprocess.check_output(
                        [find_exe("yt-dlp"), "--no-playlist", "--print", "duration", info["url"]],
                        stderr=subprocess.DEVNULL, text=True).strip())
                except Exception:
                    dur = 0
            if seq != self.seq:
                return
            self.root.after(0, lambda: self._start_stream(seq, info["title"], float(dur or 0), stream))
            # BPM in the background — only the first BPM_WINDOW seconds, so it's fast even on long mixes
            bpm = self._bpm_from_stream(stream)
            if bpm and seq == self.seq:
                self.root.after(0, lambda: self._set_bpm(iid, bpm))

        threading.Thread(target=work, daemon=True).start()

    def _start_stream(self, seq, title, dur, stream):
        if seq != self.seq:
            return
        self.busy(False, "Playing.")
        self.duration = max(dur, 0.1)
        self.seek.config(to=self.duration if dur else 100)
        self.time_tot.config(text=fmt_time(dur) if dur else "—")
        self.now_lbl.config(text=f"♪ {title}", foreground="#000")
        self.stream_ready = True
        self.mpv.play(stream)
        self.play_offset = 0.0
        self.play_wall = time.time()
        self.state = "playing"
        self.play_btn.config(text="⏸")

    def _set_bpm(self, iid, bpm):
        if iid in self.results:
            vals = list(self.tree.item(iid, "values")); vals[3] = bpm
            self.tree.item(iid, values=vals)
        if self.now_lbl.cget("text").startswith("♪") and "BPM" not in self.now_lbl.cget("text"):
            self.now_lbl.config(text=self.now_lbl.cget("text") + f"   ·   {bpm} BPM")

    def toggle_play(self):
        if not self.stream_ready:
            self.play_selected(); return
        if self.state == "playing":
            self.pos = self._cur()
            self.mpv.pause(True); self.state = "paused"; self.play_btn.config(text="▶")
        elif self.state == "paused":
            self.mpv.pause(False)
            self.play_offset = self.pos; self.play_wall = time.time()
            self.state = "playing"; self.play_btn.config(text="⏸")

    def _cur(self):
        if self.state == "playing":
            return min(self.duration, self.play_offset + (time.time() - self.play_wall))
        return self.pos

    def _on_scale_move(self, _val):
        if self.user_seeking:
            self.time_cur.config(text=fmt_time(self.seek_var.get()))

    def _on_scale_release(self, _evt):
        if not self.stream_ready:
            self.user_seeking = False; return
        target = float(self.seek_var.get())
        self.mpv.seek(target)
        self.pos = target
        if self.state != "paused":
            self.play_offset = target; self.play_wall = time.time(); self.state = "playing"
        self.user_seeking = False

    def _stop_audio(self):
        self.mpv.stop()
        self.state = "stopped"; self.pos = 0.0
        self.seek_var.set(0); self.time_cur.config(text="0:00"); self.play_btn.config(text="▶")

    def _tick(self):
        if self.state == "playing" and not self.user_seeking:
            p = self._cur()
            self.seek_var.set(p)
            self.time_cur.config(text=fmt_time(p))
            if self.duration and p >= self.duration:
                self._stop_audio()
        self.root.after(200, self._tick)

    # ---------- BPM ----------
    def _bpm_from_stream(self, stream):
        try:
            ff = subprocess.Popen([find_exe("ffmpeg"), "-v", "0", "-t", str(BPM_WINDOW), "-i", stream,
                                   "-ac", "1", "-ar", "44100", "-f", "f32le", "-"],
                                  stdout=subprocess.PIPE)
            out = subprocess.check_output([find_exe("bpm"), "-m", "70", "-x", "180"], stdin=ff.stdout)
            ff.wait()
            return round(float(out.strip()), 1)
        except Exception:
            return None

    def _bpm_from_file(self, path):
        try:
            ff = subprocess.Popen([find_exe("ffmpeg"), "-v", "0", "-i", path,
                                   "-ac", "1", "-ar", "44100", "-f", "f32le", "-"],
                                  stdout=subprocess.PIPE)
            out = subprocess.check_output([find_exe("bpm"), "-m", "70", "-x", "180"], stdin=ff.stdout)
            ff.wait()
            return round(float(out.strip()), 1)
        except Exception:
            return None

    # ---------- save to library ----------
    def save_selected(self):
        info, iid = self.selected()
        if not info:
            messagebox.showinfo("Save", "Pick a track from the list first."); return
        os.makedirs(self.outdir, exist_ok=True)
        self.busy(True, f"Saving “{info['title']}”…")
        extra = QUALITIES[self.quality_var.get()]
        tmpl = os.path.join(self.outdir, "%(uploader)s - %(title)s.%(ext)s")
        paths_file = tempfile.NamedTemporaryFile(delete=False, suffix=".txt").name
        cmd = [find_exe("yt-dlp"), "-f", "bestaudio/best", "-S", "abr",
               "--add-metadata", "--embed-thumbnail",
               "--no-playlist", "--print-to-file", "after_move:filepath", paths_file,
               "-o", tmpl] + extra + [info["url"]]

        def work():
            ok = False
            try:
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                ok = True
            except Exception:
                pass
            saved = []
            try:
                with open(paths_file) as fh:
                    saved = [ln.strip() for ln in fh if ln.strip()]
                os.unlink(paths_file)
            except OSError:
                pass
            # YouTube best-audio is opus/webm (CDJs can't read it) → convert those to AIFF
            final = []
            for p in saved:
                ext = os.path.splitext(p)[1].lower().lstrip(".")
                if (self.yt_aiff_var.get() and info.get("source") == "YouTube"
                        and ext in ("opus", "webm", "ogg")):
                    aiff = os.path.splitext(p)[0] + ".aiff"
                    try:
                        subprocess.run([find_exe("ffmpeg"), "-y", "-i", p, "-map", "0:a",
                                        "-map_metadata", "0", "-ar", "44100", "-c:a", "pcm_s16be", aiff],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                        os.remove(p); p = aiff
                    except Exception:
                        pass
                final.append(p)
            qual = ""
            for p in final:
                m = probe(p)
                self.downloaded.append({"path": p, "title": m["title"], "artist": m["artist"],
                                        "duration": m["duration"], "kbps": m["kbps"], "sr": m["sr"],
                                        "codec": m["codec"], "bpm": self._bpm_from_file(p)})
                if m["codec"]:
                    qual = m["codec"] + (f" {m['kbps']}k" if m["kbps"] else "")
            self.root.after(0, lambda: self._saved(ok, final, qual))

        threading.Thread(target=work, daemon=True).start()

    def _saved(self, ok, saved, qual=""):
        if ok and saved:
            self.busy(False, f"Saved {len(saved)} file(s) ✅" + (f"  ·  {qual}" if qual else ""))
        else:
            self.busy(False, "Save failed.")
        if self.downloaded:
            self.rb_btn.config(state="normal")

    # ---------- convert ----------
    CONVERT = {
        "AIFF (CDJ-friendly)": (".aiff", ["-c:a", "pcm_s16be"]),
        "WAV": (".wav", ["-c:a", "pcm_s16le"]),
        "FLAC": (".flac", ["-c:a", "flac"]),
        "ALAC (Apple Lossless)": (".m4a", ["-c:a", "alac"]),
    }

    def convert_files(self):
        files = filedialog.askopenfilenames(
            title="Choose audio files to convert", initialdir=self.outdir,
            filetypes=[("Audio", "*.mp3 *.m4a *.aac *.opus *.ogg *.webm *.wav *.flac *.aiff *.aif *.wma"),
                       ("All files", "*.*")])
        if not files:
            return
        target = self.convert_var.get()
        ext, codec = self.CONVERT[target]
        self.busy(True, f"Converting {len(files)} file(s) to {target}…")

        def work():
            ok = 0
            for src in files:
                base = os.path.splitext(src)[0]
                outp = base + ext
                if os.path.abspath(outp) == os.path.abspath(src):
                    outp = base + " (converted)" + ext
                try:
                    subprocess.run(
                        [find_exe("ffmpeg"), "-y", "-i", src, "-map", "0:a", "-map_metadata", "0",
                         "-ar", "44100"] + codec + [outp],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                    ok += 1
                except Exception:
                    pass
            self.root.after(0, lambda: self.busy(False, f"Converted {ok}/{len(files)} to {target} ✅"))

        threading.Thread(target=work, daemon=True).start()

    # ---------- find similar ----------
    def find_similar(self):
        if self.source_var.get() != "SoundCloud":
            messagebox.showinfo("Similar", "Find similar works for SoundCloud tracks only."); return
        info, iid = self.selected()
        if not info:
            messagebox.showinfo("Similar", "Pick a track first."); return
        self.busy(True, "Finding similar tracks…")

        def work():
            entries = []
            try:
                perma = subprocess.check_output(
                    [find_exe("yt-dlp"), "--no-playlist", "--print", "webpage_url", info["url"]],
                    stderr=subprocess.DEVNULL, text=True).splitlines()[0].strip()
                out = subprocess.check_output(
                    [find_exe("yt-dlp"), "--flat-playlist", "--playlist-end", "30", "-J",
                     perma.rstrip("/") + "/recommended"], stderr=subprocess.DEVNULL, text=True)
                entries = (json.loads(out).get("entries") or [])
            except Exception:
                pass
            self.root.after(0, lambda: self._fill(
                entries, f"{len(entries)} similar track(s)." if entries else "No similar tracks found."))

        threading.Thread(target=work, daemon=True).start()

    # ---------- rekordbox ----------
    def add_to_rekordbox(self):
        if not self.downloaded:
            return
        os.makedirs(os.path.dirname(RB_XML), exist_ok=True)
        try:
            root = ET.parse(RB_XML).getroot() if os.path.exists(RB_XML) else self._rb_skeleton()
        except ET.ParseError:
            root = self._rb_skeleton()
        col = root.find("COLLECTION")
        rootnode = root.find("PLAYLISTS/NODE")
        sc = next((n for n in rootnode.findall("NODE") if n.get("Name") == "SC Downloader"), None)
        if sc is None:
            sc = ET.SubElement(rootnode, "NODE", {"Name": "SC Downloader", "Type": "1", "KeyType": "0", "Entries": "0"})
        seen = {t.get("Location") for t in col.findall("TRACK")}
        ids = [int(t.get("TrackID")) for t in col.findall("TRACK") if t.get("TrackID", "").isdigit()]
        nid = (max(ids) + 1) if ids else 1
        added = 0
        for d in self.downloaded:
            loc = "file://localhost" + urllib.parse.quote(os.path.abspath(d["path"]))
            if loc in seen:
                continue
            ext = os.path.splitext(d["path"])[1].lower().lstrip(".")
            a = {"TrackID": str(nid), "Name": d["title"] or "", "Artist": d["artist"] or "",
                 "Kind": KIND.get(ext, ext.upper() + " File"), "Location": loc}
            if d.get("duration"): a["TotalTime"] = str(int(float(d["duration"])))
            if d.get("bpm"): a["AverageBpm"] = f"{d['bpm']:.2f}"
            if d.get("sr"): a["SampleRate"] = str(d["sr"])
            if d.get("kbps"): a["BitRate"] = str(d["kbps"])
            ET.SubElement(col, "TRACK", a)
            ET.SubElement(sc, "TRACK", {"Key": str(nid)})
            seen.add(loc); nid += 1; added += 1
        col.set("Entries", str(len(col.findall("TRACK"))))
        sc.set("Entries", str(len(sc.findall("TRACK"))))
        rootnode.set("Count", str(len(rootnode.findall("NODE"))))
        ET.indent(ET.ElementTree(root))
        ET.ElementTree(root).write(RB_XML, encoding="UTF-8", xml_declaration=True)
        msg = (f"Added {added} track(s) to your rekordbox bridge.\n\n"
               "First time only — in rekordbox 7:\n"
               "• Preferences ▸ View ▸ Layout → tick ‘rekordbox xml’\n"
               f"• Preferences ▸ Advanced ▸ Database ▸ rekordbox xml → set it to:\n  {RB_XML}\n\n"
               "Then open ‘rekordbox xml ▸ SC Downloader’ in the tree and drag the tracks "
               "into your Collection. BPM comes with them.\n\nOpen rekordbox now?")
        if messagebox.askyesno("Sent to rekordbox", msg):
            subprocess.Popen(["open", "-a", "rekordbox"])

    def _rb_skeleton(self):
        root = ET.Element("DJ_PLAYLISTS", {"Version": "1.0.0"})
        ET.SubElement(root, "PRODUCT", {"Name": "rekordbox", "Version": "7.0.0", "Company": "AlphaTheta"})
        ET.SubElement(root, "COLLECTION", {"Entries": "0"})
        pl = ET.SubElement(root, "PLAYLISTS")
        ET.SubElement(pl, "NODE", {"Type": "0", "Name": "ROOT", "Count": "0"})
        return root

    def on_close(self):
        try:
            self.mpv.quit()
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
