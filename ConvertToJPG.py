# -*- coding: utf-8 -*-
"""XPRESS Convert - app cửa sổ kéo thả của XPRESS DESIGN (trước đây: Convert to JPG).

Kéo ảnh hoặc thư mục ảnh vào cửa sổ: app đổi sang JPEG và lưu vào thư mục
con "JPG" nằm trong thư mục chứa ảnh gốc. Ảnh gốc giữ nguyên.
Mặc định: chất lượng 90, phóng ảnh nhỏ lên 4K (cạnh dài 3840 px) bằng AI
Real-ESRGAN (realesr-general-x4v3, độ khử nhiễu 0.5) để thêm chi tiết; chạy
GPU qua DirectML nếu có, không thì CPU; lỗi AI thì tự về cách cũ (Lanczos).
"""
import time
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

APP_NAME = "XPRESS Convert"
COMPANY = "XPRESS DESIGN"
VERSION = "3.9"
REPO = "kingdesigner2001-jpg/convert-to-jpg"
OUT_DIR = "JPG"
PDF_OUT_DIR = "PNG"  # PDF -> PNG nét trắng
PDF_MAX_SIDE = 8000
PDF_IMG_DIR = "ANH PDF"  # PDF -> tách ảnh có sẵn
PDF_SPLIT_DIR = "TRANG PDF"  # PDF -> mỗi trang một file PDF
PDF_JPG_DIR = "TRANG JPG"  # PDF -> mỗi trang một ảnh JPG
PDF_MIN_IMG = 64  # bỏ ảnh nhỏ hơn (biểu tượng, logo nhỏ)
UPSCALE_SIDE = 3840  # 4K
BASE_EXTS = {".png", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
if HEIC_OK:
    BASE_EXTS |= {".heic", ".heif"}
if AVIF_OK:
    BASE_EXTS.add(".avif")


# ---------------------------------------------------------------- AI phóng ảnh
MODEL_FILE = "realesr-general-x4v3-dn05.onnx"
TILE, PAD = 256, 16


def _res_dir():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent))


class AIUpscaler:
    """Real-ESRGAN x4 qua onnxruntime. Thử GPU (DirectML) trước, rồi CPU."""

    def __init__(self):
        self.sess = None
        self.device = None
        self.error = None

    def load(self):
        if self.sess is not None or self.error:
            return self.sess is not None
        try:
            import numpy  # noqa: F401  (onnxruntime cần)
            import onnxruntime as ort
            mp = None
            for c in (_res_dir() / "models" / MODEL_FILE, _res_dir() / MODEL_FILE):
                if c.exists():
                    mp = str(c)
                    break
            if not mp:
                raise FileNotFoundError("không thấy file model AI")
            self.mp = mp
            avail = ort.get_available_providers()
            tries = []
            if "DmlExecutionProvider" in avail and not os.environ.get("CJ_FORCE_CPU"):
                tries.append(("GPU", ["DmlExecutionProvider", "CPUExecutionProvider"]))
            tries.append(("CPU", ["CPUExecutionProvider"]))
            best, last = None, None
            for dev, prov in tries:  # thử cả GPU và CPU, giữ cái nhanh hơn
                try:
                    so = ort.SessionOptions()
                    so.log_severity_level = 3
                    sess = ort.InferenceSession(mp, sess_options=so, providers=prov)
                    self._probe(sess)
                    t0 = time.time()
                    self._probe(sess)
                    dt = time.time() - t0
                    if best is None or dt < best[0]:
                        best = (dt, dev, sess)
                except Exception as e:
                    last = e
            if best is None:
                raise last
            _, self.device, self.sess = best
            return True
        except Exception as e:
            self.error = str(e) or e.__class__.__name__
            return False

    @staticmethod
    def _probe(sess):
        import numpy as np
        t = np.zeros((1, 3, TILE + 2 * PAD, TILE + 2 * PAD), np.float32)
        r = sess.run(None, {"input": t})[0]
        if r.shape[-1] != t.shape[-1] * 4:
            raise RuntimeError("model trả sai kích thước")

    def _run(self, t):
        try:
            return self.sess.run(None, {"input": t})[0]
        except Exception:
            if self.device == "GPU":  # GPU lỗi giữa chừng: về CPU
                import onnxruntime as ort
                self.sess = ort.InferenceSession(self.mp, providers=["CPUExecutionProvider"])
                self.device = "CPU"
                return self.sess.run(None, {"input": t})[0]
            raise

    def x4(self, img, progress=None):
        import numpy as np
        a = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
        H, W, _ = a.shape
        S = TILE + 2 * PAD
        ap = np.pad(a, ((PAD, PAD + TILE), (PAD, PAD + TILE), (0, 0)), mode="reflect")
        out = np.empty((H * 4, W * 4, 3), np.uint8)
        ys, xs = range(0, H, TILE), range(0, W, TILE)
        total, done = len(ys) * len(xs), 0
        for y in ys:
            for x in xs:
                t = ap[y:y + S, x:x + S].transpose(2, 0, 1)[None]
                r = self._run(np.ascontiguousarray(t))[0].transpose(1, 2, 0)
                hh, ww = min(TILE, H - y) * 4, min(TILE, W - x) * 4
                r = r[PAD * 4:PAD * 4 + hh, PAD * 4:PAD * 4 + ww]
                out[y * 4:y * 4 + hh, x * 4:x * 4 + ww] = (np.clip(r, 0, 1) * 255 + 0.5).astype(np.uint8)
                done += 1
                if progress:
                    progress(done, total)
        return Image.fromarray(out)


AI = AIUpscaler()


# ---------------------------------------------------------------- xử lý ảnh
def to_rgb_white(img):
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")


def _pdf_ok():
    try:
        import pypdfium2  # noqa: F401  (kiểm tra có thư viện đọc PDF)
        return True
    except Exception:
        return False


PDF_OK = _pdf_ok()


def pdf_to_white_png(f, base, progress=None, dpi=300):
    """Mỗi trang PDF -> PNG nét trắng trên nền trong suốt (quy ước layout_white):
    nét/chữ tối -> trắng #FFFFFF, độ trong theo độ đậm, nền -> trong suốt, cắt sát bản vẽ."""
    import numpy as np
    import pypdfium2 as pdfium
    rel = f.parent.relative_to(base)
    outd = base / PDF_OUT_DIR / rel
    outd.mkdir(parents=True, exist_ok=True)
    pdf = pdfium.PdfDocument(str(f))
    n = len(pdf)
    outs, last_size = [], (0, 0)
    try:
        for i in range(n):
            page = pdf[i]
            w_pt, h_pt = page.get_size()
            d = min(dpi, PDF_MAX_SIDE * 72.0 / max(w_pt, h_pt))
            d = max(d, 150)
            bm = page.render(scale=d / 72.0, fill_color=(255, 255, 255, 255))
            im = bm.to_pil().convert("RGB")
            page.close()
            a = np.asarray(im, dtype=np.float32)
            lum = a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114
            dark = np.minimum(lum, a.min(axis=2) + 60)  # nét màu (đỏ, xanh) cũng thành trắng
            alpha = np.clip((242.0 - dark) / (242.0 - 40.0), 0, 1) ** 0.85
            al = (alpha * 255 + 0.5).astype(np.uint8)
            ys, xs = np.where(al > 10)
            if len(ys):
                m = max(8, int(d / 15))
                y0, y1 = max(0, ys.min() - m), min(al.shape[0], ys.max() + m + 1)
                x0, x1 = max(0, xs.min() - m), min(al.shape[1], xs.max() + m + 1)
                al = al[y0:y1, x0:x1]
            out = np.empty(al.shape + (4,), np.uint8)
            out[..., :3] = 255
            out[..., 3] = al
            stem = f"layout_white {f.stem}" + (f" T{i + 1}" if n > 1 else "")
            dst, k = outd / (stem + ".png"), 1
            while dst.exists():
                dst = outd / f"{stem}_{k}.png"
                k += 1
            Image.fromarray(out, "RGBA").save(dst, optimize=False, compress_level=6, dpi=(round(d), round(d)))
            outs.append(dst)
            last_size = (out.shape[1], out.shape[0])
            if progress:
                progress(i + 1, n)
    finally:
        pdf.close()
    return outs, last_size, n


