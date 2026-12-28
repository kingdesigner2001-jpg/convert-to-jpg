# -*- coding: utf-8 -*-
"""Convert to JPG V3.0 - app cửa sổ kéo thả.

Kéo ảnh hoặc thư mục ảnh vào cửa sổ: app đổi sang JPEG và lưu vào thư mục
con "JPG" nằm trong thư mục chứa ảnh gốc. Ảnh gốc giữ nguyên.
Mặc định: chất lượng 90, phóng ảnh nhỏ lên 4K (cạnh dài 3840 px).
"""
import os
import sys
import queue
import threading
import subprocess
from pathlib import Path

from PIL import Image, ImageOps, ImageFilter

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIC_OK = True
except Exception:
    HEIC_OK = False

try:
    from PIL import features
    AVIF_OK = bool(features.check("avif"))
except Exception:
    AVIF_OK = False

APP_NAME = "Convert to JPG"
VERSION = "3.0"
OUT_DIR = "JPG"
UPSCALE_SIDE = 3840  # 4K
BASE_EXTS = {".png", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
if HEIC_OK:
    BASE_EXTS |= {".heic", ".heif"}
if AVIF_OK:
    BASE_EXTS.add(".avif")


# ---------------------------------------------------------------- xử lý ảnh
def to_rgb_white(img):
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")


def exts_for(upscale):
    exts = set(BASE_EXTS)
    if upscale:
        exts.add(".jpg")  # ảnh jpg nhỏ cũng được phóng lên 4K
    return exts


def collect(roots, recursive, exts):
    """Trả về [(file, thư mục gốc)]. Ảnh trong thư mục JPG đã xuất bị bỏ qua."""
    jobs, seen = [], set()
    for r in roots:
        r = Path(r)
        if r.is_file():
            if r.suffix.lower() in exts and r.parent.name != OUT_DIR:
                cand = [(r, r.parent)]
            else:
                cand = []
        elif r.is_dir():
            it = r.rglob("*") if recursive else r.iterdir()
            cand = []
            for f in sorted(it):
                if not f.is_file() or f.suffix.lower() not in exts:
                    continue
                if OUT_DIR in f.relative_to(r).parts:
                    continue
                cand.append((f, r))
        else:
            cand = []
        for f, base in cand:
            key = str(f.resolve()).lower()
            if key not in seen:
                seen.add(key)
                jobs.append((f, base))
    return jobs


def convert_one(f, base, quality, upscale):
    rel = f.parent.relative_to(base)
    out = base / OUT_DIR / rel / (f.stem + ".jpg")
    out.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(f) as im:
        img = to_rgb_white(im)
    if upscale and max(img.size) < UPSCALE_SIDE:
        r = UPSCALE_SIDE / max(img.size)
        img = img.resize((round(img.size[0] * r), round(img.size[1] * r)), Image.LANCZOS)
        img = img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
    n, k = out, 1
    while n.exists():  # không ghi đè
        n = out.with_name(f"{out.stem}_{k}.jpg")
        k += 1
    img.save(n, "JPEG", quality=quality, optimize=True,
             subsampling=0 if quality >= 90 else 2)
    return n, img.size


def run_jobs(roots, quality, upscale, recursive, emit):
    """emit(kind, data): 'start' n | 'ok' (i,n,src,dst,size) | 'err' (i,n,src,msg) | 'done' (ok,fail,outdirs)"""
    jobs = collect(roots, recursive, exts_for(upscale))
    emit("start", len(jobs))
    ok = fail = 0
    outdirs = []
    for i, (f, base) in enumerate(jobs, 1):
        try:
            dst, size = convert_one(f, base, quality, upscale)
            ok += 1
            d = base / OUT_DIR
            if d not in outdirs:
                outdirs.append(d)
            emit("ok", (i, len(jobs), f, dst, size))
        except Exception as e:
            fail += 1
            emit("err", (i, len(jobs), f, str(e)))
    emit("done", (ok, fail, outdirs))
    return ok, fail, outdirs


# ---------------------------------------------------------------- giao diện
def open_folder(p):
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception:
        pass


def build_gui(initial_paths):
    import tkinter as tk
    from tkinter import ttk, filedialog
    try:
        from tkinterdnd2 import TkinterDnD, DND_FILES
        root = TkinterDnD.Tk()
        dnd = True
    except Exception:
        root = tk.Tk()
        dnd = False

    BG, CARD, ACC, TXT, MUTED = "#F4F1EC", "#FFFFFF", "#8A6F4E", "#2B2620", "#8C857B"
    FONT = "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans"
    root.title(f"{APP_NAME} {VERSION}")
    root.geometry("620x560")
    root.minsize(520, 480)
    root.configure(bg=BG)
    try:
        root.iconbitmap(default=str(Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "app.ico"))
    except Exception:
        pass

    st = ttk.Style(root)
    try:
        st.theme_use("clam")
    except Exception:
        pass
    st.configure("TFrame", background=BG)
    st.configure("TLabel", background=BG, foreground=TXT, font=(FONT, 10))
    st.configure("TCheckbutton", background=BG, foreground=TXT, font=(FONT, 10))
    st.configure("Acc.Horizontal.TProgressbar", troughcolor="#E6E0D7", background=ACC,
                 bordercolor="#E6E0D7", lightcolor=ACC, darkcolor=ACC)
    st.configure("TButton", font=(FONT, 10), padding=(12, 5))

    q = queue.Queue()
    state = {"busy": False, "outdirs": [], "pending": []}

    v_quality = tk.IntVar(value=90)
    v_4k = tk.BooleanVar(value=True)
    v_rec = tk.BooleanVar(value=False)

    head = ttk.Frame(root)
    head.pack(fill="x", padx=20, pady=(16, 6))
    tk.Label(head, text="CONVERT TO JPG", bg=BG, fg=TXT, font=(FONT, 15, "bold")).pack(anchor="w")
    tk.Label(head, text="Ảnh gốc giữ nguyên, ảnh JPG lưu vào thư mục con \"JPG\" cạnh ảnh gốc.",
             bg=BG, fg=MUTED, font=(FONT, 9)).pack(anchor="w")

    drop = tk.Frame(root, bg=CARD, highlightthickness=2, highlightbackground="#D8CFC2", height=170)
    drop.pack(fill="x", padx=20, pady=8)
    drop.pack_propagate(False)
    l1 = tk.Label(drop, text="Kéo ảnh hoặc thư mục ảnh thả vào đây",
                  bg=CARD, fg=TXT, font=(FONT, 13, "bold"))
    l1.pack(expand=True, pady=(28, 0))
    l2 = tk.Label(drop, text="hoặc bấm để chọn ảnh  ·  PNG, JPG, WebP, BMP, TIFF, GIF"
                  + (", HEIC" if HEIC_OK else "") + (", AVIF" if AVIF_OK else ""),
                  bg=CARD, fg=MUTED, font=(FONT, 9))
    l2.pack(expand=True, pady=(0, 28))
    if not dnd:
        l1.config(text="Bấm để chọn ảnh (kéo thả chưa bật)")

    opts = ttk.Frame(root)
    opts.pack(fill="x", padx=20, pady=(4, 4))
    ttk.Label(opts, text="Chất lượng").pack(side="left")
    sp = tk.Spinbox(opts, from_=1, to=100, width=4, textvariable=v_quality, font=(FONT, 10),
                    relief="solid", bd=1)
    sp.pack(side="left", padx=(6, 18))
    ttk.Checkbutton(opts, text="Phóng ảnh nhỏ lên 4K", variable=v_4k).pack(side="left", padx=(0, 18))
    ttk.Checkbutton(opts, text="Quét cả thư mục con", variable=v_rec).pack(side="left")

    pf = ttk.Frame(root)
    pf.pack(fill="x", padx=20, pady=(8, 2))
    pb = ttk.Progressbar(pf, style="Acc.Horizontal.TProgressbar", mode="determinate")
    pb.pack(fill="x")
    v_stat = tk.StringVar(value="Sẵn sàng.")
    ttk.Label(root, textvariable=v_stat).pack(anchor="w", padx=20, pady=(2, 4))

    lf = tk.Frame(root, bg=BG)
    lf.pack(fill="both", expand=True, padx=20, pady=(0, 6))
    log = tk.Text(lf, height=8, bg=CARD, fg=TXT, font=("Consolas" if FONT == "Segoe UI" else "DejaVu Sans Mono", 9),
                  relief="solid", bd=1, highlightthickness=0, wrap="none", state="disabled")
    sb = ttk.Scrollbar(lf, command=log.yview)
    log.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    log.pack(side="left", fill="both", expand=True)
    log.tag_configure("err", foreground="#B3261E")
    log.tag_configure("ok", foreground="#2E6B3A")

    bf = ttk.Frame(root)
    bf.pack(fill="x", padx=20, pady=(2, 14))
    b_open = ttk.Button(bf, text="Mở thư mục JPG", state="disabled",
                        command=lambda: [open_folder(d) for d in state["outdirs"][:3]])
    b_open.pack(side="right")

    def write(line, tag=None):
        log.configure(state="normal")
        log.insert("end", line + "\n", tag)
        log.see("end")
        log.configure(state="disabled")

    def get_quality():
        try:
            return max(1, min(100, int(v_quality.get())))
        except Exception:
            return 90

    def start(paths):
        paths = [Path(p) for p in paths if str(p).strip()]
        if not paths:
            return
        if state["busy"]:
            state["pending"].extend(paths)
            write(f"Đã xếp hàng {len(paths)} mục, chạy sau đợt hiện tại.")
            return
        state["busy"] = True
        b_open.configure(state="disabled")
        drop.configure(highlightbackground=ACC)
        args = (paths, get_quality(), bool(v_4k.get()), bool(v_rec.get()))
        threading.Thread(target=run_jobs, args=args + (lambda k, d: q.put((k, d)),),
                         daemon=True).start()

    def poll():
        try:
            while True:
                k, d = q.get_nowait()
                if k == "start":
                    pb.configure(maximum=max(1, d), value=0)
                    if d == 0:
                        v_stat.set("Không tìm thấy ảnh nào để chuyển.")
                    else:
                        v_stat.set(f"Đang chuyển 0/{d} ảnh...")
                        write(f"— Bắt đầu {d} ảnh —")
                elif k == "ok":
                    i, n, src, dst, size = d
                    pb.configure(value=i)
                    v_stat.set(f"Đang chuyển {i}/{n} ảnh...")
                    write(f"[{i}/{n}] {src.name}  →  {dst.parent.name}/{dst.name}  {size[0]}×{size[1]}", "ok")
                elif k == "err":
                    i, n, src, msg = d
                    pb.configure(value=i)
                    write(f"[{i}/{n}] LỖI {src.name}: {msg}", "err")
                elif k == "done":
                    ok, fail, outdirs = d
                    for o in outdirs:
                        if o not in state["outdirs"]:
                            state["outdirs"].insert(0, o)
                    if ok or fail:
                        v_stat.set(f"Xong: {ok} ảnh" + (f", lỗi {fail}" if fail else "") + ". Ảnh gốc giữ nguyên.")
                        write(f"— Xong: {ok} ảnh, lỗi {fail} —")
                    if state["outdirs"]:
                        b_open.configure(state="normal")
                    drop.configure(highlightbackground="#D8CFC2")
                    state["busy"] = False
                    if state["pending"]:
                        nxt, state["pending"] = state["pending"], []
                        start(nxt)
        except queue.Empty:
            pass
        root.after(80, poll)

    def pick(_e=None):
        if state["busy"]:
            return
        pat = " ".join("*" + e for e in sorted(exts_for(True)))
        fs = filedialog.askopenfilenames(title="Chọn ảnh", filetypes=[("Ảnh", pat), ("Tất cả", "*.*")])
        if fs:
            start(root.tk.splitlist(fs) if isinstance(fs, str) else fs)

    for w in (drop, l1, l2):
        w.bind("<Button-1>", pick)
        w.configure(cursor="hand2")

    if dnd:
        def on_drop(e):
            start(root.tk.splitlist(e.data))
            return e.action

        def on_enter(e):
            drop.configure(highlightbackground=ACC)
            return e.action

        def on_leave(e):
            if not state["busy"]:
                drop.configure(highlightbackground="#D8CFC2")
            return e.action
        for w in (drop, l1, l2, root):
            w.drop_target_register(DND_FILES)
            w.dnd_bind("<<Drop>>", on_drop)
            w.dnd_bind("<<DropEnter>>", on_enter)
            w.dnd_bind("<<DropLeave>>", on_leave)

    root.after(80, poll)
    if initial_paths:
        root.after(300, lambda: start(initial_paths))
    root._cj = {"start": start, "state": state, "v_stat": v_stat, "log": log}  # để kiểm thử
    return root


def selftest(folder):
    """Chạy kiểm thử không cần cửa sổ: ConvertToJPG.exe --selftest <thư mục>."""
    folder = Path(folder)
    lines = [f"HEIC={HEIC_OK} AVIF={AVIF_OK}"]
    try:
        from tkinterdnd2 import TkinterDnD, DND_FILES
        r = TkinterDnD.Tk()
        r.drop_target_register(DND_FILES)
        r.update()
        r.destroy()
        lines.append("DND=OK")
    except Exception as e:
        lines.append(f"DND=FAIL {e}")
    run_jobs([folder], 90, True, True,
             lambda k, d: lines.append(f"{k} {d if k != 'ok' else (d[2].name, str(d[3]), d[4])}"))
    (folder / "selftest.txt").write_text("\n".join(lines), encoding="utf-8")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2])
        return
    root = build_gui(sys.argv[1:])
    root.mainloop()


if __name__ == "__main__":
    main()