def pdf_extract_images(f, base, progress=None):
    """Tách các ảnh có sẵn trong PDF, giữ dữ liệu gốc (JPG giữ nguyên, ảnh khác lưu PNG).
    Ảnh lặp lại ở nhiều trang chỉ lưu một lần."""
    import hashlib
    import pypdfium2 as pdfium
    import pypdfium2.raw as pr
    rel = f.parent.relative_to(base)
    outd = base / PDF_IMG_DIR / rel
    outd.mkdir(parents=True, exist_ok=True)
    pdf = pdfium.PdfDocument(str(f))
    n = len(pdf)
    outs, seen, big = [], set(), (0, 0)
    try:
        for i in range(n):
            page = pdf[i]
            k = 0
            for obj in page.get_objects(filter=[pr.FPDF_PAGEOBJ_IMAGE], max_depth=5):
                try:
                    w, h = obj.get_px_size()
                    if min(w, h) < PDF_MIN_IMG:
                        continue
                    try:
                        key = hashlib.md5(bytes(obj.get_data(decode_simple=False))).hexdigest()
                    except Exception:
                        key = None
                    if key and key in seen:
                        continue
                    if key:
                        seen.add(key)
                    k += 1
                    stem = f"{f.stem} T{i + 1:02d}-{k}"
                    dst = outd / stem
                    j = 1
                    while any(outd.glob(glob_escape(dst.name) + ".*")):
                        dst = outd / f"{stem}_{j}"
                        j += 1
                    before = set(outd.iterdir())
                    filt = [x.lower() for x in (obj.get_filters() or [])]
                    if filt and set(filt) <= {"dctdecode"}:
                        obj.extract(str(dst))  # JPG giữ nguyên dữ liệu gốc
                    else:
                        try:  # ảnh có nền trong suốt: lấy cả lớp trong suốt
                            im = obj.get_bitmap(render=True).to_pil()
                            if im.mode == "RGBA" and im.getextrema()[3][0] == 255:
                                im = im.convert("RGB")
                        except Exception:
                            im = obj.get_bitmap(render=False).to_pil()
                        im.save(str(dst) + ".png")
                    new = [p for p in outd.iterdir() if p not in before]
                    outs.extend(new)
                    if w * h > big[0] * big[1]:
                        big = (w, h)
                except Exception:
                    continue
            page.close()
            if progress:
                progress(i + 1, n)
    finally:
        pdf.close()
    return outs, big, n


def pdf_split_pages(f, base, progress=None):
    """Tách mỗi trang PDF thành một file PDF riêng (giữ nguyên nội dung, nét vector, chữ)."""
    import pypdfium2 as pdfium
    rel = f.parent.relative_to(base)
    outd = base / PDF_SPLIT_DIR / rel
    outd.mkdir(parents=True, exist_ok=True)
    pdf = pdfium.PdfDocument(str(f))
    n = len(pdf)
    width = max(2, len(str(n)))
    outs = []
    try:
        for i in range(n):
            stem = f"{f.stem} - trang {i + 1:0{width}d}"
            dst, k = outd / (stem + ".pdf"), 1
            while dst.exists():
                dst = outd / f"{stem}_{k}.pdf"
                k += 1
            one = pdfium.PdfDocument.new()
            try:
                one.import_pages(pdf, [i])
                one.save(str(dst))
            finally:
                one.close()
            outs.append(dst)
            if progress:
                progress(i + 1, n)
    finally:
        pdf.close()
    return outs, (n, 0), n


def pdf_pages_to_jpg(f, base, quality=90, side=3840, progress=None):
    """Mỗi trang PDF thành một ảnh JPG nền trắng. Cạnh dài theo cỡ ảnh đã chọn
    (4K/5K/8K); chọn Giữ nguyên thì vẽ ở 300 dpi."""
    import pypdfium2 as pdfium
    rel = f.parent.relative_to(base)
    outd = base / PDF_JPG_DIR / rel
    outd.mkdir(parents=True, exist_ok=True)
    pdf = pdfium.PdfDocument(str(f))
    n = len(pdf)
    width = max(2, len(str(n)))
    outs, last = [], (0, 0)
    try:
        for i in range(n):
            page = pdf[i]
            w_pt, h_pt = page.get_size()
            scale = (side / max(w_pt, h_pt)) if side else (300 / 72.0)
            scale = min(scale, PDF_MAX_SIDE / max(w_pt, h_pt))
            im = page.render(scale=scale, fill_color=(255, 255, 255, 255)).to_pil().convert("RGB")
            page.close()
            stem = f"{f.stem} - trang {i + 1:0{width}d}"
            dst, k = outd / (stem + ".jpg"), 1
            while dst.exists():
                dst = outd / f"{stem}_{k}.jpg"
                k += 1
            im.save(dst, "JPEG", quality=quality, optimize=True, subsampling=0 if quality >= 90 else 2,
                    dpi=(round(scale * 72), round(scale * 72)))
            outs.append(dst)
            last = im.size
            if progress:
                progress(i + 1, n)
    finally:
        pdf.close()
    return outs, last, n


def glob_escape(name):
    import glob
    return glob.escape(name)


def exts_for(upscale):
    exts = set(BASE_EXTS)
    if PDF_OK:
        exts.add(".pdf")
    if upscale:
        exts.add(".jpg")  # ảnh jpg nhỏ cũng được phóng lên 4K
    return exts


def collect(roots, recursive, exts):
    """Trả về [(file, thư mục gốc)]. Ảnh trong thư mục JPG đã xuất bị bỏ qua."""
    jobs, seen = [], set()
    for r in roots:
        r = Path(r)
        if r.is_file():
            if r.suffix.lower() in exts:  # file anh chọn tận tay: luôn nhận, kể cả trong thư mục JPG
                cand = [(r, r.parent)]
            else:
                cand = []
        elif r.is_dir():
            it = r.rglob("*") if recursive else r.iterdir()
            cand = []
            for f in sorted(it):
                if not f.is_file() or f.suffix.lower() not in exts:
                    continue
                if {OUT_DIR, PDF_OUT_DIR, PDF_IMG_DIR, PDF_SPLIT_DIR, PDF_JPG_DIR} & set(f.relative_to(r).parts):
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


class Cancelled(Exception):
    pass


def upscale_4k(img, use_ai, progress=None, side=UPSCALE_SIDE):
    """Trả (ảnh, cách phóng). Ảnh đã đủ lớn thì giữ nguyên."""
    if max(img.size) >= side:
        return img, None
    r = side / max(img.size)
    size = (round(img.size[0] * r), round(img.size[1] * r))
    if use_ai and AI.load():
        try:
            big = AI.x4(img, progress)
            while max(big.size) < side and max(big.size) * 4 <= side * 1.6:  # ảnh rất nhỏ: phóng AI lần 2
                big = AI.x4(big, progress)
            return big.resize(size, Image.LANCZOS), "AI " + AI.device
        except Cancelled:
            raise
        except Exception as e:
            AI.error = AI.error or str(e)
    img = img.resize(size, Image.LANCZOS)
    img = img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
    return img, "Lanczos"


def _side(upscale):
    if upscale is True:
        return UPSCALE_SIDE
    return int(upscale or 0)


def convert_one(f, base, quality, upscale, use_ai=True, progress=None):
    rel = f.parent.relative_to(base)
    out = base / OUT_DIR / rel / (f.stem + ".jpg")
    out.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(f) as im:
        img = to_rgb_white(im)
    how = None
    if _side(upscale):
        img, how = upscale_4k(img, use_ai, progress, _side(upscale))
    n, k = out, 1
    while n.exists():  # không ghi đè
        n = out.with_name(f"{out.stem}_{k}.jpg")
        k += 1
    img.save(n, "JPEG", quality=quality, optimize=True,
             subsampling=0 if quality >= 90 else 2)
    return n, img.size, how


def run_jobs(roots, quality, upscale, recursive, emit, use_ai=True, cancel=None, pdf_mode="white", jobs=None):
    """emit(kind, data): 'start' n | 'ai' (thiết bị hoặc None, lỗi) | 'tile' (i,n,done,total)
    | 'ok' (i,n,src,dst,size,how,giây) | 'err' (i,n,src,msg) | 'done' (ok,fail,outdirs)"""
    if jobs is None:
        jobs = collect(roots, recursive, exts_for(upscale))
    emit("start", len(jobs))
    if upscale and use_ai and any(f.suffix.lower() != ".pdf" for f, _ in jobs):
        AI.load()
        emit("ai", (AI.device, AI.error))
    ok = fail = 0
    outdirs = []
    def prog(i):
        def cb(a, b):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            emit("tile", (i, len(jobs), a, b))
        return cb
    stopped = False
    for i, (f, base) in enumerate(jobs, 1):
        if cancel is not None and cancel.is_set():
            stopped = True
            break
        emit("begin", (i, len(jobs), f))
        try:
            t0 = time.time()
            if f.suffix.lower() == ".pdf" and pdf_mode == "pagejpg":
                outs, size, npg = pdf_pages_to_jpg(f, base, quality, _side(upscale), prog(i))
                dst, how = (outs[0] if outs else base / PDF_JPG_DIR / f.name), f"{npg} trang ra JPG"
                d = base / PDF_JPG_DIR
            elif f.suffix.lower() == ".pdf" and pdf_mode == "split":
                outs, size, npg = pdf_split_pages(f, base, prog(i))
                dst, how = (outs[0] if outs else base / PDF_SPLIT_DIR / f.name), f"Tách {npg} trang"
                d = base / PDF_SPLIT_DIR
            elif f.suffix.lower() == ".pdf" and pdf_mode == "extract":
                outs, size, npg = pdf_extract_images(f, base, prog(i))
                dst, how = (outs[0] if outs else base / PDF_IMG_DIR / f.name), f"Tách {len(outs)} ảnh"
                d = base / PDF_IMG_DIR
            elif f.suffix.lower() == ".pdf":
                outs, size, npg = pdf_to_white_png(f, base, prog(i))
                dst, how = (outs[0] if outs else base / PDF_OUT_DIR / f.name), f"PDF {npg} trang"
                d = base / PDF_OUT_DIR
            else:
                dst, size, how = convert_one(f, base, quality, upscale, use_ai, prog(i))
                d = base / OUT_DIR
            ok += 1
            if d not in outdirs:
                outdirs.append(d)
            emit("ok", (i, len(jobs), f, dst, size, how, time.time() - t0))
        except Cancelled:
            stopped = True
            emit("err", (i, len(jobs), f, "đã dừng"))
            break
        except Exception as e:
            fail += 1
            emit("err", (i, len(jobs), f, str(e)))
    emit("done", (ok, fail, outdirs) + ((True,) if stopped else ()))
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


def _settings_path():
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "ConvertToJPG" / "settings.json"


def load_settings():
    d = {"side": 3840, "quality": 90, "ai": True, "recursive": False, "open_after": False, "pdf_mode": "white"}
    try:
        import json
        d.update(json.loads(_settings_path().read_text(encoding="utf-8")))
    except Exception:
        pass
    return d


def save_settings(d):
    try:
        import json
        p = _settings_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------- kéo thả trên Windows
WM_DROPFILES = 0x0233


def _toplevel_hwnd(root):
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.GetParent.restype = wintypes.HWND
    u.GetParent.argtypes = [wintypes.HWND]
    h = u.GetParent(root.winfo_id())
    return h or root.winfo_id()


def hook_dropfiles(root, callback):
    """Nhận file kéo từ Explorer qua WM_DROPFILES (cách gốc của Windows).
    Mở cả khi app chạy quyền admin (cho phép tin nhắn kéo thả đi qua)."""
    import ctypes
    from ctypes import wintypes
    u, sh = ctypes.windll.user32, ctypes.windll.shell32
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    u.SetWindowLongPtrW.restype = ctypes.c_void_p
    u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    u.CallWindowProcW.restype = LRESULT
    u.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    sh.DragQueryFileW.restype = wintypes.UINT
    sh.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_wchar_p, wintypes.UINT]
    sh.DragFinish.argtypes = [ctypes.c_void_p]
    sh.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
    hwnd = _toplevel_hwnd(root)
    hooks = []

    def install(h):
        old = [None]

        def proc(hw, msg, wp, lp):
            if msg == WM_DROPFILES:
                try:
                    n = sh.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)
                    files = []
                    for i in range(n):
                        ln = sh.DragQueryFileW(wp, i, None, 0)
                        buf = ctypes.create_unicode_buffer(ln + 1)
                        sh.DragQueryFileW(wp, i, buf, ln + 1)
                        files.append(buf.value)
                    sh.DragFinish(wp)
                    root.after(10, lambda f=files: callback(f))
                except Exception:
                    pass
                return 0
            return u.CallWindowProcW(old[0], hw, msg, wp, lp)
        cb = WNDPROC(proc)
        old[0] = u.SetWindowLongPtrW(h, -4, ctypes.cast(cb, ctypes.c_void_p))
        sh.DragAcceptFiles(h, True)
        try:
            for m in (WM_DROPFILES, 0x004A, 0x0049):  # cho phép kéo vào khi chạy quyền admin
                u.ChangeWindowMessageFilterEx(h, m, 1, None)
        except Exception:
            pass
        hooks.append((cb, old))
    install(hwnd)
    root._drop_hooks = hooks  # giữ tham chiếu để không bị thu hồi
    u.GetWindowLongPtrW.restype = ctypes.c_void_p
    u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]

    def watchdog():
        """Giữ kéo thả luôn bật: nếu thủ tục cửa sổ bị thay hoặc cờ nhận file bị tắt thì gắn lại."""
        try:
            cb = hooks[-1][0]
            if u.GetWindowLongPtrW(hwnd, -4) != ctypes.cast(cb, ctypes.c_void_p).value:
                install(hwnd)
            else:
                sh.DragAcceptFiles(hwnd, True)
        except Exception:
            pass
        root.after(2000, watchdog)
    root.after(2000, watchdog)
    return hwnd


def post_fake_drop(hwnd, paths):
    """Chỉ để kiểm thử: gửi WM_DROPFILES giống Explorer."""
    import ctypes
    from ctypes import wintypes
    k, u = ctypes.windll.kernel32, ctypes.windll.user32
    k.GlobalAlloc.restype = ctypes.c_void_p
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [ctypes.c_void_p]
    k.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    data = ("\0".join(str(p) for p in paths) + "\0\0").encode("utf-16-le")
    hdr = (20).to_bytes(4, "little") + bytes(12) + (1).to_bytes(4, "little")
    h = k.GlobalAlloc(0x0042, len(hdr) + len(data))
    ptr = k.GlobalLock(h)
    ctypes.memmove(ptr, hdr + data, len(hdr) + len(data))
    k.GlobalUnlock(h)
    u.PostMessageW(hwnd, WM_DROPFILES, h, 0)


# ---------------------------------------------------------------- cập nhật
def _vtuple(v):
    try:
        return tuple(int(x) for x in str(v).lstrip("vV").split("."))
    except Exception:
        return (0,)


def check_update():
    """Trả (phiên bản mới, link exe) hoặc None."""
    import json
    import urllib.request
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "ConvertToJPG"})
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.loads(r.read().decode("utf-8"))
    tag = d.get("tag_name", "")
    if _vtuple(tag) <= _vtuple(VERSION):
        return None
    for a in d.get("assets", []):
        if a.get("name", "").lower() in ("xpressconvert.exe", "converttojpg.exe"):
            return tag.lstrip("vV"), a["browser_download_url"], a.get("size", 0)
    return None


def download_update(url, size, progress):
    import urllib.request
    exe = Path(sys.executable)
    new = exe.with_name(exe.stem + ".new.exe")
    req = urllib.request.Request(url, headers={"User-Agent": "ConvertToJPG"})
    got = 0
    with urllib.request.urlopen(req, timeout=30) as r, open(new, "wb") as f:
        total = int(r.headers.get("Content-Length") or size or 0)
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            got += len(b)
            progress(got, total)
    if total and got != total:
        raise IOError("tải chưa đủ")
    return new


def apply_update(new):
    """Thay exe cũ bằng exe mới sau khi app thoát, rồi mở lại."""
    exe = Path(sys.executable)
    bat = exe.with_name("_capnhat_ConvertToJPG.bat")
    bat.write_text(
        "@echo off\r\nset n=0\r\n:try\r\ntimeout /t 1 /nobreak >nul\r\n"
        f'move /y "{new}" "{exe}" >nul 2>&1 && goto ok\r\n'
        "set /a n+=1\r\nif %n% lss 30 goto try\r\nexit /b 1\r\n"
        f':ok\r\nstart "" "{exe}"\r\ndel "%~f0"\r\n', encoding="mbcs")
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000 | 0x00000008, close_fds=True)


HELP = [
    ("Bắt đầu", [
        "Kéo ảnh, PDF hoặc cả thư mục từ thư mục máy tính (File Explorer) thả vào khung. File vào danh sách chờ, chưa đổi ngay.",
        "Chọn Cỡ ảnh, Chất lượng, cách làm PDF xong thì bấm nút Chuyển đổi (hoặc Ctrl+Enter).",
        "Thả thêm file lúc nào cũng được. Thả lại ảnh đã đổi thì đổi lại, ảnh mới thêm đuôi _1. Chọn dòng rồi bấm Delete để bỏ khỏi danh sách.",
        "Hoặc bấm vào khung để chọn ảnh. Ctrl+O chọn ảnh, Ctrl+Shift+O chọn cả thư mục.",
        "Ảnh JPG lưu vào thư mục con JPG ngay cạnh ảnh gốc. Ảnh gốc giữ nguyên.",
        "Trùng tên thì ảnh mới thêm đuôi _1, _2... để không ghi đè.",
    ]),
    ("File PDF", [
        "Kéo file PDF vào khung như kéo ảnh. Chọn cách làm ở dòng File PDF: Nét trắng PNG hoặc Tách ảnh.",
        "Tách ảnh: lấy ra các ảnh có sẵn trong PDF (render, moodboard...) giữ chất lượng gốc, lưu vào thư mục ANH PDF cạnh file PDF. Ảnh lặp ở nhiều trang chỉ lưu một lần, ảnh nhỏ dưới 64 px bị bỏ qua.",
        "Trang ra JPG: mỗi trang thành một ảnh JPG nền trắng, cạnh dài theo Cỡ ảnh ra (4K mặc định, Giữ nguyên là 300 dpi), chất lượng theo Chất lượng. Lưu vào thư mục TRANG JPG, tên <tên file> - trang 01.jpg.",
        "Tách trang PDF: mỗi trang thành một file PDF riêng, giữ nguyên nét và chữ, lưu vào thư mục TRANG PDF, tên <tên file> - trang 01.pdf.",
        "Nét trắng PNG: dành cho mặt bằng, bản vẽ.",
        "Mỗi trang thành một ảnh PNG: nét và chữ màu trắng, nền trong suốt, cắt sát bản vẽ, độ phân giải 300 dpi.",
        "Ảnh lưu vào thư mục con PNG cạnh file PDF, tên layout_white <tên file> T1, T2... theo trang.",
        "Khung tên và viền giấy nếu có trong PDF vẫn được giữ, cần thì cắt thêm trong Photoshop hoặc Canva.",
    ]),
    ("Tùy chọn", [
        "Cỡ ảnh ra: 4K (3840 px, mặc định), 5K, 8K hoặc Giữ nguyên. Ảnh lớn hơn cỡ đã chọn giữ nguyên cỡ.",
        "Chất lượng: 90 là mặc định. 95–100 cho ảnh in hoặc gửi khách.",
        "AI thêm chi tiết: phóng ảnh nhỏ bằng AI (Real-ESRGAN) cho bớt mờ. Tắt đi thì đổi nhanh hơn.",
        "Quét thư mục con: đổi cả ảnh trong các thư mục bên trong, giữ nguyên cấu trúc.",
        "Mở thư mục khi xong: tự mở thư mục JPG sau khi đổi xong. Cài đặt được nhớ cho lần sau.",
    ]),
    ("Trong lúc đổi", [
        "Danh sách hiện cỡ trước và sau, cách phóng, thời gian từng ảnh.",
        "Bấm đúp một dòng để mở thư mục chứa ảnh đó.",
        "Bấm Dừng hoặc phím Esc để dừng. Ảnh đã xong vẫn giữ.",
        "Góc dưới trái cho biết AI đang chạy trên card đồ họa hay CPU.",
    ]),
    ("Cập nhật", [
        "Nút góc trên phải tự kiểm tra bản mới. Khi có, bấm Cập nhật là app tự tải và mở lại.",
    ]),
    ("Khi gặp lỗi", [
        "Không kéo vào được: kéo từ thư mục máy tính. Ảnh trên trình duyệt hay Zalo cần lưu ra máy trước.",
        "Windows báo chặn khi mở: bấm More info rồi Run anyway.",
        "Định dạng đọc được: PNG, JPG, WebP, BMP, TIFF, GIF, HEIC, AVIF. Nền trong suốt thành nền trắng.",
    ]),
]


# Bảng màu: đá ấm tối + đồng (Minimal, quiet luxury)
C = {  # màu bộ hồ sơ XPRESS DESIGN: nền #111111, vàng đồng #B8975E
    "bg": "#111111", "card": "#1C1B1A", "card2": "#252321", "line": "#34302C",
    "dash": "#4B453E", "text": "#F3EFE9", "muted": "#A9A39B", "faint": "#7A746C",
    "acc": "#B8975E", "acc_hi": "#CDB07D", "acc_text": "#111111",
    "ok": "#86C29A", "err": "#F08A7E", "warn": "#E9C46A",
}
SIZES = [("4K", 3840), ("5K", 5120), ("8K", 7680), ("Giữ nguyên", 0)]
QUALS = [80, 90, 95, 100]


def _rrect(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, splinesteps=24, **kw)


def build_gui(initial_paths):
    import tkinter as tk
    from tkinter import ttk, filedialog
    import tkinter.font as tkfont
    win = sys.platform.startswith("win")
    if win:
        try:  # chữ nét trên màn hình độ phân giải cao (phải gọi trước khi tạo cửa sổ)
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    dnd = False
    if win:
        root = tk.Tk()  # Windows: kéo thả qua WM_DROPFILES, gắn ở cuối hàm
    else:
        try:
            from tkinterdnd2 import TkinterDnD, DND_FILES
            root = TkinterDnD.Tk()
            dnd = True
        except Exception:
            root = tk.Tk()
    S = max(1.0, min(3.0, root.winfo_fpixels("1i") / 96.0)) if win else 1.0
    if os.environ.get("CJ_SCALE"):  # chỉ để kiểm thử độ phóng màn hình
        S = float(os.environ["CJ_SCALE"])
        root.tk.call("tk", "scaling", S * 96 / 72)

    def px(v):
        return int(round(v * S))
    FAM = "Segoe UI" if win else "DejaVu Sans"
    FAM_SB = "Segoe UI Semibold" if win else "DejaVu Sans"
    fams = set(tkfont.families(root))
    if win and "Segoe UI Variable Text" in fams:
        FAM, FAM_SB = "Segoe UI Variable Text", "Segoe UI Variable Text Semibold"
    F = lambda size, bold=False: (FAM_SB if bold else FAM, size) + (("bold",) if bold and not win else ())

    cfg = load_settings()
    root.title(f"{APP_NAME} {VERSION}")
    root.configure(bg=C["bg"])
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    W0, H0 = min(px(840), sw - 40), min(px(780), sh - 80)
    root.geometry(f"{W0}x{H0}+{max(0, (sw - W0) // 2)}+{max(0, (sh - H0) // 2 - 20)}")
    root.minsize(min(px(680), sw - 40), min(px(560), sh - 80))
    try:
        root.iconbitmap(default=str(_res_dir() / "app.ico"))
    except Exception:
        pass

    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure("Q.Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"],
                 bordercolor=C["card"], borderwidth=0, rowheight=px(30), font=F(10))
    st.map("Q.Treeview", background=[("selected", C["card2"])], foreground=[("selected", C["text"])])
    st.configure("Q.Treeview.Heading", background=C["card"], foreground=C["faint"], relief="flat",
                 borderwidth=0, font=F(9, True), padding=(px(8), px(6)))
    st.map("Q.Treeview.Heading", background=[("active", C["card"])])
    st.layout("Q.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    st.layout("Q.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    st.configure("Q.Vertical.TScrollbar", background=C["line"], troughcolor=C["card"], bordercolor=C["card"],
                 lightcolor=C["line"], darkcolor=C["line"], gripcount=0, width=px(8))
    st.map("Q.Vertical.TScrollbar", background=[("active", C["dash"])])

    state = {"busy": False, "outdirs": [], "queue": [], "run_items": [], "rows": {}, "t0": 0, "times": [],
             "cancel": threading.Event(), "n": 0, "i": 0, "frac": 0.0}
    q = queue.Queue()

    # ---------- khung chính
    wrap = tk.Frame(root, bg=C["bg"])
    wrap.pack(fill="both", expand=True, padx=24, pady=(20, 18))

    # tiêu đề
    head = tk.Frame(wrap, bg=C["bg"])
    head.pack(fill="x")
    logo = tk.Canvas(head, width=px(40), height=px(40), bg=C["bg"], highlightthickness=0)
    logo.pack(side="left", padx=(0, 12))
    _rrect(logo, px(2), px(2), px(38), px(38), px(10), fill=C["acc"], outline="")
    logo.create_line(px(12), px(11), px(28), px(29), fill=C["acc_text"], width=px(4), capstyle="butt")
    logo.create_line(px(28), px(11), px(12), px(29), fill=C["acc_text"], width=px(4), capstyle="butt")
    tbox = tk.Frame(head, bg=C["bg"])
    tbox.pack(side="left")
    trow = tk.Frame(tbox, bg=C["bg"])
    trow.pack(anchor="w")
    tk.Label(trow, text="XPRESS", bg=C["bg"], fg=C["acc"], font=F(17, True)).pack(side="left")
    tk.Label(trow, text=" Convert", bg=C["bg"], fg=C["text"], font=F(17, True)).pack(side="left")
    tk.Label(trow, text=f" {VERSION} ", bg=C["card2"], fg=C["acc"], font=F(8, True)).pack(side="left", padx=10, pady=(4, 0))
    upd = tk.Label(head, text="", bg=C["bg"], fg=C["muted"], font=F(9, True), padx=12, pady=5, cursor="hand2")
    upd.pack(side="right", anchor="n")
    hlp = tk.Label(head, text="Hướng dẫn", bg=C["card"], fg=C["muted"], font=F(9, True), padx=12, pady=5, cursor="hand2")
    hlp.pack(side="right", anchor="n", padx=(0, 8))
    tk.Label(tbox, text="Công cụ ảnh của XPRESS DESIGN · file gốc luôn giữ nguyên",
             bg=C["bg"], fg=C["muted"], font=F(9)).pack(anchor="w", pady=(2, 0))

    # ---------- vùng thả ảnh
    dz = tk.Canvas(wrap, height=px(168), bg=C["bg"], highlightthickness=0, cursor="hand2", takefocus=1)
    dz.pack(fill="x", pady=(18, 14))
    dz_state = {"hover": False}

    def draw_dz(_e=None):
        dz.delete("all")
        w, h = dz.winfo_width(), dz.winfo_height()
        if w < 10:
            return
        on = dz_state["hover"]
        _rrect(dz, 2, 2, w - 2, h - 2, px(18), fill=C["card2"] if on else C["card"],
               outline=C["acc"] if on else C["dash"], width=px(2), dash=() if on else (6, 5))
        cx, cy = w / 2, h / 2 - px(22)
        k = S
        col = C["acc"] if on else C["acc"]
        # biểu tượng: khung ảnh + mũi tên lên
        _rrect(dz, cx - 22 * k, cy - 18 * k, cx + 22 * k, cy + 18 * k, 7 * k, fill="", outline=col, width=px(2))
        dz.create_line(cx - 15 * k, cy + 10 * k, cx - 5 * k, cy - 1 * k, cx + 2 * k, cy + 6 * k, cx + 7 * k, cy + 1 * k, cx + 15 * k, cy + 10 * k,
                       fill=col, width=px(2), capstyle="round", joinstyle="round")
        dz.create_oval(cx + 6 * k, cy - 12 * k, cx + 12 * k, cy - 6 * k, outline=col, width=px(2))
        dz.create_text(cx, cy + px(42), text="Thả ảnh đi, em đổi sang JPG ngay" if on else
                       "Kéo ảnh hoặc thư mục ảnh thả vào đây",
                       fill=C["text"], font=F(13, True))
        fm = "PNG · JPG · WebP · BMP · TIFF · GIF" + (" · HEIC" if HEIC_OK else "") + (" · AVIF" if AVIF_OK else "") + ("  ·  PDF" if PDF_OK else "")
        dz.create_text(cx, cy + px(66), text=("hoặc bấm để chọn ảnh  ·  " if dnd else "Bấm để chọn ảnh  ·  ") + fm,
                       fill=C["muted"], font=F(9))
    dz.bind("<Configure>", draw_dz)

    # ---------- bảng tùy chọn
    opt = tk.Frame(wrap, bg=C["card"], padx=18, pady=14)
    opt.pack(fill="x")
    opt.columnconfigure(1, weight=1)

    def seg(parent, items, get, set_):
        f = tk.Frame(parent, bg=C["bg"], padx=3, pady=3)
        btns = []

        def paint():
            for (lbl, val), b in zip(items, btns):
                on = get() == val
                b.configure(bg=C["acc"] if on else C["bg"], fg=C["acc_text"] if on else C["muted"])
        for lbl, val in items:
            b = tk.Label(f, text=lbl, font=F(9, True), padx=12, pady=4, cursor="hand2", takefocus=1)
            b.pack(side="left", padx=1)
            b.bind("<Button-1>", lambda e, v=val: (set_(v), paint()))
            b.bind("<Return>", lambda e, v=val: (set_(v), paint()))
            b.bind("<Enter>", lambda e, b=b, v=val: get() != v and b.configure(fg=C["text"]))
            b.bind("<Leave>", lambda e: paint())
            btns.append(b)
        paint()
        f.repaint = paint
        return f

    def toggle(parent, text, key, on_change=None):
        f = tk.Frame(parent, bg=C["card"], cursor="hand2", takefocus=1)
        cv = tk.Canvas(f, width=px(36), height=px(20), bg=C["card"], highlightthickness=0)
        cv.pack(side="left")
        lb = tk.Label(f, text=text, bg=C["card"], fg=C["text"], font=F(10))
        lb.pack(side="left", padx=(8, 0))

        def paint():
            cv.delete("all")
            on = bool(cfg[key])
            dis = getattr(f, "disabled", False)
            _rrect(cv, px(1), px(1), px(35), px(19), px(9), fill=(C["acc"] if on else C["line"]) if not dis else C["card2"], outline="")
            x = px(25) if on else px(11)
            cv.create_oval(x - px(7), px(3), x + px(7), px(17), fill=C["text"] if not dis else C["faint"], outline="")
            lb.configure(fg=C["faint"] if dis else C["text"])

        def flip(_e=None):
            if getattr(f, "disabled", False):
                return
            cfg[key] = not cfg[key]
            paint()
            if on_change:
                on_change()
        for w in (f, cv, lb):
            w.bind("<Button-1>", flip)
        f.bind("<space>", flip)
        f.repaint = paint
        paint()
        return f

    def lab(r, text):
        tk.Label(opt, text=text, bg=C["card"], fg=C["muted"], font=F(9, True)).grid(row=r, column=0, sticky="w", pady=6, padx=(0, 16))

    def set_side(v):
        cfg["side"] = v
        t_ai.disabled = (v == 0)
        t_ai.repaint()
        save_settings(cfg)

    def set_q(v):
        cfg["quality"] = v
        save_settings(cfg)

    lab(0, "Cỡ ảnh ra")
    row0 = tk.Frame(opt, bg=C["card"])
    row0.grid(row=0, column=1, sticky="w")
    s_side = seg(row0, SIZES, lambda: cfg["side"], set_side)
    s_side.pack(side="left")
    tk.Label(row0, text="ảnh nhỏ hơn được phóng lên, ảnh lớn giữ nguyên", bg=C["card"], fg=C["faint"],
             font=F(9)).pack(side="left", padx=12)
    lab(1, "Chất lượng")
    row1 = tk.Frame(opt, bg=C["card"])
    row1.grid(row=1, column=1, sticky="w")
    seg(row1, [(str(v), v) for v in QUALS], lambda: cfg["quality"], set_q).pack(side="left")
    def set_pdf(v):
        cfg["pdf_mode"] = v
        save_settings(cfg)

    lab(2, "File PDF")
    rowp = tk.Frame(opt, bg=C["card"])
    rowp.grid(row=2, column=1, sticky="w")
    seg(rowp, [("Nét trắng PNG", "white"), ("Tách ảnh", "extract"), ("Tách trang PDF", "split"),
               ("Trang ra JPG", "pagejpg")], lambda: cfg["pdf_mode"], set_pdf).pack(side="left")
    tk.Label(rowp, text="",
             bg=C["card"], fg=C["faint"], font=F(9)).pack(side="left", padx=12)
    lab(3, "Tùy chọn")
    row2 = tk.Frame(opt, bg=C["card"])
    row2.grid(row=3, column=1, sticky="w", pady=(4, 0))
    t_ai = toggle(row2, "AI thêm chi tiết", "ai", lambda: save_settings(cfg))
    t_ai.pack(side="left", padx=(0, 22))
    toggle(row2, "Quét thư mục con", "recursive", lambda: save_settings(cfg)).pack(side="left", padx=(0, 22))
    toggle(row2, "Mở thư mục khi xong", "open_after", lambda: save_settings(cfg)).pack(side="left")
    t_ai.disabled = (cfg["side"] == 0)
    t_ai.repaint()

    # ---------- tiến trình
    prog = tk.Frame(wrap, bg=C["bg"])
    prog.pack(fill="x", pady=(16, 8))
    top = tk.Frame(prog, bg=C["bg"])
    top.pack(fill="x")
    v_stat = tk.StringVar(value="Sẵn sàng. Kéo ảnh vào để bắt đầu.")
    v_cnt = tk.StringVar(value="")
    tk.Label(top, textvariable=v_stat, bg=C["bg"], fg=C["text"], font=F(10)).pack(side="left")
    tk.Label(top, textvariable=v_cnt, bg=C["bg"], fg=C["muted"], font=F(9)).pack(side="right")
    bar = tk.Canvas(prog, height=px(8), bg=C["bg"], highlightthickness=0)
    bar.pack(fill="x", pady=(8, 0))

    def draw_bar(_e=None):
        bar.delete("all")
        w = bar.winfo_width()
        _rrect(bar, 0, 0, w, px(8), px(4), fill=C["card2"], outline="")
        n = max(1, state["n"])
        frac = min(1.0, (state["i"] + state["frac"]) / n) if state["n"] else 0
        if frac > 0:
            _rrect(bar, 0, 0, max(px(8), w * frac), px(8), px(4), fill=C["acc"], outline="")
    bar.bind("<Configure>", draw_bar)

    # ---------- chân trang
    foot = tk.Frame(wrap, bg=C["bg"])
    foot.pack(side="bottom", fill="x")
    v_dev = tk.StringVar(value="AI: sẵn sàng" if True else "")
    chip = tk.Label(foot, textvariable=v_dev, bg=C["card"], fg=C["muted"], font=F(9), padx=10, pady=4)
    chip.pack(side="left")

    def button(parent, text, cmd, primary=False):
        b = tk.Label(parent, text=text, font=F(10, True), padx=16, pady=7, cursor="hand2", takefocus=1)
        b.enabled = True

        def paint(hover=False):
            if not b.enabled:
                b.configure(bg=C["card"], fg=C["faint"], cursor="arrow")
            elif primary:
                b.configure(bg=C["acc_hi"] if hover else C["acc"], fg=C["acc_text"], cursor="hand2")
            else:
                b.configure(bg=C["line"] if hover else C["card2"], fg=C["text"], cursor="hand2")

        def click(_e=None):
            if b.enabled:
                cmd()
        b.bind("<Button-1>", click)
        b.bind("<Return>", click)
        b.bind("<Enter>", lambda e: paint(True))
        b.bind("<Leave>", lambda e: paint(False))
        b.set_enabled = lambda on: (setattr(b, "enabled", on), paint())
        paint()
        return b

    def open_out():
        for d in state["outdirs"][:3]:
            open_folder(d)

    b_go = button(foot, "Chuyển đổi", lambda: convert(), primary=True)
    b_go.pack(side="right")
    b_open = button(foot, "Mở thư mục kết quả", open_out, primary=False)
    b_open.pack(side="right", padx=(0, 10))
    b_stop = button(foot, "Dừng", lambda: stop(), primary=False)
    b_stop.pack(side="right", padx=(0, 10))
    b_clear = button(foot, "Xóa danh sách", lambda: clear(), primary=False)
    b_clear.pack(side="right", padx=(0, 10))
    b_open.set_enabled(False)
    b_stop.set_enabled(False)
    b_go.set_enabled(False)

    # ---------- danh sách ảnh
    lst = tk.Frame(wrap, bg=C["card"])
    lst.pack(fill="both", expand=True, pady=(6, 14))
    cols = ("size", "how", "time", "st")
    tv = ttk.Treeview(lst, columns=cols, show="tree headings", style="Q.Treeview", selectmode="extended")
    tv.heading("#0", text="ẢNH", anchor="w")
    for c_, t_, w_ in (("size", "KÍCH THƯỚC", 200), ("how", "CÁCH PHÓNG", 110), ("time", "THỜI GIAN", 96), ("st", "TRẠNG THÁI", 104)):
        tv.heading(c_, text=t_, anchor="w")
        tv.column(c_, width=px(w_), minwidth=px(60), anchor="w", stretch=False)
    tv.column("#0", width=px(230), minwidth=px(120), stretch=True)
    sb = ttk.Scrollbar(lst, orient="vertical", command=tv.yview, style="Q.Vertical.TScrollbar")
    tv.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y", pady=4)
    tv.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=4)
    tv.tag_configure("ok", foreground=C["text"])
    tv.tag_configure("run", foreground=C["acc"])
    tv.tag_configure("wait", foreground=C["faint"])
    tv.tag_configure("err", foreground=C["err"])
    tv.bind("<Double-1>", lambda e: (tv.focus() in state["rows"].values()) and _open_row(tv.focus()))
    empty = tk.Label(lst, text="Chưa có ảnh nào. Kéo ảnh hoặc PDF vào, chọn tùy chọn rồi bấm Chuyển đổi.",
                     bg=C["card"], fg=C["faint"], font=F(9))
    empty.place(relx=0.5, rely=0.55, anchor="center")
    row_dst = {}

    def _open_row(iid):
        d = row_dst.get(iid)
        if d:
            open_folder(d.parent)

    # ---------- xử lý
    def fmt_s(sec):
        sec = int(round(sec))
        return f"{sec // 60} phút {sec % 60:02d} giây" if sec >= 60 else f"{sec} giây"

    def waiting():
        return [it for it in state["queue"] if it["status"] == "wait"]

    def refresh_go():
        n = len(waiting())
        b_go.configure(text=f"Chuyển đổi ({n})" if n else "Chuyển đổi")
        b_go.set_enabled(bool(n) and not state["busy"])

    def clear():
        if state["busy"]:
            return
        tv.delete(*tv.get_children())
        state["rows"].clear()
        state["queue"].clear()
        row_dst.clear()
        empty.place(relx=0.5, rely=0.55, anchor="center")
        state.update(n=0, i=0, frac=0.0)
        draw_bar()
        v_stat.set("Sẵn sàng. Kéo ảnh vào để bắt đầu.")
        v_cnt.set("")
        refresh_go()

    def remove_selected(_e=None):
        if state["busy"]:
            return
        sel = set(tv.selection())
        if not sel:
            return
        for it in list(state["queue"]):
            if it["iid"] in sel:
                state["queue"].remove(it)
        for iid in sel:
            tv.delete(iid)
            row_dst.pop(iid, None)
        if not tv.get_children():
            empty.place(relx=0.5, rely=0.55, anchor="center")
        refresh_go()

    def stop():
        if state["busy"]:
            state["cancel"].set()
            v_stat.set("Đang dừng sau ô ảnh hiện tại...")

    def info_of(f):
        try:
            if f.suffix.lower() == ".pdf":
                import pypdfium2 as pdfium
                d = pdfium.PdfDocument(str(f))
                n = len(d)
                d.close()
                return f"PDF {n} trang"
            with Image.open(f) as im0:
                s0 = im0.size
                if im0.getexif().get(0x0112) in (5, 6, 7, 8):
                    s0 = (s0[1], s0[0])
            return f"{s0[0]}×{s0[1]}"
        except Exception:
            return ""

    def add(paths):
        """Thêm ảnh/PDF vào danh sách chờ. Chưa đổi gì cho đến khi bấm Chuyển đổi."""
        paths = [Path(p) for p in paths if str(p).strip()]
        if not paths:
            return
        found = collect(paths, bool(cfg["recursive"]), exts_for(True))
        have = {str(it["f"].resolve()).lower() for it in waiting()}
        added = 0
        for f, base in found:
            key = str(f.resolve()).lower()
            if key in have:
                continue
            have.add(key)
            iid = tv.insert("", "end", text="  " + f.name, values=(info_of(f), "", "", "Chờ"), tags=("wait",))
            state["queue"].append({"f": f, "base": base, "iid": iid, "status": "wait"})
            added += 1
        if added:
            empty.place_forget()
            tv.see(state["queue"][-1]["iid"])
            nwait = len(waiting())
            if state["busy"]:
                v_cnt.set(f"+{nwait} file chờ đợt sau")
            else:
                v_stat.set(f"Đã thêm {added} file. Chọn tùy chọn rồi bấm Chuyển đổi ({nwait} file chờ).")
        elif found:
            v_stat.set("Các file này đã có trong danh sách chờ.")
        else:
            v_stat.set("Không thấy ảnh hoặc PDF nào trong mục vừa thả.")
        refresh_go()

    def convert(_e=None):
        items = waiting()
        if state["busy"] or not items:
            return
        for it in items:
            it["status"] = "run"
        state["run_items"] = items
        state["busy"] = True
        state["cancel"] = threading.Event()
        state["t0"] = time.time()
        state["times"] = []
        b_open.set_enabled(False)
        b_stop.set_enabled(True)
        b_clear.set_enabled(False)
        refresh_go()
        side = int(cfg["side"])
        jobs = [(it["f"], it["base"]) for it in items]
        threading.Thread(target=run_jobs, daemon=True,
                         args=(None, int(cfg["quality"]), side, bool(cfg["recursive"]),
                               lambda k, d: q.put((k, d)), bool(cfg["ai"]), state["cancel"],
                               cfg.get("pdf_mode", "white"), jobs)).start()

    start = add  # tên cũ: thả/chọn file là thêm vào danh sách

    def eta():
        n, i = state["n"], state["i"]
        if not state["times"] or i >= n:
            return ""
        avg = sum(state["times"]) / len(state["times"])
        left = max(0.0, avg * (n - i - state["frac"]))
        return f"  ·  còn khoảng {fmt_s(left)}"

    def poll():
        try:
            while True:
                k, d = q.get_nowait()
                if k.startswith("upd_"):
                    us, paint_ = state["upd"]
                    if k == "upd_info":
                        us["busy"] = False
                        us["info"] = d
                        if d:
                            paint_(f"Cập nhật lên {d[0]}", True)
                        else:
                            paint_(f"Đang dùng bản mới nhất ({VERSION})")
                    elif k == "upd_fail":
                        us["busy"] = False
                        paint_("Kiểm tra cập nhật")
                    elif k == "upd_prog":
                        a, b = d
                        paint_(f"Đang tải {a * 100 // b}%" if b else f"Đang tải {a >> 20} MB", True)
                    elif k == "upd_err":
                        us["busy"] = False
                        paint_("Cập nhật lỗi, bấm thử lại", True)
                        v_stat.set(f"Tải bản mới lỗi: {d}")
                    elif k == "upd_ready":
                        paint_("Đang mở bản mới...", True)
                        try:
                            apply_update(d)
                            root.after(300, lambda: (root.destroy(), os._exit(0)))
                        except Exception as e:
                            us["busy"] = False
                            v_stat.set(f"Không thay được bản mới: {e}")
                    continue
                if k == "start":
                    state.update(n=d, i=0, frac=0.0)
                    state["rows"].clear()
                    if d == 0:
                        v_stat.set("Không có file nào để đổi.")
                    else:
                        v_stat.set(f"Đang chuẩn bị {d} file...")
                elif k == "ai":
                    dev, err = d
                    if dev:
                        v_dev.set(f"AI: chạy trên {'card đồ họa' if dev == 'GPU' else 'CPU'}")
                        chip.configure(fg=C["ok"] if dev == "GPU" else C["muted"])
                    else:
                        v_dev.set("AI lỗi, dùng cách phóng thường")
                        chip.configure(fg=C["err"])
                elif k == "begin":
                    i, n, src = d
                    it = state["run_items"][i - 1] if i - 1 < len(state["run_items"]) else None
                    iid = it["iid"] if it else tv.insert("", "end", text="  " + src.name, values=("", "", "", ""))
                    tv.item(iid, tags=("run",))
                    tv.set(iid, "st", "Đang đổi")
                    state["rows"][i] = iid
                    tv.see(iid)
                    state["frac"] = 0.0
                    v_stat.set(f"Đang đổi {src.name}")
                    v_cnt.set(f"{i - 1}/{n} ảnh{eta()}")
                    draw_bar()
                elif k == "tile":
                    i, n, a, b = d
                    state["frac"] = a / max(1, b)
                    iid = state["rows"].get(i)
                    if iid:
                        tv.set(iid, "st", f"AI {round(100 * state['frac'])}%")
                    v_cnt.set(f"{i - 1}/{n} ảnh{eta()}")
                    draw_bar()
                elif k == "ok":
                    i, n, src, dst, size, how, sec = d
                    state["i"], state["frac"] = i, 0.0
                    state["times"].append(sec)
                    iid = state["rows"].get(i)
                    if src.suffix.lower() == ".pdf" and str(how).endswith("ra JPG"):
                        sz = f"{size[0]}×{size[1]} mỗi trang"
                    elif src.suffix.lower() == ".pdf" and str(how).endswith("trang") and str(how).startswith("Tách"):
                        sz = f"{size[0]} file PDF"
                    elif src.suffix.lower() == ".pdf" and str(how).startswith("Tách"):
                        sz = f"lớn nhất {size[0]}×{size[1]}" if size[0] else "không có ảnh"
                    elif src.suffix.lower() == ".pdf":
                        sz = f"{size[0]}×{size[1]} (trang cuối)"
                    else:
                        try:
                            with Image.open(src) as im0:
                                s0 = im0.size
                                if im0.getexif().get(0x0112) in (5, 6, 7, 8):
                                    s0 = (s0[1], s0[0])
                            sz = f"{s0[0]}×{s0[1]} → {size[0]}×{size[1]}" if tuple(s0) != tuple(size) else f"{size[0]}×{size[1]}"
                        except Exception:
                            sz = f"{size[0]}×{size[1]}"
                    hw = {"AI GPU": "AI (card)", "AI CPU": "AI (CPU)", "Lanczos": "Thường", None: "Không phóng"}.get(how, how)
                    if iid:
                        tv.item(iid, values=(sz, hw, f"{sec:.1f} s", "Xong"), tags=("ok",))
                        row_dst[iid] = dst
                    if i - 1 < len(state["run_items"]):
                        state["run_items"][i - 1]["status"] = "done"
                    v_cnt.set(f"{i}/{n} ảnh{eta()}")
                    draw_bar()
                elif k == "err":
                    i, n, src, msg = d
                    state["i"], state["frac"] = i, 0.0
                    iid = state["rows"].get(i)
                    if iid:
                        tv.set(iid, "st", "Đã dừng" if msg == "đã dừng" else "Lỗi")
                        tv.item(iid, tags=("err",))
                    if i - 1 < len(state["run_items"]):
                        state["run_items"][i - 1]["status"] = "wait" if msg == "đã dừng" else "done"
                    draw_bar()
                elif k == "done":
                    ok, fail, outdirs = d[:3]
                    stopped = len(d) > 3
                    for o in outdirs:
                        if o not in state["outdirs"]:
                            state["outdirs"].insert(0, o)
                    total = time.time() - state["t0"]
                    if stopped:
                        v_stat.set(f"Đã dừng. Xong {ok} ảnh.")
                    elif ok or fail:
                        v_stat.set(f"Xong {ok} ảnh" + (f", lỗi {fail}" if fail else "") + f" trong {fmt_s(total)}. Ảnh gốc giữ nguyên.")
                    v_cnt.set(f"{state['i']}/{state['n']} ảnh" if state["n"] else "")
                    if state["n"]:
                        state["frac"] = 0.0
                        draw_bar()
                    for it in state["run_items"]:
                        if it["status"] == "run":  # dừng trước khi tới lượt: đưa về chờ
                            it["status"] = "wait"
                            tv.set(it["iid"], "st", "Chờ")
                            tv.item(it["iid"], tags=("wait",))
                        elif it["status"] == "wait":
                            tv.set(it["iid"], "st", "Chờ")
                            tv.item(it["iid"], tags=("wait",))
                    state["queue"] = [it for it in state["queue"] if it["status"] != "done"]
                    state["run_items"] = []
                    b_open.set_enabled(bool(state["outdirs"]))
                    b_stop.set_enabled(False)
                    b_clear.set_enabled(True)
                    state["busy"] = False
                    refresh_go()
                    if waiting() and not stopped:
                        v_cnt.set(f"{len(waiting())} file đang chờ, bấm Chuyển đổi")
                    if ok and cfg.get("open_after") and not stopped:
                        open_out()
        except queue.Empty:
            pass
        root.after(60, poll)

    def pick(_e=None):
        if state["busy"]:
            return
        pat = " ".join("*" + e for e in sorted(exts_for(True)))
        fs = filedialog.askopenfilenames(title="Chọn ảnh", filetypes=[("Ảnh", pat), ("Tất cả", "*.*")])
        if fs:
            start(root.tk.splitlist(fs) if isinstance(fs, str) else fs)

    def pick_dir(_e=None):
        if state["busy"]:
            return
        d = filedialog.askdirectory(title="Chọn thư mục ảnh")
        if d:
            start([d])

    dz.bind("<Button-1>", pick)
    dz.bind("<Return>", pick)
    root.bind("<Control-o>", pick)
    root.bind("<Control-O>", pick_dir)
    root.bind("<Escape>", lambda e: stop())
    root.bind("<Control-Return>", convert)
    tv.bind("<Delete>", remove_selected)

    if win:
        try:
            root.update_idletasks()
            state["hwnd"] = hook_dropfiles(root, lambda files: start(files))
            dnd = True
        except Exception as e:
            v_stat.set(f"Không bật được kéo thả ({e}). Bấm vào khung để chọn ảnh.")
    elif dnd:
        def on_drop(e):
            dz_state["hover"] = False
            draw_dz()
            start(root.tk.splitlist(e.data))
            return e.action

        def on_enter(e):
            dz_state["hover"] = True
            draw_dz()
            return e.action

        def on_leave(e):
            dz_state["hover"] = False
            draw_dz()
            return e.action
        for w in (root, dz):
            w.drop_target_register(DND_FILES)
            w.dnd_bind("<<Drop>>", on_drop)
            w.dnd_bind("<<DropEnter>>", on_enter)
            w.dnd_bind("<<DropLeave>>", on_leave)
    dz.bind("<Enter>", lambda e: (dz_state.update(hover=True), draw_dz()))
    dz.bind("<Leave>", lambda e: (dz_state.update(hover=False), draw_dz()))

    upd_state = {"info": None, "busy": False}
    frozen_win = win and getattr(sys, "frozen", False)

    def upd_paint(text, primary=False):
        upd.configure(text=text, bg=C["acc"] if primary else C["card"], fg=C["acc_text"] if primary else C["muted"])

    def upd_check(manual=False):
        if upd_state["busy"]:
            return
        upd_state["busy"] = True
        upd_paint("Đang kiểm tra cập nhật...")

        def work():
            try:
                q.put(("upd_info", check_update()))
            except Exception as e:
                q.put(("upd_fail", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def upd_click(_e=None):
        if upd_state["busy"]:
            return
        info = upd_state["info"]
        if not info:
            upd_check(True)
            return
        if state["busy"]:
            v_stat.set("Đang đổi ảnh. Đợi xong hoặc bấm Dừng rồi cập nhật.")
            return
        if not frozen_win:
            v_stat.set("Cập nhật tự động chỉ chạy ở bản exe trên Windows.")
            return
        upd_state["busy"] = True
        ver, url, size = info

        def work():
            try:
                new = download_update(url, size, lambda a, b: q.put(("upd_prog", (a, b))))
                q.put(("upd_ready", new))
            except Exception as e:
                q.put(("upd_err", str(e)))
        threading.Thread(target=work, daemon=True).start()
        upd_paint(f"Đang tải bản {ver}...", True)
    upd.bind("<Button-1>", upd_click)

    def show_help(_e=None):
        if getattr(root, "_help", None) and root._help.winfo_exists():
            root._help.lift()
            return
        w = tk.Toplevel(root, bg=C["bg"])
        root._help = w
        w.title("Hướng dẫn sử dụng")
        w.geometry(f"{px(560)}x{px(600)}")
        w.transient(root)
        tx = tk.Text(w, bg=C["bg"], fg=C["text"], relief="flat", wrap="word", padx=px(22), pady=px(18),
                     highlightthickness=0, font=F(10), spacing1=px(2), spacing3=px(4), cursor="arrow")
        tx.tag_configure("h", font=F(12, True), foreground=C["acc"], spacing1=px(12), spacing3=px(4))
        tx.tag_configure("t", font=F(15, True), foreground=C["text"])
        tx.tag_configure("m", foreground=C["muted"])
        tx.tag_configure("li", lmargin1=px(4), lmargin2=px(18))
        tx.insert("end", f"{APP_NAME} {VERSION}\n", "t")
        tx.insert("end", f"Công cụ ảnh của {COMPANY}\n", "m")
        tx.insert("end", "Đổi ảnh sang JPG, phóng 4K bằng AI, ảnh gốc giữ nguyên.\n", "m")
        for title, items in HELP:
            tx.insert("end", title + "\n", "h")
            for it in items:
                tx.insert("end", "•  " + it + "\n", "li")
        tx.configure(state="disabled")
        tx.pack(fill="both", expand=True)
        w.bind("<Escape>", lambda e: w.destroy())
    hlp.bind("<Button-1>", show_help)
    hlp.bind("<Enter>", lambda e: hlp.configure(fg=C["text"]))
    hlp.bind("<Leave>", lambda e: hlp.configure(fg=C["muted"]))
    root.bind("<F1>", show_help)
    state["upd"] = (upd_state, upd_paint)

    def on_close():
        if state["busy"]:
            state["cancel"].set()
            v_stat.set("Đang dừng để thoát...")
            t_end = time.time() + 8

            def wait():
                if state["busy"] and time.time() < t_end:
                    root.after(100, wait)
                else:
                    root.destroy()
            root.after(100, wait)
        else:
            root.destroy()
    root.protocol("WM_DELETE_WINDOW", on_close)
    root.after(60, poll)
    if initial_paths:
        root.after(400, lambda: start(initial_paths))
    if os.environ.get("CJ_NO_UPDATE_CHECK"):
        upd_paint("Kiểm tra cập nhật")
    else:
        root.after(1200, upd_check)
    root._cj = {"help": show_help, "convert": convert, "add": add, "start": start, "state": state, "v_stat": v_stat, "v_cnt": v_cnt, "tv": tv, "stop": stop}
    return root


def droptest(folder, out):
    """Kiểm thử kéo thả Windows: thả (WM_DROPFILES giả) -> vào danh sách chờ -> bấm Chuyển đổi
    -> thả lại đúng các file đó -> Chuyển đổi lần hai. Ghi kết quả ra file."""
    os.environ["CJ_NO_UPDATE_CHECK"] = "1"
    root = build_gui([])
    cj = root._cj
    lines = []
    t_end = time.time() + 400
    files = sorted(str(p) for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() != ".pdf")[:2] \
        + [str(Path(folder) / "sub")]
    step = {"n": 0}

    def drop():
        post_fake_drop(cj["state"]["hwnd"], files)

    def go():
        lines.append(f"hwnd={cj['state'].get('hwnd')}")
        lines.append("drop " + " | ".join(Path(f).name for f in files))
        drop()
        root.after(1500, after_drop)

    def after_drop():
        stt = cj["state"]
        wq = [it for it in stt["queue"] if it["status"] == "wait"]
        lines.append(f"round{step['n'] + 1} queued={len(wq)} busy={stt['busy']}")
        cj["convert"]()
        root.after(1000, wait_done)

    def wait_done():
        stt = cj["state"]
        if stt["busy"] and time.time() < t_end:
            root.after(500, wait_done)
            return
        step["n"] += 1
        lines.append(f"round{step['n']} n={stt['n']} i={stt['i']} stat={cj['v_stat'].get()}")
        if step["n"] == 1:
            drop()
            root.after(1500, after_drop)
            return
        lines.append("jpg=" + ",".join(sorted(p.name for p in Path(folder).rglob('JPG/*.jpg'))))
        Path(out).write_text("\n".join(lines), encoding="utf-8")
        root.destroy()
    root.after(1500, go)
    root.mainloop()


def shot(folder, png, wait=120):
    """Kiểm thử giao diện: đổi ảnh trong thư mục rồi chụp cửa sổ ra file png."""
    os.environ["CJ_NO_UPDATE_CHECK"] = "1"
    root = build_gui([folder])
    root.after(900, root._cj["convert"])
    t_end = time.time() + wait

    def check():
        if (not root._cj["state"]["busy"] and root._cj["state"]["n"]) or time.time() > t_end:
            root.update()
            time.sleep(0.5)
            root.update()
            try:
                from PIL import ImageGrab
                x, y = root.winfo_rootx(), root.winfo_rooty()
                ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height()),
                               all_screens=True).save(png)
            except Exception as e:
                Path(png + ".txt").write_text(str(e), encoding="utf-8")
            root.destroy()
            return
        root.after(500, check)
    root.after(1500, check)
    root.mainloop()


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
    def em(k, d):
        if k == "tile":
            return
        lines.append(f"{k} {d if k != 'ok' else (d[2].name, d[3].name, d[4], d[5], round(d[6], 2))}")
    run_jobs([folder], 90, True, True, em, pdf_mode=os.environ.get("CJ_PDF_MODE", "white"))
    (folder / "selftest.txt").write_text("\n".join(lines), encoding="utf-8")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2])
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--updatetest":
        lines = []
        try:
            global VERSION
            VERSION = "0.0"  # giả làm bản cũ
            info = check_update()
            lines.append(f"info {info}")
            new = download_update(info[1], info[2], lambda a, b: None)
            lines.append(f"downloaded {new.stat().st_size}")
            apply_update(new)
            lines.append("applied")
        except Exception as e:
            lines.append(f"error {e}")
        Path(sys.argv[2]).write_text("\n".join(lines), encoding="utf-8")
        os._exit(0)
    if len(sys.argv) == 4 and sys.argv[1] == "--droptest":
        droptest(sys.argv[2], sys.argv[3])
        os._exit(0)
    if len(sys.argv) == 4 and sys.argv[1] == "--shot":
        shot(sys.argv[2], sys.argv[3])
        os._exit(0)
    root = build_gui(sys.argv[1:])
    root.mainloop()
    try:
        if sys.stdout:
            sys.stdout.flush()
    except Exception:
        pass
    os._exit(0)  # thoát gọn, không chờ luồng AI


if __name__ == "__main__":
    main()
