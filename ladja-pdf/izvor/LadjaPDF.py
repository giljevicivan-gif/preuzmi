# -*- coding: utf-8 -*-
"""
Lađa PDF — čitač i uređivač PDF-a (zamjena za Adobe Reader)
Autor: Ivan Giljević (uz pomoć Claudea)

Potrebno:  pip install pymupdf
Opcionalno (drag & drop na Windowsima):  pip install windnd

Pokretanje:  python LadjaPDF.py [datoteka.pdf ...]
"""

import os
import re
import sys
import json
import time
import zipfile
import hashlib
import threading
import shutil
import tempfile
import subprocess
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog, colorchooser

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
    except ImportError:
        r = tk.Tk(); r.withdraw()
        messagebox.showerror("Lađa PDF", "Nedostaje PyMuPDF.\n\nPokreni u terminalu:\n  pip install pymupdf")
        sys.exit(1)

APP = "Lađa PDF"
VERZIJA = "dev"   # GitHub Actions ovdje upisuje broj verzije kod izgradnje
NADOGRADNJA_URL = "https://raw.githubusercontent.com/giljevicivan-gif/preuzmi/main/ladja-pdf/verzija.json"
CONFIG = os.path.join(os.path.expanduser("~"), ".ladja_pdf.json")
GAP = 14

# ---------------------------------------------------------------- boje / tema
BOJE = {
    "bg": "#1f2430", "panel": "#272d3b", "panel2": "#2f3647", "fg": "#e6e9ef",
    "muted": "#9aa3b5", "accent": "#2e8bc0", "accent2": "#f0a030",
    "canvas": "#3a4152", "sel": "#2e8bc0",
}
OZNAKE_BOJE = {"Žuta": (1, 0.93, 0.2), "Zelena": (0.4, 0.9, 0.4), "Plava": (0.4, 0.75, 1),
               "Ružičasta": (1, 0.5, 0.75), "Crvena": (0.9, 0.15, 0.15), "Crna": (0, 0, 0)}

ALATI = [
    ("ruka", "✋", "Ruka — pomicanje, linkovi, popunjavanje obrazaca (H)"),
    ("tekst", "𝐈", "Odabir teksta — povuci za kopiranje (T)"),
    ("highlight", "🖍", "Označi tekst (marker)"),
    ("underline", "U̲", "Podcrtaj tekst"),
    ("strike", "S̶", "Precrtaj tekst"),
    ("note", "🗨", "Ljepljiva bilješka"),
    ("freetext", "T", "Tekstni okvir — piši po stranici"),
    ("ink", "✎", "Slobodno crtanje"),
    ("rect", "▭", "Pravokutnik"),
    ("circle", "◯", "Krug / elipsa"),
    ("arrow", "➝", "Strelica"),
    ("sign", "✍", "Potpis — klikni gdje ga želiš staviti"),
    ("stamp", "⎔", "Pečat (ODOBRENO, PLAĆENO...)"),
    ("eraser", "⌫", "Gumica — klikni na bilješku za brisanje"),
]
PECATI = ["ODOBRENO", "PLAĆENO", "ODBIJENO", "PRIMLJENO", "KOPIJA", "POVJERLJIVO", "NACRT", "HITNO"]


def load_cfg():
    try:
        with open(CONFIG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cfg(cfg):
    try:
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def parse_range(txt, n):
    """'1-3, 5, 8-' -> [0,1,2,4,7,...]"""
    out = []
    for part in txt.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            a = int(a) if a.strip() else 1
            b = int(b) if b.strip() else n
            rng = range(a, b + 1) if a <= b else range(a, b - 1, -1)
            out += [i - 1 for i in rng]
        else:
            out.append(int(part) - 1)
    out = [i for i in out if 0 <= i < n]
    if not out:
        raise ValueError("prazan raspon")
    return out


_FONT_CACHE = {}


def unicode_font(bold=False):
    """Putanja do TTF fonta s č ć ž š đ (Arial na Windowsima, DejaVu na Linuxu) ili None."""
    if bold in _FONT_CACHE:
        return _FONT_CACHE[bold]
    windir = os.environ.get("WINDIR", r"C:\Windows")
    cands = ([os.path.join(windir, "Fonts", f) for f in (("arialbd.ttf", "segoeuib.ttf", "calibrib.ttf") if bold
                                                           else ("arial.ttf", "segoeui.ttf", "calibri.ttf"))] +
             ["/usr/share/fonts/truetype/dejavu/" + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
              "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"])
    path = next((c for c in cands if os.path.isfile(c)), None)
    _FONT_CACHE[bold] = path
    return path


def text_kw(bold=False):
    """Argumenti za page.insert_text i funkcija za širinu teksta."""
    path = unicode_font(bold)
    if path:
        f = fitz.Font(fontfile=path)
        return {"fontname": "LadjaB" if bold else "LadjaR", "fontfile": path}, f.text_length
    name = "hebo" if bold else "helv"
    return {"fontname": name}, lambda txt, fontsize: fitz.get_text_length(txt, fontname=name, fontsize=fontsize)


def hexcol(rgb):
    return "#%02x%02x%02x" % tuple(int(c * 255) for c in rgb)


class Tooltip:
    def __init__(self, w, text):
        self.w, self.text, self.tip = w, text, None
        w.bind("<Enter>", self.show)
        w.bind("<Leave>", self.hide)

    def show(self, _=None):
        if self.tip:
            return
        x = self.w.winfo_rootx() + 10
        y = self.w.winfo_rooty() + self.w.winfo_height() + 4
        self.tip = t = tk.Toplevel(self.w)
        t.wm_overrideredirect(True)
        t.wm_geometry(f"+{x}+{y}")
        tk.Label(t, text=self.text, bg="#111", fg="#fff", padx=6, pady=3,
                 font=("Segoe UI", 9)).pack()

    def hide(self, _=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None


# ====================================================================== TAB
class DocTab:
    """Jedan otvoreni dokument (jedna kartica)."""

    def __init__(self, app, doc, path):
        self.app, self.doc, self.path = app, doc, path
        self.zoom = 1.0
        self.fit = "width"
        self.modified = False
        self.layout = []          # (x0, y0, w, h) po stranici u koordinatama platna
        self.items, self.photos = {}, {}
        self.thumb_items, self.thumb_photos, self.thumb_layout = {}, {}, []
        self.hits, self.hit_idx = [], -1
        self.sel_lines = []        # [(pno, rect)]
        self.sel_text = ""
        self.undo = []             # [(pno, xref)]
        self.drag = None
        self.cur_page = 0
        self.structural = False    # brisanje/umetanje/premještanje stranica -> potpuno spremanje
        self.password = None
        self._render_job = None
        self.build()

    # ----------------------------------------------------------- izgled
    def build(self):
        a = self.app
        self.frame = ttk.Frame(a.nb)
        pw = ttk.PanedWindow(self.frame, orient="horizontal")
        pw.pack(fill="both", expand=True)

        # bočna traka
        self.side = ttk.Notebook(pw, width=190)
        tf = ttk.Frame(self.side)
        self.tcanvas = tk.Canvas(tf, bg=BOJE["panel"], highlightthickness=0, width=180)
        tsb = ttk.Scrollbar(tf, orient="vertical", command=self.tcanvas.yview)
        self.tcanvas.configure(yscrollcommand=lambda *x: (tsb.set(*x), self.schedule_thumbs()))
        tsb.pack(side="right", fill="y")
        self.tcanvas.pack(fill="both", expand=True)
        self.tcanvas.bind("<Button-1>", self.thumb_click)
        self.tcanvas.bind("<Configure>", lambda e: self.layout_thumbs())
        self._bind_wheel(self.tcanvas, self.tcanvas)
        self.side.add(tf, text="Stranice")

        of = ttk.Frame(self.side)
        self.toc = ttk.Treeview(of, show="tree", selectmode="browse")
        osb = ttk.Scrollbar(of, orient="vertical", command=self.toc.yview)
        self.toc.configure(yscrollcommand=osb.set)
        osb.pack(side="right", fill="y")
        self.toc.pack(fill="both", expand=True)
        self.toc.bind("<<TreeviewSelect>>", self.toc_click)
        self.side.add(of, text="Sadržaj")

        af = ttk.Frame(self.side)
        self.annlist = tk.Listbox(af, bg=BOJE["panel"], fg=BOJE["fg"], bd=0, highlightthickness=0,
                                  selectbackground=BOJE["sel"], font=("Segoe UI", 9), activestyle="none")
        asb = ttk.Scrollbar(af, orient="vertical", command=self.annlist.yview)
        self.annlist.configure(yscrollcommand=asb.set)
        asb.pack(side="right", fill="y")
        self.annlist.pack(fill="both", expand=True)
        self.annlist.bind("<Double-Button-1>", self.ann_click)
        self.annlist.bind("<Delete>", self.ann_delete)
        self.side.add(af, text="Bilješke")
        pw.add(self.side, weight=0)

        # glavno platno
        mf = ttk.Frame(pw)
        self.canvas = tk.Canvas(mf, bg=BOJE["canvas"], highlightthickness=0, cursor="arrow")
        self.vsb = ttk.Scrollbar(mf, orient="vertical", command=self.canvas.yview)
        self.hsb = ttk.Scrollbar(mf, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self._on_yscroll, xscrollcommand=self._on_xscroll)
        self.vsb.pack(side="right", fill="y")
        self.hsb.pack(side="bottom", fill="x")
        self.canvas.pack(fill="both", expand=True)
        pw.add(mf, weight=1)
        self.pw = pw

        c = self.canvas
        c.bind("<Configure>", self.on_resize)
        c.bind("<ButtonPress-1>", self.on_press)
        c.bind("<B1-Motion>", self.on_motion)
        c.bind("<ButtonRelease-1>", self.on_release)
        c.bind("<Motion>", self.on_hover)
        c.bind("<Double-Button-1>", self.on_double)
        c.bind("<Button-3>", self.on_right)
        self._bind_wheel(c, c, zoomable=True)

        self.fill_toc()
        self.refresh_annlist()

    def _bind_wheel(self, widget, target, zoomable=False):
        def wheel(e):
            d = -1 if (getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0) else 1
            if zoomable and (e.state & 0x0004):
                self.set_zoom(self.zoom * (1.1 if d < 0 else 1 / 1.1))
            elif e.state & 0x0001:
                target.xview_scroll(d * 3, "units")
            else:
                target.yview_scroll(d * 3, "units")
            return "break"
        widget.bind("<MouseWheel>", wheel)
        widget.bind("<Button-4>", wheel)
        widget.bind("<Button-5>", wheel)

    def _on_yscroll(self, *a):
        self.vsb.set(*a)
        self.schedule_render()

    def _on_xscroll(self, *a):
        self.hsb.set(*a)

    @property
    def title(self):
        name = os.path.basename(self.path) if self.path else "Bez naslova.pdf"
        return ("● " if self.modified else "") + name

    def set_modified(self, v=True):
        self.modified = v
        self.app.update_tab_title(self)

    # ----------------------------------------------------------- raspored
    def compute_fit(self):
        cw = max(self.canvas.winfo_width(), 200) - 2 * GAP
        ch = max(self.canvas.winfo_height(), 200) - 2 * GAP
        r = self.doc[self.cur_page].rect if self.doc.page_count else fitz.Rect(0, 0, 595, 842)
        if self.fit == "width":
            return cw / r.width
        if self.fit == "page":
            return min(cw / r.width, ch / r.height)
        return self.zoom

    def relayout(self, keep=True):
        c = self.canvas
        anchor = None
        if keep and self.layout:
            top = c.canvasy(0)
            p = self.cur_page
            x0, y0, w, h = self.layout[p]
            anchor = (p, (top - y0) / h if h else 0)
        if self.fit:
            self.zoom = max(0.1, min(8.0, self.compute_fit()))
        # najviše ~25 milijuna točaka po stranici (A4 do ~600%, velike nacrte manje)
        biggest = max((p.rect.width * p.rect.height for p in self.doc), default=1)
        self.zoom = min(self.zoom, max(0.1, (25e6 / biggest) ** 0.5))
        cw = max(c.winfo_width(), 200)
        y = GAP
        self.layout = []
        maxw = 0
        for i in range(self.doc.page_count):
            r = self.doc[i].rect
            w, h = r.width * self.zoom, r.height * self.zoom
            maxw = max(maxw, w)
            self.layout.append([0, y, w, h])
            y += h + GAP
        total_w = max(cw, maxw + 2 * GAP)
        for L in self.layout:
            L[0] = (total_w - L[2]) / 2
        c.delete("all")
        self.items.clear(); self.photos.clear()
        for i, (x0, y0, w, h) in enumerate(self.layout):
            c.create_rectangle(x0 + 3, y0 + 3, x0 + w + 3, y0 + h + 3, fill="#1a1e27", outline="", tags="shadow")
            c.create_rectangle(x0, y0, x0 + w, y0 + h, fill="white", outline="#555", tags="bg")
        c.configure(scrollregion=(0, 0, total_w, y))
        self.total_h = y
        if anchor:
            p, frac = anchor
            self.scroll_to_y(self.layout[p][1] + frac * self.layout[p][3])
        self.app.update_zoom_label()
        self.render_visible()

    def scroll_to_y(self, y):
        if self.total_h > 0:
            self.canvas.yview_moveto(max(0, y) / self.total_h)

    def on_resize(self, e=None):
        if self._render_job:
            self.canvas.after_cancel(self._render_job)
        self._render_job = self.canvas.after(120, lambda: self.relayout(keep=bool(self.layout)))

    def schedule_render(self):
        if getattr(self, "_rv", None):
            return
        self._rv = self.canvas.after(30, self._do_render)

    def _do_render(self):
        self._rv = None
        self.render_visible()

    # ----------------------------------------------------------- iscrtavanje
    def render_page_pix(self, pno, zoom):
        page = self.doc[pno]
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), annots=True, alpha=False)
        if self.app.night.get():
            pix.invert_irect(pix.irect)
        return tk.PhotoImage(data=pix.tobytes("ppm"))

    def visible_pages(self, margin=1):
        if not self.layout:
            return []
        c = self.canvas
        top, bot = c.canvasy(0), c.canvasy(c.winfo_height())
        vis = [i for i, (x0, y0, w, h) in enumerate(self.layout) if y0 < bot and y0 + h > top]
        if not vis:
            return []
        lo, hi = max(0, vis[0] - margin), min(len(self.layout) - 1, vis[-1] + margin)
        return list(range(lo, hi + 1))

    def render_visible(self):
        if not self.layout:
            return
        c = self.canvas
        need = set(self.visible_pages(margin=0 if self.zoom > 3 else 1))
        for i in list(self.items):
            if i not in need:
                c.delete(self.items.pop(i))
                self.photos.pop(i, None)
        for i in sorted(need):
            if i not in self.items:
                x0, y0, w, h = self.layout[i]
                try:
                    img = self.render_page_pix(i, self.zoom)
                except Exception as ex:
                    print("render error", ex)
                    continue
                self.photos[i] = img
                self.items[i] = c.create_image(x0, y0, image=img, anchor="nw", tags="page")
        self.draw_overlays()
        # trenutna stranica = ona u sredini prozora
        mid = c.canvasy(c.winfo_height() / 2)
        for i, (x0, y0, w, h) in enumerate(self.layout):
            if y0 + h + GAP / 2 >= mid:
                if i != self.cur_page:
                    self.cur_page = i
                    self.highlight_thumb()
                break
        self.app.update_page_label()

    def to_canvas(self, pno, rect):
        """Ne-rotirani PDF rect -> koordinate platna."""
        page = self.doc[pno]
        r = fitz.Rect(rect) * page.rotation_matrix
        x0, y0, w, h = self.layout[pno]
        z = self.zoom
        return (x0 + r.x0 * z, y0 + r.y0 * z, x0 + r.x1 * z, y0 + r.y1 * z)

    def to_pdf(self, pno, cx, cy):
        """Točka na platnu -> ne-rotirana PDF točka."""
        x0, y0, w, h = self.layout[pno]
        page = self.doc[pno]
        return fitz.Point((cx - x0) / self.zoom, (cy - y0) / self.zoom) * page.derotation_matrix

    def disp_rect(self, pno, cx, cy, w, h):
        """Pravokutnik w x h (u točkama, kako ga korisnik vidi) oko točke na platnu -> ne-rotirani PDF rect."""
        x0, y0, _, _ = self.layout[pno]
        dx, dy = (cx - x0) / self.zoom, (cy - y0) / self.zoom
        r = fitz.Rect(dx - w / 2, dy - h / 2, dx + w / 2, dy + h / 2) * self.doc[pno].derotation_matrix
        return r.normalize()

    def page_at(self, cx, cy, clamp=False):
        for i, (x0, y0, w, h) in enumerate(self.layout):
            if y0 - GAP / 2 <= cy <= y0 + h + GAP / 2:
                if clamp or x0 <= cx <= x0 + w:
                    return i
        return None

    def draw_overlays(self):
        c = self.canvas
        c.delete("hit"); c.delete("sel")
        vis = set(self.visible_pages())
        for k, (pno, r) in enumerate(self.hits):
            if pno in vis:
                cur = (k == self.hit_idx)
                c.create_rectangle(*self.to_canvas(pno, r), outline=BOJE["accent2"] if cur else "#e8c000",
                                   width=3 if cur else 1, fill="#ffd400" if cur else "#fff07a",
                                   stipple="gray25", tags="hit")
        for pno, r in self.sel_lines:
            if pno in vis:
                c.create_rectangle(*self.to_canvas(pno, r), outline="", fill="#3399ff",
                                   stipple="gray50", tags="sel")

    def invalidate(self, pno):
        if pno in self.items:
            self.canvas.delete(self.items.pop(pno))
            self.photos.pop(pno, None)
        self.thumb_photos.pop(pno, None)
        if pno in self.thumb_items:
            self.tcanvas.delete(self.thumb_items.pop(pno))
        self.render_visible()
        self.render_thumbs()

    def rerender_all(self):
        for i in list(self.items):
            self.canvas.delete(self.items.pop(i))
        self.photos.clear()
        self.render_visible()
        self.layout_thumbs()

    # ----------------------------------------------------------- sličice
    def layout_thumbs(self):
        tc = self.tcanvas
        tc.delete("all")
        self.thumb_items.clear(); self.thumb_photos.clear()
        tw = max(tc.winfo_width(), 120) - 30
        y = 10
        self.thumb_layout = []
        for i in range(self.doc.page_count):
            r = self.doc[i].rect
            s = tw / r.width
            h = r.height * s
            x0 = 15
            self.thumb_layout.append((x0, y, tw, h, s))
            tc.create_rectangle(x0, y, x0 + tw, y + h, fill="white", outline="#666", tags=("tbg", f"tb{i}"))
            tc.create_text(x0 + tw / 2, y + h + 9, text=str(i + 1), fill=BOJE["muted"], font=("Segoe UI", 8))
            y += h + 26
        tc.configure(scrollregion=(0, 0, tw + 30, y))
        self.highlight_thumb()
        self.render_thumbs()

    def schedule_thumbs(self):
        if getattr(self, "_tj", None):
            return
        self._tj = self.tcanvas.after(60, self._do_thumbs)

    def _do_thumbs(self):
        self._tj = None
        self.render_thumbs()

    def render_thumbs(self):
        tc = self.tcanvas
        if not self.thumb_layout:
            return
        top, bot = tc.canvasy(0), tc.canvasy(tc.winfo_height())
        for i, (x0, y0, w, h, s) in enumerate(self.thumb_layout):
            if y0 + h < top - 200 or y0 > bot + 200:
                continue
            if i in self.thumb_items:
                continue
            try:
                pix = self.doc[i].get_pixmap(matrix=fitz.Matrix(s, s), annots=True, alpha=False)
                if self.app.night.get():
                    pix.invert_irect(pix.irect)
                img = tk.PhotoImage(data=pix.tobytes("ppm"))
            except Exception:
                continue
            self.thumb_photos[i] = img
            self.thumb_items[i] = tc.create_image(x0, y0, image=img, anchor="nw")
        tc.tag_raise("thl")

    def highlight_thumb(self):
        tc = self.tcanvas
        tc.delete("thl")
        if self.cur_page < len(self.thumb_layout):
            x0, y0, w, h, s = self.thumb_layout[self.cur_page]
            tc.create_rectangle(x0 - 4, y0 - 4, x0 + w + 4, y0 + h + 4, outline=BOJE["accent"], width=3, tags="thl")
            t, b = tc.canvasy(0), tc.canvasy(tc.winfo_height())
            if (y0 < t or y0 + h > b) and tc.bbox("all"):
                total = tc.bbox("all")[3]
                tc.yview_moveto(max(0, y0 - 30) / max(total, 1))

    def thumb_click(self, e):
        y = self.tcanvas.canvasy(e.y)
        for i, (x0, y0, w, h, s) in enumerate(self.thumb_layout):
            if y0 - 8 <= y <= y0 + h + 18:
                self.goto(i)
                return

    # ----------------------------------------------------------- sadržaj / bilješke
    def fill_toc(self):
        self.toc.delete(*self.toc.get_children())
        parents = {0: ""}
        try:
            toc = self.doc.get_toc()
        except Exception:
            toc = []
        for lvl, title, page, *_ in toc:
            par = parents.get(lvl - 1, "")
            iid = self.toc.insert(par, "end", text=title, values=(page,), open=lvl == 1)
            parents[lvl] = iid
        if not toc:
            self.toc.insert("", "end", text="(dokument nema sadržaj)", values=(0,))

    def toc_click(self, e=None):
        s = self.toc.selection()
        if s:
            v = self.toc.item(s[0], "values")
            if v and int(v[0]) > 0:
                self.goto(int(v[0]) - 1)

    TIPOVI = {"Highlight": "Označeno", "Underline": "Podcrtano", "StrikeOut": "Precrtano",
              "Text": "Bilješka", "FreeText": "Tekst", "Ink": "Crtež", "Square": "Pravokutnik",
              "Circle": "Krug", "Line": "Linija", "Stamp": "Pečat", "Squiggly": "Valovito",
              "Polygon": "Poligon", "PolyLine": "Linija", "FileAttachment": "Privitak"}

    MARKUP = ("Highlight", "Underline", "StrikeOut", "Squiggly")

    def _page_ann_entries(self, p):
        out, tp = [], None
        for an in p.annots() or []:
            t = an.type[1]
            if t in ("Popup", "Link", "Widget"):
                continue
            txt = (an.info.get("content") or "").replace("\n", " ")
            if not txt and t in self.MARKUP:
                try:
                    if tp is None:
                        tp = p.get_textpage()
                    txt = p.get_textbox(an.rect, textpage=tp).replace("\n", " ")
                except Exception:
                    txt = ""
            out.append((f"Str. {p.number + 1} · {self.TIPOVI.get(t, t)}  {txt[:40]}", (p.number, an.xref)))
        return out

    def refresh_annlist(self, pno=None):
        """pno=None: sve stranice (u malim koracima, bez zamrzavanja); inače samo ta stranica."""
        if pno is not None and hasattr(self, "ann_cache"):
            try:
                self.ann_cache[pno] = self._page_ann_entries(self.doc[pno])
            except Exception:
                pass
            self._fill_annlist()
            return
        self.ann_cache = {}
        self._ann_gen = getattr(self, "_ann_gen", 0) + 1
        gen, n = self._ann_gen, self.doc.page_count

        def step(i):
            if gen != self._ann_gen or self.doc.is_closed:
                return
            t0 = time.time()
            try:
                while i < n and time.time() - t0 < 0.04:
                    self.ann_cache[i] = self._page_ann_entries(self.doc[i])
                    i += 1
            except Exception:
                return
            if i < n:
                self.annlist.after(1, lambda: step(i))
            else:
                self._fill_annlist()
        self._fill_annlist(loading=True)
        step(0)

    def _fill_annlist(self, loading=False):
        try:
            self.annlist.delete(0, "end")
        except tk.TclError:
            return
        self.ann_index = []
        for pno in sorted(self.ann_cache):
            for label, ref in self.ann_cache[pno]:
                self.annlist.insert("end", label)
                self.ann_index.append(ref)
        if loading:
            self.annlist.insert("end", "  (učitavam...)")
        elif not self.ann_index:
            self.annlist.insert("end", "  (nema bilješki)")

    def ann_click(self, e=None):
        s = self.annlist.curselection()
        if s and s[0] < len(self.ann_index):
            pno, xref = self.ann_index[s[0]]
            page = self.doc[pno]          # stranica mora živjeti dok se koristi bilješka (inače pad programa)
            an = page.load_annot(xref)
            if an:
                self.goto(pno, fitz.Rect(an.rect))

    def ann_delete(self, e=None):
        s = self.annlist.curselection()
        if s and s[0] < len(self.ann_index):
            pno, xref = self.ann_index[s[0]]
            page = self.doc[pno]
            an = page.load_annot(xref)
            if an:
                page.delete_annot(an)
                self.after_edit(pno)

    def after_edit(self, pno):
        self.set_modified()
        self.invalidate(pno)
        self.refresh_annlist(pno)

    # ----------------------------------------------------------- navigacija
    def goto(self, pno, rect=None):
        if not self.layout:
            return
        pno = max(0, min(pno, self.doc.page_count - 1))
        y = self.layout[pno][1] - GAP / 2
        if rect is not None:
            x0, y0, x1, y1 = self.to_canvas(pno, rect)
            y = y0 - self.canvas.winfo_height() / 3
            sr = float(self.canvas.cget("scrollregion").split()[2])
            if sr > self.canvas.winfo_width():
                self.canvas.xview_moveto(max(0, x0 - 60) / sr)
        self.scroll_to_y(y)
        self.cur_page = pno
        self.render_visible()
        self.highlight_thumb()

    def set_zoom(self, z, fit=None):
        self.fit = fit
        if not fit:
            self.zoom = max(0.1, min(8.0, z))
        self.relayout()

    # ----------------------------------------------------------- miš
    def on_hover(self, e):
        c = self.canvas
        cx, cy = c.canvasx(e.x), c.canvasy(e.y)
        mode = self.app.tool.get()
        cur = {"ruka": "fleur", "tekst": "xterm", "highlight": "xterm", "underline": "xterm",
               "strike": "xterm", "eraser": "X_cursor"}.get(mode, "crosshair")
        if mode == "ruka":
            cur = "arrow"
            pno = self.page_at(cx, cy)
            if pno is not None:
                pt = self.to_pdf(pno, cx, cy)
                page = self.doc[pno]
                if any(fitz.Rect(l["from"]).contains(pt) for l in page.get_links()):
                    cur = "hand2"
                elif any(w.rect.contains(pt) for w in (page.widgets() or [])):
                    cur = "hand2"
        if c.cget("cursor") != cur:
            c.configure(cursor=cur)
        pno = self.page_at(cx, cy)
        if pno is not None:
            pt = self.to_pdf(pno, cx, cy)
            self.app.coord_lbl.configure(text=f"x {pt.x:.0f}  y {pt.y:.0f} pt")

    def on_press(self, e):
        c = self.canvas
        c.focus_set()
        cx, cy = c.canvasx(e.x), c.canvasy(e.y)
        mode = self.app.tool.get()
        self.drag = {"x": cx, "y": cy, "sx": e.x, "sy": e.y, "moved": False,
                     "pno": self.page_at(cx, cy), "pts": [(cx, cy)], "item": None}
        if mode == "ruka":
            c.scan_mark(e.x, e.y)
        elif mode in ("tekst", "highlight", "underline", "strike"):
            self.sel_lines, self.sel_text = [], ""
            self.draw_overlays()

    def on_motion(self, e):
        if not self.drag:
            return
        c = self.canvas
        d = self.drag
        cx, cy = c.canvasx(e.x), c.canvasy(e.y)
        if abs(e.x - d["sx"]) + abs(e.y - d["sy"]) > 3:
            d["moved"] = True
        mode = self.app.tool.get()
        col = hexcol(self.app.pen_color)
        if mode == "ruka":
            c.scan_dragto(e.x, e.y, gain=1)
            self.schedule_render()
            return
        if d["pno"] is None:
            return
        if d["item"]:
            c.delete(d["item"])
        if mode == "ink" or mode == "sign_draw":
            d["pts"].append((cx, cy))
            if len(d["pts"]) > 1:
                d["item"] = c.create_line(*sum(d["pts"], ()), fill=col,
                                          width=max(1, self.app.width.get() * self.zoom), capstyle="round",
                                          smooth=True, tags="tmp")
        elif mode == "circle":
            d["item"] = c.create_oval(d["x"], d["y"], cx, cy, outline=col, width=2, dash=(4, 2))
        elif mode == "arrow":
            d["item"] = c.create_line(d["x"], d["y"], cx, cy, fill=col, width=2, arrow="last")
        elif mode in ("tekst", "highlight", "underline", "strike"):
            self.select_words(d["pno"], d["x"], d["y"], cx, cy)
            d["item"] = None
        else:
            d["item"] = c.create_rectangle(d["x"], d["y"], cx, cy, outline=col, width=2, dash=(4, 2))

    def select_words(self, pno, x0, y0, x1, y1):
        """Označi riječi između početne i krajnje točke (kao u pravom čitaču)."""
        page = self.doc[pno]
        a = self.to_pdf(pno, x0, y0)
        b = self.to_pdf(pno, x1, y1)
        words = page.get_text("words", sort=True)
        if not words:
            self.sel_lines = []
            self.draw_overlays()
            return

        def idx_at(p):
            best, bd = 0, 1e18
            for k, w in enumerate(words):
                r = fitz.Rect(w[:4])
                if r.contains(p):
                    return k
                dx = max(r.x0 - p.x, 0, p.x - r.x1)
                dy = max(r.y0 - p.y, 0, p.y - r.y1)
                dist = dy * 4 + dx
                if dist < bd:
                    best, bd = k, dist
            return best

        i, j = idx_at(a), idx_at(b)
        if i > j:
            i, j = j, i
        chosen = words[i:j + 1]
        lines, order, texts = {}, [], {}
        for w in chosen:
            key = (w[5], w[6])
            if key not in lines:
                lines[key] = fitz.Rect(w[:4]); order.append(key); texts[key] = []
            else:
                lines[key] |= fitz.Rect(w[:4])
            texts[key].append(w[4])
        self.sel_lines = [(pno, lines[k]) for k in order]
        out, last_block = [], None
        for k in order:
            if last_block is not None and k[0] != last_block:
                out.append("")
            out.append(" ".join(texts[k]))
            last_block = k[0]
        self.sel_text = "\n".join(out)
        self.draw_overlays()

    def on_release(self, e):
        d, self.drag = self.drag, None
        if not d:
            return
        c = self.canvas
        c.delete("tmp")
        if d.get("item"):
            c.delete(d["item"])
        cx, cy = c.canvasx(e.x), c.canvasy(e.y)
        mode = self.app.tool.get()
        pno = d["pno"]

        if mode == "ruka":
            if not d["moved"]:
                self.click_hand(cx, cy)
            return
        if pno is None:
            return
        page = self.doc[pno]
        col = self.app.color if mode in ("highlight", "underline", "strike", "note") else self.app.pen_color
        width = self.app.width.get()
        p1, p2 = self.to_pdf(pno, d["x"], d["y"]), self.to_pdf(pno, cx, cy)
        rect = fitz.Rect(p1, p2).normalize()
        annot = None

        if mode == "tekst":
            if self.sel_text:
                self.app.copy_to_clipboard(self.sel_text)
                self.app.status(f"Kopirano {len(self.sel_text)} znakova u međuspremnik (Ctrl+C)")
            return
        if mode in ("highlight", "underline", "strike"):
            if not self.sel_lines:
                return
            rects = [r for p, r in self.sel_lines]
            fn = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
                  "strike": page.add_strikeout_annot}[mode]
            annot = fn(rects)
            annot.set_colors(stroke=col)
            annot.update()
            self.sel_lines, self.sel_text = [], ""
        elif mode == "note":
            txt = simpledialog.askstring("Bilješka", "Tekst bilješke:", parent=self.app.root)
            if not txt:
                return
            annot = page.add_text_annot(p2, txt, icon="Comment")
            annot.set_colors(stroke=col)
            annot.set_info(title=self.app.cfg.get("autor", "Korisnik"))
            annot.update()
        elif mode == "freetext":
            if rect.width < 15 or rect.height < 10:
                rect = self.disp_rect(pno, cx + 110 * self.zoom, cy + 20 * self.zoom, 220, 40)
            txt = self.app.ask_multiline("Tekstni okvir", "Upiši tekst:")
            if not txt:
                return
            fs = max(9, int(self.app.width.get() * 6))
            annot = page.add_freetext_annot(rect, txt, fontsize=fs, fontname="helv",
                                            text_color=col, rotate=page.rotation)
            annot.update()
        elif mode == "ink":
            pts = [self.to_pdf(pno, x, y) for x, y in d["pts"]]
            if len(pts) < 2:
                return
            annot = page.add_ink_annot([[(p.x, p.y) for p in pts]])
            annot.set_colors(stroke=col)
            annot.set_border(width=width)
            annot.update()
        elif mode in ("rect", "circle"):
            if rect.width < 3 or rect.height < 3:
                return
            annot = page.add_rect_annot(rect) if mode == "rect" else page.add_circle_annot(rect)
            annot.set_colors(stroke=col)
            annot.set_border(width=width)
            annot.update()
        elif mode == "arrow":
            if abs(p1.x - p2.x) + abs(p1.y - p2.y) < 4:
                return
            annot = page.add_line_annot(p1, p2)
            annot.set_colors(stroke=col, fill=col)
            annot.set_border(width=width)
            annot.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_CLOSED_ARROW)
            annot.update()
        elif mode == "sign":
            sig = self.app.get_signature()
            if not sig:
                return
            w, h = 160, 60
            box = fitz.Rect(p2.x - w / 2, p2.y - h / 2, p2.x + w / 2, p2.y + h / 2)
            strokes = []
            for s in sig:
                strokes.append([(box.x0 + x * w, box.y0 + y * h) for x, y in s])
            # zarotiraj potpis da bude uspravan na rotiranoj stranici
            if page.rotation:
                c0 = fitz.Point(p2)
                m = fitz.Matrix(-page.rotation)
                strokes = [[tuple(c0 + (fitz.Point(x, y) - c0) * m) for x, y in s] for s in strokes]
            annot = page.add_ink_annot(strokes)
            annot.set_colors(stroke=(0.05, 0.1, 0.45))
            annot.set_border(width=1.6)
            annot.set_info(title="Potpis")
            annot.update()
        elif mode == "stamp":
            text = self.app.stamp_text.get()
            rect = self.disp_rect(pno, cx, cy, 180, 44)
            red = (0.8, 0.1, 0.1) if text in ("ODBIJENO", "HITNO", "POVJERLJIVO") else (0.1, 0.5, 0.15)
            annot = page.add_freetext_annot(rect, text, fontsize=20, fontname="hebo", text_color=red,
                                            align=fitz.TEXT_ALIGN_CENTER, rotate=page.rotation)
            annot.set_border(width=2.5)
            annot.set_opacity(0.85)
            annot.set_info(title="Pečat")
            annot.update()
        elif mode == "eraser":
            pt = p2
            for an in reversed(list(page.annots() or [])):
                if an.rect.contains(pt) and an.type[1] not in ("Popup", "Link", "Widget"):
                    page.delete_annot(an)
                    self.after_edit(pno)
                    self.app.status("Bilješka obrisana")
                    return
            return
        if annot is not None:
            self.undo.append((pno, annot.xref))
            self.after_edit(pno)

    def on_double(self, e):
        """Dvoklik na bilješku = uredi tekst."""
        c = self.canvas
        cx, cy = c.canvasx(e.x), c.canvasy(e.y)
        pno = self.page_at(cx, cy)
        if pno is None:
            return
        page = self.doc[pno]
        pt = self.to_pdf(pno, cx, cy)
        for an in page.annots() or []:
            if an.rect.contains(pt) and an.type[1] in ("Text", "FreeText", "Highlight", "Square", "Circle", "Ink"):
                old = an.info.get("content", "")
                new = self.app.ask_multiline("Uredi bilješku", "Tekst / komentar:", old)
                if new is not None and new != old:
                    an.set_info(content=new)
                    an.update()
                    self.after_edit(pno)
                return
        if self.app.tool.get() == "tekst":
            # dvoklik = odaberi riječ
            for w in page.get_text("words"):
                if fitz.Rect(w[:4]).contains(pt):
                    self.sel_lines = [(pno, fitz.Rect(w[:4]))]
                    self.sel_text = w[4]
                    self.app.copy_to_clipboard(w[4])
                    self.draw_overlays()
                    return

    def click_hand(self, cx, cy):
        pno = self.page_at(cx, cy)
        if pno is None:
            return
        page = self.doc[pno]
        pt = self.to_pdf(pno, cx, cy)
        for w in page.widgets() or []:
            if w.rect.contains(pt):
                self.edit_widget(pno, w)
                return
        for l in page.get_links():
            if fitz.Rect(l["from"]).contains(pt):
                if l["kind"] == fitz.LINK_URI:
                    if messagebox.askyesno(APP, f"Otvoriti poveznicu?\n\n{l['uri']}"):
                        webbrowser.open(l["uri"])
                elif l["kind"] in (fitz.LINK_GOTO, fitz.LINK_NAMED) and l.get("page", -1) >= 0:
                    self.goto(l["page"])
                elif l["kind"] == fitz.LINK_LAUNCH and l.get("file"):
                    self.app.status("Vanjska datoteka: " + l["file"])
                return

    def edit_widget(self, pno, w):
        t = w.field_type
        name = w.field_label or w.field_name or "Polje"
        try:
            if t == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                on = w.on_state()
                w.field_value = "Off" if w.field_value not in ("Off", "", False, None) else (on or True)
            elif t == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
                w.field_value = w.on_state() or True
            elif t in (fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
                vals = [v if isinstance(v, str) else v[0] for v in (w.choice_values or [])]
                v = self.app.ask_choice(name, vals, w.field_value)
                if v is None:
                    return
                w.field_value = v
            elif t == fitz.PDF_WIDGET_TYPE_TEXT:
                multi = bool(w.field_flags & 4096)
                if multi:
                    v = self.app.ask_multiline(name, name, w.field_value or "")
                else:
                    v = simpledialog.askstring("Obrazac", name + ":", initialvalue=w.field_value or "",
                                               parent=self.app.root)
                if v is None:
                    return
                w.field_value = v
            elif t == fitz.PDF_WIDGET_TYPE_BUTTON:
                return
            else:
                return
            w.update()
        except Exception as ex:
            messagebox.showerror(APP, f"Polje se ne može urediti:\n{ex}")
            return
        self.set_modified()
        self.invalidate(pno)

    def on_right(self, e):
        c = self.canvas
        cx, cy = c.canvasx(e.x), c.canvasy(e.y)
        pno = self.page_at(cx, cy)
        m = tk.Menu(self.app.root, tearoff=0)
        if self.sel_text:
            m.add_command(label="Kopiraj odabrano", command=lambda: self.app.copy_to_clipboard(self.sel_text))
            m.add_command(label="Pretraži odabrano na webu",
                          command=lambda: webbrowser.open("https://www.google.com/search?q=" + self.sel_text[:200]))
            m.add_separator()
        if pno is not None:
            page = self.doc[pno]
            pt = self.to_pdf(pno, cx, cy)
            hit = [an for an in page.annots() or [] if an.rect.contains(pt) and an.type[1] not in ("Popup", "Link", "Widget")]
            if hit:
                an = hit[-1]
                m.add_command(label="Uredi komentar bilješke", command=lambda: self.on_double(e))
                m.add_command(label="Promijeni boju bilješke", command=lambda: self.recolor(pno, an.xref))
                m.add_command(label="Obriši bilješku", command=lambda: (page.delete_annot(page.load_annot(an.xref)), self.after_edit(pno)))
                m.add_separator()
            m.add_command(label="Kopiraj tekst stranice", command=lambda: self.app.copy_to_clipboard(self.doc[pno].get_text()))
            m.add_command(label="Rotiraj stranicu ↻", command=lambda: self.app.rotate_page(90, pno))
            m.add_command(label="Spremi stranicu kao sliku...", command=lambda: self.app.export_image(pno))
            m.add_command(label="Izbriši stranicu", command=lambda: self.app.delete_pages(str(pno + 1)))
        m.tk_popup(e.x_root, e.y_root)

    def recolor(self, pno, xref):
        page = self.doc[pno]
        an = page.load_annot(xref)
        c = colorchooser.askcolor(parent=self.app.root)
        if an and c and c[0]:
            rgb = tuple(v / 255 for v in c[0])
            if an.type[1] == "FreeText":
                an.update(text_color=rgb)
            else:
                an.set_colors(stroke=rgb)
                an.update()
            self.after_edit(pno)

    # ----------------------------------------------------------- pretraga
    MAX_HITS = 5000

    def search(self, text, progress, done):
        """Traži po stranicama u malim koracima da program ne zamrzne. done(broj, skraćeno)."""
        self._search_gen = getattr(self, "_search_gen", 0) + 1
        gen, n = self._search_gen, self.doc.page_count
        self.hits, self.hit_idx = [], -1
        self.searching = bool(text)
        self.draw_overlays()
        if not text:
            done(0, False)
            return
        start = self.cur_page
        st = {"jumped": False}

        def step(i):
            if gen != self._search_gen or self.doc.is_closed:
                return
            t0 = time.time()
            while i < n and time.time() - t0 < 0.05 and len(self.hits) < self.MAX_HITS:
                for r in self.doc[i].search_for(text):
                    self.hits.append((i, r))
                i += 1
            if not st["jumped"]:
                k = next((k for k, (p, r) in enumerate(self.hits) if p >= start), None)
                if k is not None:
                    st["jumped"] = True
                    self.hit_idx = k
                    self.goto(*self.hits[k])
            self.draw_overlays()
            if i < n and len(self.hits) < self.MAX_HITS:
                progress(i, n)
                self.canvas.after(1, lambda: step(i))
                return
            self.searching = False
            if self.hits and not st["jumped"]:
                self.hit_idx = 0
                self.goto(*self.hits[0])
            self.draw_overlays()
            done(len(self.hits), len(self.hits) >= self.MAX_HITS)
        step(0)

    def next_hit(self, step=1):
        if not self.hits:
            return
        self.hit_idx = (self.hit_idx + step) % len(self.hits)
        p, r = self.hits[self.hit_idx]
        self.goto(p, r)

    def close(self):
        try:
            self.doc.close()
        except Exception:
            pass


# ====================================================================== APP
class App:
    def __init__(self, root, files):
        self.root = root
        self.cfg = load_cfg()
        self.tabs = []
        self.color = tuple(self.cfg.get("boja", OZNAKE_BOJE["Žuta"]))
        self.pen_color = tuple(self.cfg.get("olovka", OZNAKE_BOJE["Crvena"]))
        root.title(APP)
        root.geometry(self.cfg.get("geom", "1280x820"))
        root.minsize(800, 500)
        root.configure(bg=BOJE["bg"])
        self.tool = tk.StringVar(value="ruka")
        self.night = tk.BooleanVar(value=False)
        self.width = tk.DoubleVar(value=2.0)
        self.stamp_text = tk.StringVar(value=PECATI[0])
        self.style()
        self.build_menu()
        self.build_toolbar()
        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True)
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.on_tab_change())
        self.nb.bind("<Button-2>", self.middle_close)
        self.build_statusbar()
        self.welcome()
        self.bind_keys()
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.setup_dnd()
        for f in files:
            self.open_file(f)
        self.root.after(4000, self.check_updates)
        self.root.after(15000, self._cleanup_old_updates)

    # ----------------------------------------------------------- nadogradnje
    @staticmethod
    def _ver(v):
        return tuple(int(x) for x in re.findall(r"\d+", str(v)))

    def check_updates(self, manual=False):
        frozen = getattr(sys, "frozen", False)
        if not frozen and not manual:
            return

        def work():
            try:
                import urllib.request
                req = urllib.request.Request(f"{NADOGRADNJA_URL}?t={int(time.time())}",
                                             headers={"User-Agent": "LadjaPDF", "Cache-Control": "no-cache"})
                with urllib.request.urlopen(req, timeout=15) as r:
                    info = json.loads(r.read().decode("utf-8-sig"))
                self.root.after(0, lambda: self._update_found(info, manual))
            except Exception as ex:
                if manual:
                    self.root.after(0, lambda: messagebox.showwarning(
                        APP, f"Ne mogu provjeriti nadogradnje (ima li interneta?).\n\n{ex}"))
        threading.Thread(target=work, daemon=True).start()

    def _update_found(self, info, manual):
        new = info.get("verzija", "")
        if VERZIJA != "dev" and self._ver(new) <= self._ver(VERZIJA):
            if manual:
                messagebox.showinfo(APP, f"Imaš najnoviju verziju ({VERZIJA}).")
            return
        if not getattr(sys, "frozen", False):
            messagebox.showinfo(APP, f"Na GitHubu je verzija {new}.\n\nSama nadogradnja radi samo u instaliranom "
                                     f"programu (LadjaPDF_Setup.exe).")
            return
        if self.cfg.get("preskoci_verziju") == new and not manual:
            return
        r = messagebox.askyesnocancel(APP, f"Dostupna je nova verzija {new}\n(sada imaš {VERZIJA}).\n\n"
                                           f"Nadograditi sada? Program će se sam ponovno pokrenuti.\n\n"
                                           f"Ne = podsjeti me idući put\nOdustani = preskoči ovu verziju")
        if r is None:
            self.cfg["preskoci_verziju"] = new
            save_cfg(self.cfg)
            return
        if r:
            self._do_update(info)

    @staticmethod
    def _count_instances():
        """Koliko je LadjaPDF.exe procesa pokrenuto (uključujući ovaj)."""
        try:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq LadjaPDF.exe", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, creationflags=0x08000000, timeout=10).stdout
            return max(1, sum(1 for line in out.splitlines() if line.lower().startswith('"ladjapdf.exe"')))
        except Exception:
            return 1

    @staticmethod
    def _cleanup_old_updates():
        try:
            base = tempfile.gettempdir()
            for n in os.listdir(base):
                p = os.path.join(base, n)
                if n.startswith("ladja_nadogradnja_") and time.time() - os.path.getmtime(p) > 86400:
                    shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)
        except Exception:
            pass

    def _do_update(self, info):
        url = info.get("setup")
        sha = (info.get("setup_sha256") or "").lower()
        if not url or not sha:
            messagebox.showinfo(APP, "Nova verzija još nije spremna za automatsku nadogradnju. Pokušaj malo kasnije.")
            return
        # ostali prozori Lađa PDF-a drže datoteke programa zaključane
        while self._count_instances() > 1:
            if not messagebox.askretrycancel(
                    APP, f"Otvoreno je još {self._count_instances() - 1} prozor(a) Lađa PDF-a.\n\n"
                         f"Spremi i zatvori ih, pa klikni Ponovi."):
                return
        w = tk.Toplevel(self.root)
        w.title("Nadogradnja")
        w.transient(self.root)
        w.resizable(False, False)
        w.configure(bg=BOJE["bg"])
        w.protocol("WM_DELETE_WINDOW", lambda: None)     # ne smije se zatvoriti usred preuzimanja
        lbl = tk.Label(w, text="Preuzimam novu verziju...", bg=BOJE["bg"], fg=BOJE["fg"], font=("Segoe UI", 10))
        lbl.pack(padx=20, pady=(16, 6))
        pb = ttk.Progressbar(w, length=340, mode="determinate", maximum=100)
        pb.pack(padx=20, pady=(0, 16))
        w.grab_set()
        tmp = tempfile.mkdtemp(prefix="ladja_nadogradnja_")
        setup = os.path.join(tmp, "LadjaPDF_Setup.exe")
        st = {"err": None, "pct": 0, "done": False}

        def work():
            try:
                import urllib.request
                h = hashlib.sha256()
                req = urllib.request.Request(url, headers={"User-Agent": "LadjaPDF"})
                with urllib.request.urlopen(req, timeout=60) as r, open(setup, "wb") as f:
                    total = int(r.headers.get("Content-Length") or 0)
                    done = 0
                    while True:
                        chunk = r.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        h.update(chunk)
                        done += len(chunk)
                        if total:
                            st["pct"] = done * 100 / total
                if h.hexdigest() != sha:
                    raise ValueError("Preuzeta datoteka je oštećena (sha256 se ne podudara). Pokušaj ponovno.")
            except Exception as ex:
                st["err"] = ex
            st["done"] = True
        threading.Thread(target=work, daemon=True).start()

        def poll():
            try:
                pb["value"] = st["pct"]
            except tk.TclError:
                pass
            if not st["done"]:
                self.root.after(150, poll)
                return
            try:
                w.destroy()
            except tk.TclError:
                pass
            if st["err"]:
                shutil.rmtree(tmp, ignore_errors=True)
                messagebox.showerror(APP, f"Nadogradnja nije uspjela:\n{st['err']}")
                return
            self._finish_update(setup, tmp)
        poll()

    def _finish_update(self, setup, tmp):
        # zatvori dokumente (pita za spremanje)
        for t in list(self.tabs):
            if not self.close_tab(t):
                shutil.rmtree(tmp, ignore_errors=True)
                return
        dst = os.path.dirname(os.path.abspath(sys.executable))
        self.cfg["geom"] = self.root.geometry()
        self.cfg["boja"] = list(self.color)
        self.cfg["olovka"] = list(self.pen_color)
        save_cfg(self.cfg)
        try:
            # tiha instalacija u istu mapu; instalacija sama ponovno pokrene program (/D mora biti zadnji, bez navodnika)
            subprocess.Popen(f'"{setup}" /S /D={dst}', close_fds=True)
        except Exception as ex:
            messagebox.showerror(APP, f"Ne mogu pokrenuti nadogradnju:\n{ex}")
            return
        self.root.destroy()

    # ----------------------------------------------------------- stil
    def style(self):
        s = ttk.Style()
        try:
            s.theme_use("clam")
        except Exception:
            pass
        B = BOJE
        s.configure(".", background=B["bg"], foreground=B["fg"], fieldbackground=B["panel2"],
                    bordercolor=B["panel2"], font=("Segoe UI", 10))
        s.configure("TFrame", background=B["bg"])
        s.configure("Tool.TFrame", background=B["panel"])
        s.configure("TLabel", background=B["panel"], foreground=B["fg"])
        s.configure("Status.TLabel", background=B["panel"], foreground=B["muted"], font=("Segoe UI", 9))
        s.configure("TNotebook", background=B["bg"], borderwidth=0)
        s.configure("TNotebook.Tab", background=B["panel"], foreground=B["muted"], padding=(12, 5))
        s.map("TNotebook.Tab", background=[("selected", B["panel2"])], foreground=[("selected", B["fg"])])
        s.configure("Tb.TButton", background=B["panel"], foreground=B["fg"], borderwidth=0,
                    padding=(7, 4), font=("Segoe UI Symbol", 12))
        s.map("Tb.TButton", background=[("active", B["panel2"])])
        s.configure("Tool.TRadiobutton", background=B["panel"], foreground=B["fg"], indicatoron=0,
                    padding=(7, 4), font=("Segoe UI Symbol", 12), borderwidth=0)
        s.map("Tool.TRadiobutton", background=[("selected", B["accent"]), ("active", B["panel2"])])
        s.layout("Tool.TRadiobutton", [("Radiobutton.padding", {"sticky": "nswe", "children": [
            ("Radiobutton.label", {"sticky": "nswe"})]})])
        s.configure("TEntry", fieldbackground=B["panel2"], foreground=B["fg"], insertcolor=B["fg"])
        s.configure("TCombobox", fieldbackground=B["panel2"], foreground=B["fg"], background=B["panel"],
                    arrowcolor=B["fg"])
        s.map("TCombobox", fieldbackground=[("readonly", B["panel2"])], foreground=[("readonly", B["fg"])],
              selectbackground=[("readonly", B["panel2"])], selectforeground=[("readonly", B["fg"])],
              background=[("readonly", B["panel"])])
        s.configure("Treeview", background=B["panel"], fieldbackground=B["panel"], foreground=B["fg"], borderwidth=0)
        s.map("Treeview", background=[("selected", B["sel"])])
        s.configure("TScrollbar", background=B["panel2"], troughcolor=B["bg"], arrowcolor=B["muted"], borderwidth=0)
        s.configure("TPanedwindow", background=B["bg"])
        self.root.option_add("*TCombobox*Listbox.background", B["panel2"])
        self.root.option_add("*TCombobox*Listbox.foreground", B["fg"])

    # ----------------------------------------------------------- izbornik
    def build_menu(self):
        mb = tk.Menu(self.root)
        f = tk.Menu(mb, tearoff=0)
        f.add_command(label="Otvori...", accelerator="Ctrl+O", command=self.open_dialog)
        self.recent_menu = tk.Menu(f, tearoff=0)
        f.add_cascade(label="Nedavne datoteke", menu=self.recent_menu)
        f.add_command(label="Novi prazni PDF", command=self.new_blank)
        f.add_separator()
        f.add_command(label="Spremi", accelerator="Ctrl+S", command=self.save)
        f.add_command(label="Spremi kao...", accelerator="Ctrl+Shift+S", command=self.save_as)
        f.add_command(label="Spremi kopiju (izravnato — bilješke postaju dio stranice)...", command=self.save_flat)
        f.add_separator()
        f.add_command(label="Ispiši...", accelerator="Ctrl+P", command=self.print_doc)
        f.add_command(label="Svojstva dokumenta...", accelerator="Ctrl+D", command=self.properties)
        f.add_command(label="Prikaži u mapi", command=self.show_in_folder)
        f.add_separator()
        f.add_command(label="Zatvori karticu", accelerator="Ctrl+W", command=self.close_tab)
        f.add_command(label="Izlaz", accelerator="Ctrl+Q", command=self.quit)
        mb.add_cascade(label="Datoteka", menu=f)

        e = tk.Menu(mb, tearoff=0)
        e.add_command(label="Poništi zadnju bilješku", accelerator="Ctrl+Z", command=self.undo)
        e.add_command(label="Kopiraj odabrani tekst", accelerator="Ctrl+C", command=self.copy_sel)
        e.add_command(label="Odaberi sav tekst stranice", accelerator="Ctrl+A", command=self.select_all)
        e.add_separator()
        e.add_command(label="Traži", accelerator="Ctrl+F", command=lambda: self.search_entry.focus_set())
        e.add_command(label="Idi na stranicu...", accelerator="Ctrl+G", command=self.goto_dialog)
        e.add_separator()
        e.add_command(label="Ime autora za bilješke...", command=self.set_author)
        mb.add_cascade(label="Uredi", menu=e)

        v = tk.Menu(mb, tearoff=0)
        v.add_command(label="Povećaj", accelerator="Ctrl++", command=lambda: self.zoom_step(1.2))
        v.add_command(label="Smanji", accelerator="Ctrl+-", command=lambda: self.zoom_step(1 / 1.2))
        v.add_command(label="Stvarna veličina (100%)", accelerator="Ctrl+0", command=lambda: self.zoom_to(1.0))
        v.add_command(label="Prilagodi širini", accelerator="Ctrl+1", command=lambda: self.fit("width"))
        v.add_command(label="Cijela stranica", accelerator="Ctrl+2", command=lambda: self.fit("page"))
        v.add_separator()
        v.add_checkbutton(label="Noćni način (tamne stranice)", variable=self.night, command=self.toggle_night,
                          accelerator="Ctrl+N")
        v.add_command(label="Prikaži / sakrij bočnu traku", accelerator="F4", command=self.toggle_side)
        v.add_command(label="Prezentacija (cijeli zaslon)", accelerator="F5", command=self.presentation)
        v.add_command(label="Cijeli zaslon", accelerator="F11", command=self.fullscreen)
        mb.add_cascade(label="Prikaz", menu=v)

        p = tk.Menu(mb, tearoff=0)
        p.add_command(label="Rotiraj stranicu udesno ↻", accelerator="Ctrl+R", command=lambda: self.rotate_page(90))
        p.add_command(label="Rotiraj stranicu ulijevo ↺", accelerator="Ctrl+L", command=lambda: self.rotate_page(-90))
        p.add_command(label="Rotiraj sve stranice", command=self.rotate_all)
        p.add_separator()
        p.add_command(label="Izbriši stranice...", command=self.delete_pages)
        p.add_command(label="Umetni praznu stranicu", command=self.insert_blank)
        p.add_command(label="Umetni stranice iz PDF-a...", command=self.insert_pdf)
        p.add_command(label="Umetni sliku kao stranicu...", command=self.insert_image_page)
        p.add_command(label="Pomakni stranicu gore", command=lambda: self.move_page(-1))
        p.add_command(label="Pomakni stranicu dolje", command=lambda: self.move_page(1))
        p.add_command(label="Preokreni redoslijed stranica", command=self.reverse_pages)
        p.add_separator()
        p.add_command(label="Izdvoji stranice u novi PDF...", command=self.extract_pages)
        p.add_command(label="Podijeli PDF...", command=self.split_pdf)
        p.add_command(label="Dodaj brojeve stranica", command=self.add_page_numbers)
        p.add_command(label="Dodaj vodeni žig...", command=self.add_watermark)
        p.add_command(label="Zacrni (redigiraj) odabrani tekst", command=self.redact_selection)
        mb.add_cascade(label="Stranice", menu=p)

        t = tk.Menu(mb, tearoff=0)
        t.add_command(label="Spoji više PDF-ova u jedan...", command=self.merge_pdfs)
        t.add_command(label="Slike → PDF...", command=self.images_to_pdf)
        t.add_command(label="Stranica → slika (PNG/JPG)...", command=self.export_image)
        t.add_command(label="Sve stranice → slike...", command=self.export_all_images)
        t.add_command(label="Izvuci sve slike iz PDF-a...", command=self.extract_images)
        t.add_command(label="PDF → tekst (.txt)...", command=self.export_text)
        t.add_separator()
        t.add_command(label="Smanji veličinu (komprimiraj)...", command=self.compress)
        t.add_command(label="Zaštiti lozinkom...", command=self.protect)
        t.add_command(label="Ukloni lozinku...", command=self.unprotect)
        t.add_separator()
        t.add_command(label="Izbriši sve bilješke", command=self.delete_all_annots)
        t.add_command(label="Statistika dokumenta (riječi, znakovi)", command=self.word_count)
        mb.add_cascade(label="Alati", menu=t)

        h = tk.Menu(mb, tearoff=0)
        h.add_command(label="Prečaci tipkovnice", command=self.shortcuts)
        h.add_command(label="Provjeri nadogradnje...", command=lambda: self.check_updates(manual=True))
        h.add_command(label=f"O programu {APP}", command=lambda: messagebox.showinfo(
            APP, f"{APP}\nVerzija: {VERZIJA}\n\nČitač i uređivač PDF-a.\nNapravljeno u Pythonu (PyMuPDF + tkinter).\n\nBaćinska jezera, 2026."))
        mb.add_cascade(label="Pomoć", menu=h)
        self.root.config(menu=mb)
        self.update_recent_menu()

    # ----------------------------------------------------------- alatna traka
    def build_toolbar(self):
        bar = ttk.Frame(self.root, style="Tool.TFrame", padding=(6, 4))
        bar.pack(fill="x")

        def btn(parent, text, cmd, tip):
            b = ttk.Button(parent, text=text, command=cmd, style="Tb.TButton", width=3)
            b.pack(side="left", padx=1)
            Tooltip(b, tip)
            return b

        def sep():
            tk.Frame(bar, width=1, bg="#444b5c").pack(side="left", fill="y", padx=6, pady=3)

        btn(bar, "📂", self.open_dialog, "Otvori (Ctrl+O)")
        btn(bar, "💾", self.save, "Spremi (Ctrl+S)")
        btn(bar, "🖨", self.print_doc, "Ispiši (Ctrl+P)")
        sep()
        btn(bar, "◀", lambda: self.page_step(-1), "Prethodna stranica")
        self.page_var = tk.StringVar(value="")
        pe = ttk.Entry(bar, textvariable=self.page_var, width=5, justify="center")
        pe.pack(side="left")
        pe.bind("<Return>", self.page_entry)
        self.page_total = ttk.Label(bar, text="/ 0", width=6)
        self.page_total.pack(side="left", padx=(3, 0))
        btn(bar, "▶", lambda: self.page_step(1), "Sljedeća stranica")
        sep()
        btn(bar, "−", lambda: self.zoom_step(1 / 1.2), "Smanji (Ctrl -)")
        self.zoom_var = tk.StringVar(value="100%")
        zc = ttk.Combobox(bar, textvariable=self.zoom_var, width=11,
                          values=["Širina", "Stranica", "50%", "75%", "100%", "125%", "150%", "200%", "300%", "400%"])
        zc.pack(side="left")
        zc.bind("<<ComboboxSelected>>", self.zoom_combo)
        zc.bind("<Return>", self.zoom_combo)
        btn(bar, "+", lambda: self.zoom_step(1.2), "Povećaj (Ctrl +)")
        btn(bar, "↻", lambda: self.rotate_page(90), "Rotiraj stranicu (Ctrl+R)")
        btn(bar, "☾", lambda: (self.night.set(not self.night.get()), self.toggle_night()), "Noćni način (Ctrl+N)")
        btn(bar, "⛶", self.presentation, "Prezentacija (F5)")
        bar2 = ttk.Frame(self.root, style="Tool.TFrame", padding=(6, 0, 6, 4))
        bar2.pack(fill="x")
        ttk.Label(bar2, text="Komentiranje:", style="Status.TLabel").pack(side="left", padx=(2, 6))
        for key, icon, tip in ALATI:
            rb = ttk.Radiobutton(bar2, text=icon, value=key, variable=self.tool, style="Tool.TRadiobutton",
                                 width=2, command=self.tool_changed)
            rb.pack(side="left", padx=1)
            Tooltip(rb, tip)
        tk.Frame(bar2, width=1, bg="#444b5c").pack(side="left", fill="y", padx=8, pady=3)
        ttk.Label(bar2, text="Marker", style="Status.TLabel").pack(side="left")
        self.color_btn = tk.Button(bar2, bg=hexcol(self.color), width=2, relief="flat", bd=0,
                                   activebackground=hexcol(self.color), command=lambda: self.pick_color("marker"))
        self.color_btn.pack(side="left", padx=(3, 8), ipady=3)
        Tooltip(self.color_btn, "Boja markera / podcrtavanja (desni klik = brzi izbor)")
        self.color_btn.bind("<Button-3>", lambda e: self.quick_color(e, "marker"))
        ttk.Label(bar2, text="Olovka", style="Status.TLabel").pack(side="left")
        self.pen_btn = tk.Button(bar2, bg=hexcol(self.pen_color), width=2, relief="flat", bd=0,
                                 activebackground=hexcol(self.pen_color), command=lambda: self.pick_color("pen"))
        self.pen_btn.pack(side="left", padx=(3, 8), ipady=3)
        Tooltip(self.pen_btn, "Boja crteža, teksta i oblika (desni klik = brzi izbor)")
        self.pen_btn.bind("<Button-3>", lambda e: self.quick_color(e, "pen"))
        ttk.Label(bar2, text="Debljina", style="Status.TLabel").pack(side="left")
        sp = ttk.Spinbox(bar2, from_=0.5, to=12, increment=0.5, textvariable=self.width, width=4)
        sp.pack(side="left", padx=3)
        Tooltip(sp, "Debljina linije / veličina teksta")

        # pretraga desno
        sf = ttk.Frame(bar, style="Tool.TFrame")
        sf.pack(side="right")
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(sf, textvariable=self.search_var, width=22)
        self.search_entry.pack(side="left")
        self.search_entry.bind("<Return>", self.do_search)
        self.search_entry.bind("<Shift-Return>", lambda e: self.hit_step(-1))
        self.search_entry.bind("<Escape>", lambda e: self.clear_search())
        btn(sf, "🔍", self.do_search, "Traži (Enter = sljedeći, Shift+Enter = prethodni)")
        btn(sf, "⌃", lambda: self.hit_step(-1), "Prethodni pogodak")
        btn(sf, "⌄", lambda: self.hit_step(1), "Sljedeći pogodak")
        self.search_lbl = ttk.Label(sf, text="", width=8)
        self.search_lbl.pack(side="left", padx=4)

    def build_statusbar(self):
        sb = ttk.Frame(self.root, style="Tool.TFrame", padding=(8, 2))
        sb.pack(fill="x", side="bottom")
        self.status_lbl = ttk.Label(sb, text="Spreman", style="Status.TLabel")
        self.status_lbl.pack(side="left")
        self.coord_lbl = ttk.Label(sb, text="", style="Status.TLabel")
        self.coord_lbl.pack(side="right")
        self.info_lbl = ttk.Label(sb, text="", style="Status.TLabel")
        self.info_lbl.pack(side="right", padx=20)

    def welcome(self):
        self.wel = tk.Frame(self.root, bg=BOJE["canvas"])
        self.wel.place(in_=self.nb, relx=0, rely=0, relwidth=1, relheight=1)
        inner = tk.Frame(self.wel, bg=BOJE["canvas"])
        inner.place(relx=0.5, rely=0.42, anchor="center")
        cv = tk.Canvas(inner, width=120, height=90, bg=BOJE["canvas"], highlightthickness=0)
        cv.pack()
        # mala lađa (trupac + vesla) — logo
        cv.create_polygon(10, 50, 110, 50, 95, 70, 25, 70, fill="#8a5a2b", outline="#5c3a1a", width=2)
        cv.create_line(30, 50, 15, 80, fill="#d9c08a", width=3)
        cv.create_line(90, 50, 105, 80, fill="#d9c08a", width=3)
        cv.create_rectangle(45, 15, 75, 50, fill="white", outline="#ccc")
        cv.create_text(60, 32, text="PDF", fill="#c0392b", font=("Segoe UI", 10, "bold"))
        cv.create_line(0, 78, 120, 78, fill="#2e8bc0", width=2, dash=(6, 4))
        tk.Label(inner, text=APP, bg=BOJE["canvas"], fg="white", font=("Segoe UI", 26, "bold")).pack(pady=(8, 0))
        tk.Label(inner, text="Otvori PDF (Ctrl+O) ili ga dovuci u prozor", bg=BOJE["canvas"],
                 fg=BOJE["muted"], font=("Segoe UI", 11)).pack(pady=(2, 14))
        tk.Button(inner, text="  📂  Otvori datoteku  ", command=self.open_dialog, bg=BOJE["accent"], fg="white",
                  relief="flat", font=("Segoe UI", 11, "bold"), activebackground="#2577a6", padx=10, pady=6,
                  cursor="hand2").pack()
        self.wel_recent = tk.Frame(inner, bg=BOJE["canvas"])
        self.wel_recent.pack(pady=16)
        self.fill_welcome_recent()

    def fill_welcome_recent(self):
        for w in self.wel_recent.winfo_children():
            w.destroy()
        rec = [r for r in self.cfg.get("recent", []) if os.path.exists(r)][:8]
        if rec:
            tk.Label(self.wel_recent, text="Nedavno otvoreno", bg=BOJE["canvas"], fg=BOJE["muted"],
                     font=("Segoe UI", 9, "bold")).pack(anchor="w")
        for r in rec:
            l = tk.Label(self.wel_recent, text="📄  " + os.path.basename(r), bg=BOJE["canvas"], fg="#cfe6ff",
                         font=("Segoe UI", 10), cursor="hand2")
            l.pack(anchor="w")
            l.bind("<Button-1>", lambda e, p=r: self.open_file(p))
            Tooltip(l, r)

    def update_welcome(self):
        if self.tabs:
            self.wel.place_forget()
        else:
            self.fill_welcome_recent()
            self.wel.place(in_=self.nb, relx=0, rely=0, relwidth=1, relheight=1)

    # ----------------------------------------------------------- tipke
    TEXT_WIDGETS = (tk.Entry, ttk.Entry, tk.Text, tk.Spinbox, ttk.Spinbox, ttk.Combobox)

    def bind_keys(self):
        r = self.root
        # slovo: (radnja, radnja sa Shiftom, "smije li se izvesti dok se tipka u polju za tekst")
        LETTERS = {
            "o": (self.open_dialog, None, True),
            "s": (self.save, self.save_as, True),
            "p": (self.print_doc, None, True),
            "w": (self.close_tab, None, True),
            "q": (self.quit, None, True),
            "f": (lambda: (self.search_entry.focus_set(), self.search_entry.select_range(0, "end")), None, True),
            "g": (self.goto_dialog, None, True),
            "d": (self.properties, None, True),
            "z": (self.undo, None, False),
            "c": (self.copy_sel, None, False),
            "a": (self.select_all, None, False),
            "r": (lambda: self.rotate_page(90), None, False),
            "l": (lambda: self.rotate_page(-90), None, False),
            "n": (lambda: (self.night.set(not self.night.get()), self.toggle_night()), None, False),
        }

        def letter_handler(e, spec):
            fn, shift_fn, in_text = spec
            if not self._shortcut_allowed(e, in_text):
                return None
            (shift_fn if (shift_fn and e.state & 0x0001) else fn)()
            return "break"
        for ch, spec in LETTERS.items():
            # oba slova: radi i kad je uključen Caps Lock
            for key in (f"<Control-Key-{ch}>", f"<Control-Key-{ch.upper()}>"):
                r.bind_all(key, lambda e, sp=spec: letter_handler(e, sp))

        OTHER = [("<Control-plus>", lambda: self.zoom_step(1.2), False),
                 ("<Control-equal>", lambda: self.zoom_step(1.2), False),
                 ("<Control-minus>", lambda: self.zoom_step(1 / 1.2), False),
                 ("<Control-0>", lambda: self.zoom_to(1.0), False),
                 ("<Control-1>", lambda: self.fit("width"), False), ("<Control-2>", lambda: self.fit("page"), False),
                 ("<F4>", self.toggle_side, True), ("<F5>", self.presentation, True),
                 ("<F11>", self.fullscreen, True),
                 ("<Control-Tab>", lambda: self.cycle_tab(1), True),
                 ("<Control-Shift-Tab>", lambda: self.cycle_tab(-1), True),
                 ("<F3>", lambda: self.hit_step(1), True), ("<Shift-F3>", lambda: self.hit_step(-1), True)]

        def other_handler(e, fn, in_text):
            if not self._shortcut_allowed(e, in_text):
                return None
            fn()
            return "break"
        for k, fn, in_text in OTHER:
            r.bind_all(k, lambda e, f=fn, it=in_text: other_handler(e, f, it))

        nav = [("<Next>", lambda t: t.canvas.yview_scroll(1, "pages")),
               ("<Prior>", lambda t: t.canvas.yview_scroll(-1, "pages")),
               ("<Down>", lambda t: t.canvas.yview_scroll(3, "units")),
               ("<Up>", lambda t: t.canvas.yview_scroll(-3, "units")),
               ("<Right>", lambda t: self.page_step(1)), ("<Left>", lambda t: self.page_step(-1)),
               ("<Home>", lambda t: t.goto(0)), ("<End>", lambda t: t.goto(t.doc.page_count - 1)),
               ("<space>", lambda t: t.canvas.yview_scroll(1, "pages")),
               ("<Escape>", lambda t: self.tool.set("ruka") or self.tool_changed())]
        for k, fn in nav:
            r.bind(k, lambda e, f=fn: self._nav(e, f))
        tool_keys = {"h": "ruka", "t": "tekst"}
        for k, v in tool_keys.items():
            r.bind(k, lambda e, v=v: self._nav(e, lambda t: (self.tool.set(v), self.tool_changed())))

    def _shortcut_allowed(self, e, in_text):
        """Prečaci glavnog prozora ne smiju raditi u dijalozima, a uređivački ni u poljima za tekst."""
        w = e.widget
        if isinstance(w, str):
            return in_text
        try:
            if w.winfo_toplevel() is not self.root:
                return False
        except Exception:
            return False
        if isinstance(w, self.TEXT_WIDGETS) and not in_text:
            return False
        return True

    def _nav(self, e, fn):
        w = e.widget
        if isinstance(w, self.TEXT_WIDGETS + (tk.Listbox, ttk.Treeview)):
            return
        try:
            if w.winfo_toplevel() is not self.root:
                return
        except Exception:
            return
        t = self.cur
        if t:
            fn(t)
            return "break"

    # ----------------------------------------------------------- pomoćno
    @property
    def cur(self):
        if not self.tabs:
            return None
        try:
            idx = self.nb.index(self.nb.select())
            return self.tabs[idx]
        except Exception:
            return None

    def need(self):
        t = self.cur
        if not t:
            self.status("Najprije otvori dokument.")
        return t

    def status(self, txt):
        self.status_lbl.configure(text=txt)

    def copy_to_clipboard(self, txt):
        self.root.clipboard_clear()
        self.root.clipboard_append(txt)

    def update_tab_title(self, t):
        if t in self.tabs:
            self.nb.tab(t.frame, text=t.title)
        self.root.title(f"{t.title} — {APP}")

    def update_page_label(self):
        t = self.cur
        if not t:
            self.page_var.set(""); self.page_total.configure(text="/ 0")
            return
        if self.root.focus_get() is not None and isinstance(self.root.focus_get(), ttk.Entry) and \
                self.root.focus_get().cget("textvariable") == str(self.page_var):
            pass
        else:
            self.page_var.set(str(t.cur_page + 1))
        self.page_total.configure(text=f"/ {t.doc.page_count}")
        r = t.doc[t.cur_page].rect
        self.info_lbl.configure(text=f"{r.width / 72 * 25.4:.0f} × {r.height / 72 * 25.4:.0f} mm")

    def update_zoom_label(self):
        t = self.cur
        if t:
            self.zoom_var.set({"width": "Širina", "page": "Stranica"}.get(t.fit, f"{t.zoom * 100:.0f}%")
                              if t.fit else f"{t.zoom * 100:.0f}%")

    def ask_multiline(self, title, prompt, initial=""):
        res = {"v": None}
        d = tk.Toplevel(self.root)
        d.title(title)
        d.configure(bg=BOJE["bg"])
        d.transient(self.root)
        tk.Label(d, text=prompt, bg=BOJE["bg"], fg=BOJE["fg"]).pack(anchor="w", padx=10, pady=(10, 2))
        tx = tk.Text(d, width=50, height=8, bg=BOJE["panel2"], fg=BOJE["fg"], insertbackground="white",
                     font=("Segoe UI", 10), wrap="word")
        tx.pack(padx=10, fill="both", expand=True)
        tx.insert("1.0", initial)
        tx.focus_set()

        def ok(_=None):
            res["v"] = tx.get("1.0", "end-1c")
            d.destroy()
        bf = tk.Frame(d, bg=BOJE["bg"])
        bf.pack(fill="x", pady=8)
        tk.Button(bf, text="U redu (Ctrl+Enter)", command=ok, bg=BOJE["accent"], fg="white", relief="flat",
                  padx=10).pack(side="right", padx=10)
        tk.Button(bf, text="Odustani", command=d.destroy, relief="flat", padx=10).pack(side="right")
        d.bind("<Control-Return>", ok)
        d.bind("<Escape>", lambda e: d.destroy())
        d.grab_set()
        self.root.wait_window(d)
        return res["v"]

    def ask_choice(self, title, values, current=None):
        res = {"v": None}
        d = tk.Toplevel(self.root)
        d.title(title)
        d.transient(self.root)
        lb = tk.Listbox(d, width=40, height=min(12, max(3, len(values))), font=("Segoe UI", 10))
        lb.pack(padx=10, pady=10)
        for i, v in enumerate(values):
            lb.insert("end", v)
            if v == current:
                lb.selection_set(i)

        def ok(_=None):
            s = lb.curselection()
            if s:
                res["v"] = values[s[0]]
            d.destroy()
        lb.bind("<Double-Button-1>", ok)
        tk.Button(d, text="U redu", command=ok).pack(pady=(0, 10))
        d.grab_set()
        self.root.wait_window(d)
        return res["v"]

    # ----------------------------------------------------------- otvaranje
    def open_dialog(self):
        files = filedialog.askopenfilenames(
            title="Otvori dokument",
            initialdir=self.cfg.get("lastdir", os.path.expanduser("~")),
            filetypes=[("PDF i dokumenti", "*.pdf *.xps *.oxps *.epub *.cbz *.fb2 *.mobi *.svg"),
                       ("PDF", "*.pdf"), ("Slike", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.gif *.webp"),
                       ("Sve datoteke", "*.*")])
        for f in files:
            self.open_file(f)

    def open_file(self, path):
        path = os.path.abspath(path)
        for t in self.tabs:
            if t.path and os.path.normcase(t.path) == os.path.normcase(path):
                self.nb.select(t.frame)
                return
        try:
            doc = fitz.open(path)
        except Exception as ex:
            messagebox.showerror(APP, f"Ne mogu otvoriti datoteku:\n{path}\n\n{ex}")
            return
        pw = None
        if doc.needs_pass:
            for _ in range(3):
                pw = simpledialog.askstring(APP, f"Dokument je zaštićen lozinkom.\n{os.path.basename(path)}\n\nLozinka:",
                                            show="•", parent=self.root)
                if pw is None:
                    doc.close()
                    return
                if doc.authenticate(pw):
                    break
                messagebox.showwarning(APP, "Pogrešna lozinka.")
            else:
                doc.close()
                return
        real_path = path
        if not doc.is_pdf:
            # EPUB, XPS, slike... pretvori u PDF da se može uređivati
            try:
                if doc.is_reflowable:
                    doc.layout(width=420, height=595, fontsize=11)
                pdfbytes = doc.convert_to_pdf()
                doc.close()
                doc = fitz.open("pdf", pdfbytes)
                real_path = None
                self.status("Datoteka je pretvorena u PDF — spremi je pomoću 'Spremi kao'.")
            except Exception as ex:
                messagebox.showerror(APP, f"Pretvorba nije uspjela:\n{ex}")
                return
        tab = self.add_tab(doc, real_path)
        tab.password = pw if doc.is_pdf else None
        if real_path:
            self.add_recent(real_path)
            last = self.cfg.get("lastpage", {}).get(real_path)
            if last:
                t = self.cur
                self.root.after(300, lambda: t.goto(min(last, t.doc.page_count - 1)))

    def add_tab(self, doc, path):
        t = DocTab(self, doc, path)
        self.tabs.append(t)
        self.nb.add(t.frame, text=t.title)
        self.nb.select(t.frame)
        self.update_welcome()
        self.root.after(50, lambda: (t.relayout(keep=False), t.layout_thumbs()))
        self.update_tab_title(t)
        return t

    def new_blank(self):
        doc = fitz.open()
        doc.new_page(width=595, height=842)
        self.add_tab(doc, None)

    def add_recent(self, path):
        rec = self.cfg.get("recent", [])
        if path in rec:
            rec.remove(path)
        rec.insert(0, path)
        self.cfg["recent"] = rec[:15]
        self.cfg["lastdir"] = os.path.dirname(path)
        save_cfg(self.cfg)
        self.update_recent_menu()

    def update_recent_menu(self):
        m = self.recent_menu
        m.delete(0, "end")
        rec = self.cfg.get("recent", [])
        if not rec:
            m.add_command(label="(prazno)", state="disabled")
        for r in rec:
            m.add_command(label=r, command=lambda p=r: self.open_file(p))
        if rec:
            m.add_separator()
            m.add_command(label="Očisti popis", command=lambda: (self.cfg.update(recent=[]), save_cfg(self.cfg),
                                                                 self.update_recent_menu()))

    def setup_dnd(self):
        try:
            import windnd

            def dropped(files):
                for f in files:
                    if isinstance(f, bytes):
                        f = f.decode(sys.getfilesystemencoding(), "ignore")
                    self.root.after(10, lambda p=f: self.open_file(p))
            windnd.hook_dropfiles(self.root, func=dropped)
        except Exception:
            pass

    def on_tab_change(self):
        t = self.cur
        if t:
            self.update_tab_title(t)
            self.update_page_label()
            self.update_zoom_label()
            self.search_lbl.configure(text=f"{t.hit_idx + 1}/{len(t.hits)}" if t.hits else "")
        else:
            self.root.title(APP)

    def middle_close(self, e):
        try:
            idx = self.nb.index(f"@{e.x},{e.y}")
            self.nb.select(idx)
            self.close_tab()
        except Exception:
            pass

    def cycle_tab(self, d):
        if self.tabs:
            i = (self.nb.index(self.nb.select()) + d) % len(self.tabs)
            self.nb.select(i)

    def close_tab(self, t=None):
        t = t or self.cur
        if not t:
            return True
        if t.modified:
            r = messagebox.askyesnocancel(APP, f"Spremiti promjene u '{t.title.strip('● ')}'?")
            if r is None:
                return False
            if r and not self.save(t):
                return False
        if t.path:
            lp = self.cfg.setdefault("lastpage", {})
            lp[t.path] = t.cur_page
            if len(lp) > 200:
                for k in list(lp)[:50]:
                    del lp[k]
            save_cfg(self.cfg)
        self.nb.forget(t.frame)
        self.tabs.remove(t)
        work = t.doc.name if self._is_work_copy(t.doc.name) else None
        t.close()
        if work:
            try:
                os.remove(work)
            except OSError:
                pass
        t.frame.destroy()
        self.update_welcome()
        self.on_tab_change()
        return True

    def quit(self):
        for t in list(self.tabs):
            if not self.close_tab(t):
                return
        self.cfg["geom"] = self.root.geometry()
        self.cfg["boja"] = list(self.color)
        self.cfg["olovka"] = list(self.pen_color)
        save_cfg(self.cfg)
        self.root.destroy()

    # ----------------------------------------------------------- spremanje
    def save(self, t=None):
        t = t or self.need()
        if not t:
            return False
        if not t.path:
            return self.save_as(t)
        same_file = os.path.normcase(os.path.abspath(t.doc.name or "")) == os.path.normcase(t.path)
        try:
            if same_file and not t.structural and t.doc.can_save_incrementally():
                t.doc.saveIncr()
            else:
                self._save_replace(t, t.path)
        except Exception as ex:
            messagebox.showerror(APP, f"Spremanje nije uspjelo:\n{ex}\n\nTvoje izmjene NISU izgubljene, i dalje su "
                                      f"otvorene u programu.\n\nZatvori ovu datoteku u drugim programima (pregled u "
                                      f"Exploreru, Adobe, drugi prozor Lađa PDF-a) i pokušaj ponovno, ili koristi "
                                      f"'Spremi kao' i spremi pod drugim imenom.")
            return False
        t.set_modified(False)
        self.status("Spremljeno: " + t.path)
        return True

    @staticmethod
    def _is_work_copy(name):
        return bool(name) and os.path.basename(name).startswith("~ladja_")

    def _reopen(self, t, path):
        doc = fitz.open(path)
        if doc.needs_pass and t.password:
            doc.authenticate(t.password)
        return doc

    def _after_reload(self, t, page):
        t.undo = []                       # brojevi objekata se nakon spremanja mijenjaju
        t.hits, t.hit_idx, t.sel_lines = [], -1, []
        t.cur_page = min(page, t.doc.page_count - 1)
        t.relayout(keep=False)
        t.layout_thumbs()
        t.refresh_annlist()
        t.goto(t.cur_page)

    def _save_replace(self, t, path):
        """Spremi u privremenu datoteku pa zamijeni original. Ako zamjena ne uspije, ništa se ne gubi."""
        fd, tmp = tempfile.mkstemp(suffix=".pdf", prefix="~ladja_", dir=os.path.dirname(path) or None)
        os.close(fd)
        try:
            t.doc.save(tmp, garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
        page = t.cur_page
        old_name = t.doc.name
        t.doc.close()
        err = None
        for _ in range(6):
            try:
                os.replace(tmp, path)
                err = None
                break
            except OSError as ex:
                err = ex
                time.sleep(0.4)
        if err is not None:
            # original je zaključan: nastavi raditi s privremenom kopijom koja ima sve izmjene
            t.doc = self._reopen(t, tmp)
            t.structural = True           # iduće spremanje mora biti potpuno, u pravu datoteku
            self._after_reload(t, page)
            raise err
        if self._is_work_copy(old_name) and os.path.normcase(old_name) != os.path.normcase(path):
            try:
                os.remove(old_name)
            except OSError:
                pass
        t.doc = self._reopen(t, path)
        t.path = path
        t.structural = False
        self._after_reload(t, page)

    def save_as(self, t=None):
        t = t or self.need()
        if not t:
            return False
        init = os.path.basename(t.path) if t.path else "dokument.pdf"
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile=init,
                                            initialdir=os.path.dirname(t.path) if t.path else self.cfg.get("lastdir"),
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return False
        path = os.path.abspath(path)
        try:
            if os.path.exists(path) and os.path.normcase(os.path.abspath(t.doc.name or "")) == os.path.normcase(path):
                self._save_replace(t, path)
            else:
                t.doc.save(path, garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
                page = t.cur_page
                old_name = t.doc.name
                t.doc.close()
                if self._is_work_copy(old_name):
                    try:
                        os.remove(old_name)
                    except OSError:
                        pass
                t.doc = self._reopen(t, path)
                t.path = path
                t.structural = False
                self._after_reload(t, page)
        except Exception as ex:
            messagebox.showerror(APP, f"Spremanje nije uspjelo:\n{ex}\n\nIzmjene su i dalje otvorene u programu.")
            return False
        t.set_modified(False)
        self.add_recent(path)
        self.status("Spremljeno: " + path)
        return True

    def save_flat(self):
        t = self.need()
        if not t:
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="izravnato.pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        src = fitz.open("pdf", t.doc.tobytes())
        try:
            src.bake(annots=True, widgets=True)
        except Exception:
            pass
        src.save(path, garbage=3, deflate=True)
        src.close()
        self.status("Spremljena izravnata kopija: " + path)

    # ----------------------------------------------------------- prikaz
    def zoom_step(self, f):
        t = self.need()
        if t:
            t.set_zoom(t.zoom * f)

    def zoom_to(self, z):
        t = self.need()
        if t:
            t.set_zoom(z)

    def fit(self, mode):
        t = self.need()
        if t:
            t.set_zoom(t.zoom, fit=mode)

    def zoom_combo(self, e=None):
        v = self.zoom_var.get().strip().lower()
        if v.startswith("šir"):
            self.fit("width")
        elif v.startswith("str"):
            self.fit("page")
        else:
            try:
                self.zoom_to(float(v.replace("%", "").replace(",", ".")) / 100)
            except ValueError:
                pass
        if self.cur:
            self.cur.canvas.focus_set()

    def page_step(self, d):
        t = self.need()
        if t:
            t.goto(t.cur_page + d)

    def page_entry(self, e=None):
        t = self.need()
        if t:
            try:
                t.goto(int(self.page_var.get()) - 1)
            except ValueError:
                pass
            t.canvas.focus_set()

    def goto_dialog(self):
        t = self.need()
        if t:
            n = simpledialog.askinteger(APP, f"Idi na stranicu (1–{t.doc.page_count}):", parent=self.root,
                                        minvalue=1, maxvalue=t.doc.page_count)
            if n:
                t.goto(n - 1)

    def toggle_night(self):
        for t in self.tabs:
            t.rerender_all()

    def toggle_side(self):
        t = self.need()
        if t:
            panes = t.pw.panes()
            if str(t.side) in panes:
                t.pw.forget(t.side)
            else:
                t.pw.insert(0, t.side, weight=0)
            t.root_resize = t.canvas.after(100, t.on_resize)

    def fullscreen(self):
        self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))

    def tool_changed(self):
        names = {k: tip.split(" — ")[0] for k, _, tip in ALATI}
        m = self.tool.get()
        self.status("Alat: " + names.get(m, m))
        if m == "stamp":
            v = self.ask_choice("Odaberi pečat", PECATI, self.stamp_text.get())
            if v:
                self.stamp_text.set(v)
        if m == "sign" and not self.cfg.get("potpis"):
            self.signature_pad()

    def pick_color(self, which="marker"):
        cur = self.color if which == "marker" else self.pen_color
        c = colorchooser.askcolor(color=hexcol(cur), parent=self.root)
        if c and c[0]:
            self.set_color(tuple(v / 255 for v in c[0]), which)

    def quick_color(self, e, which="marker"):
        m = tk.Menu(self.root, tearoff=0)
        for name, rgb in OZNAKE_BOJE.items():
            m.add_command(label="●  " + name, foreground=hexcol(rgb) if name != "Žuta" else "#b8a000",
                          command=lambda c=rgb: self.set_color(c, which))
        m.tk_popup(e.x_root, e.y_root)

    def set_color(self, rgb, which="marker"):
        if which == "marker":
            self.color = rgb
            self.color_btn.configure(bg=hexcol(rgb), activebackground=hexcol(rgb))
        else:
            self.pen_color = rgb
            self.pen_btn.configure(bg=hexcol(rgb), activebackground=hexcol(rgb))

    def set_author(self):
        v = simpledialog.askstring(APP, "Ime autora za bilješke:", initialvalue=self.cfg.get("autor", ""),
                                   parent=self.root)
        if v is not None:
            self.cfg["autor"] = v
            save_cfg(self.cfg)

    # ----------------------------------------------------------- uredi
    def undo(self):
        t = self.need()
        if not t or not t.undo:
            self.status("Nema ništa za poništiti.")
            return
        pno, xref = t.undo.pop()
        page = t.doc[pno]
        an = page.load_annot(xref)
        if an:
            page.delete_annot(an)
            t.after_edit(pno)
            self.status("Poništeno.")

    def copy_sel(self):
        t = self.cur
        if t and t.sel_text:
            self.copy_to_clipboard(t.sel_text)
            self.status("Kopirano.")

    def select_all(self):
        t = self.need()
        if t:
            p = t.cur_page
            words = t.doc[p].get_text("words")
            if words:
                x0, y0, w, h = t.layout[p]
                t.select_words(p, x0, y0, x0 + w, y0 + h)
                self.copy_to_clipboard(t.sel_text)
                self.status(f"Odabran i kopiran sav tekst stranice {p + 1}.")

    # ----------------------------------------------------------- pretraga
    def do_search(self, e=None):
        t = self.need()
        if not t:
            return
        q = self.search_var.get().strip()
        if getattr(t, "_last_q", None) == q and (t.hits or getattr(t, "searching", False) or q == ""):
            if t.hits:
                self.hit_step(1)
            return
        if getattr(t, "_last_q", None) == q and getattr(t, "_last_n", None) == 0:
            self.search_lbl.configure(text="Nema")
            return
        t._last_q = q

        def progress(i, n):
            self.status(f"Tražim... stranica {i}/{n}")
            if t.hits:
                self.search_lbl.configure(text=f"{t.hit_idx + 1}/{len(t.hits)}…")

        def done(n, capped):
            t._last_n = n
            if self.cur is not t:
                return
            self.search_lbl.configure(text=(f"{t.hit_idx + 1}/{n}" + ("+" if capped else "")) if n else
                                      ("Nema" if q else ""))
            if not q:
                self.status("Spreman")
            elif n:
                self.status(f"Pronađeno {n}{'+' if capped else ''} pogodaka za '{q}'")
            else:
                self.status(f"Nema rezultata za '{q}'")
        t.search(q, progress, done)

    def hit_step(self, d):
        t = self.need()
        if t and t.hits:
            t.next_hit(d)
            self.search_lbl.configure(text=f"{t.hit_idx + 1}/{len(t.hits)}")

    def clear_search(self):
        t = self.cur
        self.search_var.set("")
        if t:
            t._search_gen = getattr(t, "_search_gen", 0) + 1
            t.hits, t.hit_idx, t._last_q, t.searching = [], -1, None, False
            t.draw_overlays()
            t.canvas.focus_set()
        self.search_lbl.configure(text="")

    # ----------------------------------------------------------- potpis
    def signature_pad(self):
        d = tk.Toplevel(self.root)
        d.title("Nacrtaj svoj potpis")
        d.transient(self.root)
        d.configure(bg=BOJE["bg"])
        W, H = 520, 200
        tk.Label(d, text="Nacrtaj potpis mišem (ili olovkom na tabletu):", bg=BOJE["bg"],
                 fg=BOJE["fg"]).pack(padx=10, pady=(10, 4), anchor="w")
        cv = tk.Canvas(d, width=W, height=H, bg="white", cursor="pencil")
        cv.pack(padx=10)
        cv.create_line(30, H - 45, W - 30, H - 45, fill="#bbb", dash=(3, 3))
        strokes = []

        def press(e):
            strokes.append([(e.x, e.y)])

        def move(e):
            if strokes:
                x0, y0 = strokes[-1][-1]
                strokes[-1].append((e.x, e.y))
                cv.create_line(x0, y0, e.x, e.y, fill="#0d1a73", width=2.5, capstyle="round", smooth=True)

        cv.bind("<ButtonPress-1>", press)
        cv.bind("<B1-Motion>", move)

        def clear():
            strokes.clear()
            cv.delete("all")
            cv.create_line(30, H - 45, W - 30, H - 45, fill="#bbb", dash=(3, 3))

        def ok():
            pts = [p for s in strokes for p in s]
            if len(pts) < 3:
                d.destroy()
                return
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            mnx, mny, mxx, mxy = min(xs), min(ys), max(xs), max(ys)
            sw, sh = max(mxx - mnx, 1), max(mxy - mny, 1)
            # zadrži omjer unutar okvira 160x60
            sc = min(1 / sw, (60 / 160) / sh)
            ox = (1 - sw * sc) / 2
            oy_full = 1
            norm = []
            for s in strokes:
                if len(s) < 2:
                    continue
                norm.append([(ox + (x - mnx) * sc, ((y - mny) * sc) * (160 / 60) + (oy_full - sh * sc * 160 / 60) / 2)
                             for x, y in s])
            self.cfg["potpis"] = norm
            save_cfg(self.cfg)
            self.status("Potpis spremljen. Klikni na stranicu gdje ga želiš postaviti.")
            d.destroy()

        bf = tk.Frame(d, bg=BOJE["bg"])
        bf.pack(fill="x", pady=8, padx=10)
        tk.Button(bf, text="Spremi potpis", command=ok, bg=BOJE["accent"], fg="white", relief="flat",
                  padx=10).pack(side="right")
        tk.Button(bf, text="Očisti", command=clear, relief="flat", padx=10).pack(side="right", padx=6)
        d.grab_set()
        self.root.wait_window(d)

    def get_signature(self):
        if not self.cfg.get("potpis"):
            self.signature_pad()
        return self.cfg.get("potpis")

    # ----------------------------------------------------------- stranice
    def _pages_changed(self, t, goto=None):
        t.structural = True
        t.cur_page = max(0, min(t.cur_page, t.doc.page_count - 1))
        if goto is not None:
            goto = max(0, min(goto, t.doc.page_count - 1))
        t.set_modified()
        t.hits, t.hit_idx, t.sel_lines, t.undo = [], -1, [], []
        t.relayout(keep=goto is None)
        t.layout_thumbs()
        t.fill_toc()
        t.refresh_annlist()
        if goto is not None:
            t.goto(goto)

    def rotate_page(self, deg, pno=None):
        t = self.need()
        if not t:
            return
        p = t.doc[t.cur_page if pno is None else pno]
        p.set_rotation((p.rotation + deg) % 360)
        self._pages_changed(t, p.number)

    def rotate_all(self):
        t = self.need()
        if not t:
            return
        for p in t.doc:
            p.set_rotation((p.rotation + 90) % 360)
        self._pages_changed(t, t.cur_page)

    def delete_pages(self, rng=None):
        t = self.need()
        if not t:
            return
        if rng is None:
            rng = simpledialog.askstring(APP, f"Koje stranice izbrisati? (npr. 2, 5-7)\nUkupno: {t.doc.page_count}",
                                         initialvalue=str(t.cur_page + 1), parent=self.root)
            if not rng:
                return
        try:
            pages = sorted(set(parse_range(rng, t.doc.page_count)))
        except ValueError:
            messagebox.showerror(APP, "Neispravan raspon stranica.")
            return
        if len(pages) >= t.doc.page_count:
            messagebox.showerror(APP, "Ne možeš izbrisati sve stranice.")
            return
        if not messagebox.askyesno(APP, f"Izbrisati {len(pages)} stranic(u/e)?"):
            return
        t.doc.delete_pages(pages)
        self._pages_changed(t, min(pages[0], t.doc.page_count - 1))

    def insert_blank(self):
        t = self.need()
        if not t:
            return
        r = t.doc[t.cur_page].rect
        t.doc.new_page(t.cur_page + 1, width=r.width, height=r.height)
        self._pages_changed(t, t.cur_page + 1)

    def insert_pdf(self):
        t = self.need()
        if not t:
            return
        f = filedialog.askopenfilename(filetypes=[("PDF", "*.pdf")])
        if not f:
            return
        try:
            src = fitz.open(f)
            if not src.is_pdf:
                src = fitz.open("pdf", src.convert_to_pdf())
        except Exception as ex:
            messagebox.showerror(APP, str(ex))
            return
        where = simpledialog.askinteger(APP, f"Umetni iza stranice (0 = na početak):",
                                        initialvalue=t.cur_page + 1, minvalue=0, maxvalue=t.doc.page_count,
                                        parent=self.root)
        if where is None:
            return
        t.doc.insert_pdf(src, start_at=where)
        src.close()
        self._pages_changed(t, where)

    def insert_image_page(self):
        t = self.need()
        if not t:
            return
        f = filedialog.askopenfilename(filetypes=[("Slike", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.gif *.webp")])
        if not f:
            return
        img = fitz.open(f)
        pdf = fitz.open("pdf", img.convert_to_pdf())
        t.doc.insert_pdf(pdf, start_at=t.cur_page + 1)
        self._pages_changed(t, t.cur_page + 1)

    def move_page(self, d):
        t = self.need()
        if not t:
            return
        p = t.cur_page
        to = p + d
        if not 0 <= to < t.doc.page_count:
            return
        t.doc.move_page(p, to if d < 0 else to + 1)
        self._pages_changed(t, to)

    def reverse_pages(self):
        t = self.need()
        if not t:
            return
        n = t.doc.page_count
        t.doc.select(list(range(n - 1, -1, -1)))
        self._pages_changed(t, 0)

    def extract_pages(self):
        t = self.need()
        if not t:
            return
        rng = simpledialog.askstring(APP, f"Koje stranice izdvojiti? (npr. 1-3, 7)\nUkupno: {t.doc.page_count}",
                                     parent=self.root)
        if not rng:
            return
        try:
            pages = parse_range(rng, t.doc.page_count)
        except ValueError:
            messagebox.showerror(APP, "Neispravan raspon.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="izdvojeno.pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        new = fitz.open()
        for p in pages:
            new.insert_pdf(t.doc, from_page=p, to_page=p)
        new.save(path, garbage=3, deflate=True)
        new.close()
        if messagebox.askyesno(APP, "Izdvojeno. Otvoriti novi PDF?"):
            self.open_file(path)

    def split_pdf(self):
        t = self.need()
        if not t:
            return
        n = simpledialog.askinteger(APP, f"Podijeli na dijelove od koliko stranica?\n(ukupno {t.doc.page_count})",
                                    initialvalue=1, minvalue=1, maxvalue=t.doc.page_count, parent=self.root)
        if not n:
            return
        folder = filedialog.askdirectory(title="Mapa za spremanje dijelova")
        if not folder:
            return
        base = os.path.splitext(os.path.basename(t.path or "dokument.pdf"))[0]
        cnt = 0
        for start in range(0, t.doc.page_count, n):
            end = min(start + n, t.doc.page_count) - 1
            new = fitz.open()
            new.insert_pdf(t.doc, from_page=start, to_page=end)
            new.save(os.path.join(folder, f"{base}_{start + 1:03d}-{end + 1:03d}.pdf"), garbage=3, deflate=True)
            new.close()
            cnt += 1
        messagebox.showinfo(APP, f"Napravljeno {cnt} datoteka u:\n{folder}")

    def add_page_numbers(self):
        t = self.need()
        if not t:
            return
        fmt = simpledialog.askstring(APP, "Format broja ({n} = stranica, {u} = ukupno):",
                                     initialvalue="{n} / {u}", parent=self.root)
        if not fmt:
            return
        u = t.doc.page_count
        kw, tlen = text_kw(False)
        for p in t.doc:
            r = p.rect
            txt = fmt.replace("{n}", str(p.number + 1)).replace("{u}", str(u))
            tw = tlen(txt, fontsize=10)
            pt = fitz.Point(r.width / 2 - tw / 2, r.height - 22) * p.derotation_matrix
            p.insert_text(pt, txt, fontsize=10, color=(0.25, 0.25, 0.25), rotate=p.rotation, **kw)
        self._pages_changed(t, t.cur_page)

    def add_watermark(self):
        t = self.need()
        if not t:
            return
        txt = simpledialog.askstring(APP, "Tekst vodenog žiga:", initialvalue="POVJERLJIVO", parent=self.root)
        if not txt:
            return
        kw, tlen = text_kw(True)
        for p in t.doc:
            r = p.rect
            fs = min(r.width, r.height) / max(len(txt), 4) * 1.4
            center = fitz.Point(r.width / 2, r.height / 2)
            tw = tlen(txt, fontsize=fs)
            start = center - (tw / 2, -fs / 3)
            m = fitz.Matrix(-35 if r.height >= r.width else -20)
            pt = (start * p.derotation_matrix)
            morph = (center * p.derotation_matrix, m)
            p.insert_text(pt, txt, fontsize=fs, color=(0.8, 0.1, 0.1),
                          fill_opacity=0.15, stroke_opacity=0.15, rotate=p.rotation, morph=morph, overlay=True, **kw)
        self._pages_changed(t, t.cur_page)

    def redact_selection(self):
        t = self.need()
        if not t:
            return
        if not t.sel_lines:
            messagebox.showinfo(APP, "Najprije alatom 'Odabir teksta' (𝐈) označi tekst koji želiš trajno zacrniti.")
            return
        if not messagebox.askyesno(APP, "Odabrani tekst bit će TRAJNO uklonjen i zacrnjen.\nNastaviti?"):
            return
        pages = set()
        for pno, r in t.sel_lines:
            t.doc[pno].add_redact_annot(r, fill=(0, 0, 0))
            pages.add(pno)
        for pno in pages:
            t.doc[pno].apply_redactions()
        t.sel_lines, t.sel_text = [], ""
        self._pages_changed(t, t.cur_page)

    # ----------------------------------------------------------- alati
    def merge_pdfs(self):
        files = filedialog.askopenfilenames(title="Odaberi PDF-ove za spajanje (redoslijed odabira)",
                                            filetypes=[("PDF", "*.pdf"), ("Sve", "*.*")])
        if not files:
            return
        files = self.order_dialog(list(files))
        if not files:
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="spojeno.pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        out = fitz.open()
        for f in files:
            try:
                src = fitz.open(f)
                if not src.is_pdf:
                    src = fitz.open("pdf", src.convert_to_pdf())
                out.insert_pdf(src)
                src.close()
            except Exception as ex:
                messagebox.showwarning(APP, f"Preskačem {f}:\n{ex}")
        out.save(path, garbage=3, deflate=True)
        out.close()
        if messagebox.askyesno(APP, f"Spojeno {len(files)} datoteka.\nOtvoriti rezultat?"):
            self.open_file(path)

    def order_dialog(self, files):
        res = {"v": None}
        d = tk.Toplevel(self.root)
        d.title("Redoslijed datoteka")
        d.transient(self.root)
        lb = tk.Listbox(d, width=70, height=min(15, len(files) + 2), font=("Segoe UI", 10))
        lb.pack(side="left", padx=10, pady=10, fill="both", expand=True)
        for f in files:
            lb.insert("end", f)
        bf = tk.Frame(d)
        bf.pack(side="right", fill="y", padx=6, pady=10)

        def mv(dl):
            s = lb.curselection()
            if not s:
                return
            i = s[0]
            j = i + dl
            if 0 <= j < lb.size():
                v = lb.get(i)
                lb.delete(i)
                lb.insert(j, v)
                lb.selection_set(j)

        def rm():
            s = lb.curselection()
            if s:
                lb.delete(s[0])

        def ok():
            res["v"] = list(lb.get(0, "end"))
            d.destroy()
        tk.Button(bf, text="▲ Gore", command=lambda: mv(-1), width=10).pack(pady=2)
        tk.Button(bf, text="▼ Dolje", command=lambda: mv(1), width=10).pack(pady=2)
        tk.Button(bf, text="✕ Makni", command=rm, width=10).pack(pady=2)
        tk.Button(bf, text="Spoji ✔", command=ok, width=10, bg=BOJE["accent"], fg="white").pack(side="bottom", pady=2)
        d.grab_set()
        self.root.wait_window(d)
        return res["v"]

    def images_to_pdf(self):
        files = filedialog.askopenfilenames(title="Odaberi slike",
                                            filetypes=[("Slike", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.gif *.webp")])
        if not files:
            return
        files = self.order_dialog(list(files))
        if not files:
            return
        a4 = messagebox.askyesno(APP, "Postaviti slike na A4 stranice?\n(Ne = stranica veličine slike)")
        out = fitz.open()
        for f in files:
            try:
                if a4:
                    img = fitz.open(f)
                    r = img[0].rect
                    land = r.width > r.height
                    page = out.new_page(width=842 if land else 595, height=595 if land else 842)
                    page.insert_image(page.rect + (20, 20, -20, -20), filename=f, keep_proportion=True)
                else:
                    img = fitz.open(f)
                    out.insert_pdf(fitz.open("pdf", img.convert_to_pdf()))
            except Exception as ex:
                messagebox.showwarning(APP, f"Preskačem {os.path.basename(f)}: {ex}")
        if out.page_count == 0:
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="slike.pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        out.save(path, garbage=3, deflate=True)
        out.close()
        self.open_file(path)

    def export_image(self, pno=None):
        t = self.need()
        if not t:
            return
        pno = t.cur_page if pno is None else pno
        dpi = simpledialog.askinteger(APP, "Rezolucija (DPI):", initialvalue=200, minvalue=36, maxvalue=1200,
                                      parent=self.root)
        if not dpi:
            return
        base = os.path.splitext(os.path.basename(t.path or "stranica"))[0]
        path = filedialog.asksaveasfilename(defaultextension=".png", initialfile=f"{base}_str{pno + 1}.png",
                                            filetypes=[("PNG", "*.png"), ("JPEG", "*.jpg")])
        if not path:
            return
        pix = t.doc[pno].get_pixmap(dpi=dpi, annots=True)
        if path.lower().endswith((".jpg", ".jpeg")):
            pix.save(path, jpg_quality=92)
        else:
            pix.save(path)
        self.status("Slika spremljena: " + path)

    def export_all_images(self):
        t = self.need()
        if not t:
            return
        dpi = simpledialog.askinteger(APP, "Rezolucija (DPI):", initialvalue=150, minvalue=36, maxvalue=600,
                                      parent=self.root)
        if not dpi:
            return
        folder = filedialog.askdirectory(title="Mapa za slike")
        if not folder:
            return
        base = os.path.splitext(os.path.basename(t.path or "stranica"))[0]
        for p in t.doc:
            p.get_pixmap(dpi=dpi, annots=True).save(os.path.join(folder, f"{base}_{p.number + 1:03d}.png"))
            self.status(f"Izvoz {p.number + 1}/{t.doc.page_count}...")
            self.root.update_idletasks()
        messagebox.showinfo(APP, f"Izvezeno {t.doc.page_count} slika u:\n{folder}")

    def extract_images(self):
        t = self.need()
        if not t:
            return
        folder = filedialog.askdirectory(title="Mapa za izvučene slike")
        if not folder:
            return
        seen, n = set(), 0
        for p in t.doc:
            for img in p.get_images(full=True):
                xref = img[0]
                if xref in seen:
                    continue
                seen.add(xref)
                try:
                    info = t.doc.extract_image(xref)
                    with open(os.path.join(folder, f"slika_str{p.number + 1}_{xref}.{info['ext']}"), "wb") as f:
                        f.write(info["image"])
                    n += 1
                except Exception:
                    pass
        messagebox.showinfo(APP, f"Izvučeno {n} slika.")

    def export_text(self):
        t = self.need()
        if not t:
            return
        base = os.path.splitext(os.path.basename(t.path or "dokument"))[0]
        path = filedialog.asksaveasfilename(defaultextension=".txt", initialfile=base + ".txt",
                                            filetypes=[("Tekst", "*.txt")])
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            for p in t.doc:
                f.write(f"===== Stranica {p.number + 1} =====\n")
                f.write(p.get_text(sort=True))
                f.write("\n")
        self.status("Tekst izvezen: " + path)

    def compress(self):
        t = self.need()
        if not t:
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="smanjeno.pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        before = len(t.doc.tobytes())
        src = fitz.open("pdf", t.doc.tobytes())
        try:
            if messagebox.askyesno(APP, "Smanjiti i kvalitetu slika? (manja datoteka, slike lošije)"):
                src.rewrite_images(dpi_threshold=160, dpi_target=120, quality=70)
        except Exception:
            pass
        try:
            src.subset_fonts()
        except Exception:
            pass
        src.save(path, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True)
        src.close()
        after = os.path.getsize(path)
        messagebox.showinfo(APP, f"Prije: {before / 1024:.0f} KB\nPoslije: {after / 1024:.0f} KB\n"
                                 f"Ušteda: {max(0, 100 - after / max(before, 1) * 100):.0f}%")

    def protect(self):
        t = self.need()
        if not t:
            return
        pw = simpledialog.askstring(APP, "Nova lozinka za otvaranje:", show="•", parent=self.root)
        if not pw:
            return
        pw2 = simpledialog.askstring(APP, "Ponovi lozinku:", show="•", parent=self.root)
        if pw != pw2:
            messagebox.showerror(APP, "Lozinke se ne podudaraju.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="zasticeno.pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if not path:
            return
        perm = fitz.PDF_PERM_PRINT | fitz.PDF_PERM_COPY | fitz.PDF_PERM_ANNOTATE | fitz.PDF_PERM_ACCESSIBILITY
        t.doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=pw, owner_pw=pw + "_vl", permissions=perm,
                   garbage=3, deflate=True)
        messagebox.showinfo(APP, "Spremljeno sa zaštitom (AES-256).")

    def unprotect(self):
        t = self.need()
        if not t:
            return
        if not t.doc.is_encrypted and not (t.doc.metadata or {}).get("encryption"):
            messagebox.showinfo(APP, "Dokument nije zaštićen lozinkom.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf", initialfile="bez_lozinke.pdf",
                                            filetypes=[("PDF", "*.pdf")])
        if path:
            t.doc.save(path, encryption=fitz.PDF_ENCRYPT_NONE, garbage=3, deflate=True)
            messagebox.showinfo(APP, "Spremljeno bez lozinke.")

    def delete_all_annots(self):
        t = self.need()
        if not t:
            return
        if not messagebox.askyesno(APP, "Izbrisati SVE bilješke, oznake i crteže iz dokumenta?"):
            return
        for p in t.doc:
            for an in list(p.annots() or []):
                if an.type[1] not in ("Link", "Widget", "Popup"):
                    p.delete_annot(an)
        self._pages_changed(t, t.cur_page)

    def word_count(self):
        t = self.need()
        if not t:
            return
        words = chars = imgs = 0
        for p in t.doc:
            txt = p.get_text()
            words += len(txt.split())
            chars += len(txt)
            imgs += len(p.get_images())
        size = os.path.getsize(t.path) if t.path and os.path.exists(t.path) else len(t.doc.tobytes())
        messagebox.showinfo(APP, f"Stranica: {t.doc.page_count}\nRiječi: {words:,}\nZnakova: {chars:,}\n"
                                 f"Slika: {imgs}\nVeličina: {size / 1024:.0f} KB".replace(",", "."))

    # ----------------------------------------------------------- svojstva / ispis
    def properties(self):
        t = self.need()
        if not t:
            return
        md = dict(t.doc.metadata or {})
        d = tk.Toplevel(self.root)
        d.title("Svojstva dokumenta")
        d.transient(self.root)
        d.configure(bg=BOJE["bg"])
        fields = [("title", "Naslov"), ("author", "Autor"), ("subject", "Predmet"), ("keywords", "Ključne riječi"),
                  ("creator", "Izradio (program)"), ("producer", "PDF proizvođač")]
        vars_ = {}
        for i, (k, lab) in enumerate(fields):
            tk.Label(d, text=lab, bg=BOJE["bg"], fg=BOJE["fg"]).grid(row=i, column=0, sticky="e", padx=8, pady=3)
            v = tk.StringVar(value=md.get(k, "") or "")
            ttk.Entry(d, textvariable=v, width=50).grid(row=i, column=1, padx=8, pady=3)
            vars_[k] = v
        size = os.path.getsize(t.path) if t.path and os.path.exists(t.path) else 0
        r = t.doc[0].rect
        info = (f"Datoteka: {t.path or '(nije spremljeno)'}\nVeličina: {size / 1024:.1f} KB    "
                f"Stranica: {t.doc.page_count}\nFormat: {md.get('format', '')}    "
                f"Veličina stranice: {r.width / 72 * 25.4:.0f} × {r.height / 72 * 25.4:.0f} mm\n"
                f"Šifriranje: {md.get('encryption') or 'nema'}\n"
                f"Stvoreno: {md.get('creationDate', '')}    Izmijenjeno: {md.get('modDate', '')}")
        tk.Label(d, text=info, bg=BOJE["bg"], fg=BOJE["muted"], justify="left").grid(
            row=len(fields), column=0, columnspan=2, sticky="w", padx=8, pady=8)

        def ok():
            new = dict(md)
            for k, v in vars_.items():
                new[k] = v.get()
            try:
                t.doc.set_metadata({k: new.get(k, "") for k in ("title", "author", "subject", "keywords",
                                                                 "creator", "producer", "creationDate", "modDate")})
                t.set_modified()
            except Exception as ex:
                messagebox.showerror(APP, str(ex))
            d.destroy()
        tk.Button(d, text="Spremi", command=ok, bg=BOJE["accent"], fg="white", relief="flat", padx=12).grid(
            row=len(fields) + 1, column=1, sticky="e", padx=8, pady=8)

    def print_doc(self):
        t = self.need()
        if not t:
            return
        if not sys.platform.startswith("win"):
            fd, path = tempfile.mkstemp(suffix=".pdf", prefix="ladja_ispis_")
            os.close(fd)
            t.doc.save(path)
            try:
                subprocess.Popen(["lpr", path])
                self.status("Poslano na zadani pisač.")
            except Exception as ex:
                messagebox.showerror(APP, f"Ispis nije uspio:\n{ex}")
            return
        try:
            import win32print  # noqa: F401
            import win32ui  # noqa: F401
            from PIL import ImageWin  # noqa: F401
        except ImportError:
            messagebox.showerror(APP, "Za ispis nedostaju paketi.\n\nU terminalu pokreni:\n"
                                      "  pip install pywin32 pillow\n\n(U instaliranoj verziji ovo je već uključeno.)")
            return
        self.print_dialog(t)

    def print_dialog(self, t):
        import win32print
        try:
            printers = [p[2] for p in win32print.EnumPrinters(
                win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS)]
        except Exception:
            printers = []
        if not printers:
            messagebox.showerror(APP, "Na ovom računalu nije instaliran nijedan pisač.")
            return
        try:
            default = win32print.GetDefaultPrinter()
        except Exception:
            default = printers[0]
        if not hasattr(self, "_devmodes"):
            self._devmodes = {}
        n = t.doc.page_count

        d = tk.Toplevel(self.root)
        d.title("Ispis")
        d.transient(self.root)
        d.resizable(False, False)
        d.configure(bg=BOJE["bg"])
        frm = tk.Frame(d, bg=BOJE["bg"], padx=16, pady=12)
        frm.pack(fill="both")

        def lab(txt, r):
            tk.Label(frm, text=txt, bg=BOJE["bg"], fg=BOJE["fg"]).grid(row=r, column=0, sticky="w", pady=5)

        lab("Pisač:", 0)
        pr = tk.StringVar(value=self.cfg.get("pisac") if self.cfg.get("pisac") in printers else
                          (default if default in printers else printers[0]))
        pf = tk.Frame(frm, bg=BOJE["bg"])
        pf.grid(row=0, column=1, sticky="w")
        ttk.Combobox(pf, textvariable=pr, values=printers, state="readonly", width=38).pack(side="left")
        ttk.Button(pf, text="Svojstva...", command=lambda: props()).pack(side="left", padx=6)
        mem_info = tk.Label(frm, text="", bg=BOJE["bg"], fg=BOJE["muted"], font=("Segoe UI", 9))
        mem_info.grid(row=9, column=1, sticky="w")
        pc0 = self._pcfg(pr.get())

        lab("Stranice:", 1)
        rng = tk.StringVar(value="sve")
        rf = tk.Frame(frm, bg=BOJE["bg"])
        rf.grid(row=1, column=1, sticky="w")
        custom = tk.StringVar(value=f"1-{n}")
        for val, txt in (("sve", f"Sve ({n})"), ("trenutna", f"Trenutna ({t.cur_page + 1})"), ("raspon", "Raspon:")):
            tk.Radiobutton(rf, text=txt, variable=rng, value=val, bg=BOJE["bg"], fg=BOJE["fg"],
                           selectcolor=BOJE["panel2"], activebackground=BOJE["bg"],
                           activeforeground=BOJE["fg"]).pack(side="left")
        e = ttk.Entry(rf, textvariable=custom, width=12)
        e.pack(side="left")
        e.bind("<FocusIn>", lambda ev: rng.set("raspon"))

        lab("Broj kopija:", 2)
        copies = tk.IntVar(value=1)
        ttk.Spinbox(frm, from_=1, to=99, textvariable=copies, width=5).grid(row=2, column=1, sticky="w")

        lab("Veličina:", 3)
        fit = tk.StringVar(value=pc0.get("velicina", self.cfg.get("ispis_velicina", "prilagodi")))
        ff = tk.Frame(frm, bg=BOJE["bg"])
        ff.grid(row=3, column=1, sticky="w")
        for val, txt in (("prilagodi", "Prilagodi papiru"), ("stvarna", "Stvarna veličina")):
            tk.Radiobutton(ff, text=txt, variable=fit, value=val, bg=BOJE["bg"], fg=BOJE["fg"],
                           selectcolor=BOJE["panel2"], activebackground=BOJE["bg"],
                           activeforeground=BOJE["fg"]).pack(side="left")

        lab("Obostrano:", 4)
        DUPLEX = ["Ne (jednostrano)", "Da — okreni po dužoj strani (obično)",
                  "Da — okreni po kraćoj strani (bilježnica)", "Ručno — pisač ne zna sam okretati"]
        dup = tk.StringVar(value=DUPLEX[min(3, max(0, int(pc0.get("obostrano", self.cfg.get("ispis_obostrano", 0)))))])
        df = tk.Frame(frm, bg=BOJE["bg"])
        df.grid(row=4, column=1, sticky="w")
        ttk.Combobox(df, textvariable=dup, values=DUPLEX, state="readonly", width=38).pack(side="left")
        dup_info = tk.Label(frm, text="", bg=BOJE["bg"], fg=BOJE["muted"], font=("Segoe UI", 9))
        dup_info.grid(row=5, column=1, sticky="w")

        def check_duplex(*_):
            ok = self._printer_has_duplex(pr.get())
            if ok is True:
                dup_info.configure(text="✔ Ovaj pisač sam ispisuje obostrano.")
            elif ok is False:
                dup_info.configure(text="Ovaj pisač ne zna sam obostrano. Odaberi \"Ručno\".")
                if DUPLEX.index(dup.get()) in (1, 2):
                    dup.set(DUPLEX[3])
            else:
                dup_info.configure(text="")
        annots = tk.BooleanVar(value=bool(pc0.get("biljeske", True)))
        gray = tk.BooleanVar(value=bool(pc0.get("sivo", self.cfg.get("ispis_sivo", False))))

        def load_printer(*_):
            """Promjena pisača -> vrati postavke koje su zadnji put korištene s tim pisačem."""
            pc = self._pcfg(pr.get())
            if pc:
                fit.set(pc.get("velicina", fit.get()))
                dup.set(DUPLEX[min(3, max(0, int(pc.get("obostrano", 0))))])
                gray.set(bool(pc.get("sivo", False)))
                annots.set(bool(pc.get("biljeske", True)))
                mem_info.configure(text="✔ Vraćene zadnje postavke za ovaj pisač" +
                                        (" (i Svojstva)" if pc.get("dm") else ""))
            else:
                mem_info.configure(text="")
            check_duplex()

        def props():
            dm = self._printer_props(pr.get(), d)
            if dm is None:
                return
            # ono što je odabrano u prozoru pisača prenesi i u ovaj prozor
            dv = getattr(dm, "Duplex", 0)
            if dv in (1, 2, 3) and DUPLEX.index(dup.get()) != 3:
                dup.set(DUPLEX[{1: 0, 2: 1, 3: 2}[dv]])
            if getattr(dm, "Color", 0) == 1:
                gray.set(True)
            elif getattr(dm, "Color", 0) == 2:
                gray.set(False)
            mem_info.configure(text="✔ Svojstva pisača zapamćena")
        pr.trace_add("write", load_printer)
        load_printer()
        for r, (var, txt) in enumerate(((annots, "Ispiši bilješke, oznake i potpise"),
                                        (gray, "Crno-bijelo (štedi boju)")), start=6):
            tk.Checkbutton(frm, text=txt, variable=var, bg=BOJE["bg"], fg=BOJE["fg"], selectcolor=BOJE["panel2"],
                           activebackground=BOJE["bg"], activeforeground=BOJE["fg"]).grid(
                row=r, column=1, sticky="w")

        info = tk.Label(frm, text="", bg=BOJE["bg"], fg=BOJE["muted"])
        info.grid(row=8, column=0, columnspan=2, sticky="w", pady=(8, 0))

        def go(_=None):
            try:
                if rng.get() == "sve":
                    pages = list(range(n))
                elif rng.get() == "trenutna":
                    pages = [t.cur_page]
                else:
                    pages = parse_range(custom.get(), n)
                k = max(1, int(copies.get()))
            except Exception:
                messagebox.showerror(APP, "Neispravan raspon stranica ili broj kopija.", parent=d)
                return
            mode = DUPLEX.index(dup.get())
            self.cfg["pisac"] = pr.get()
            self.cfg["ispis_velicina"] = fit.get()
            self.cfg["ispis_sivo"] = gray.get()
            self.cfg["ispis_obostrano"] = mode
            pc = self.cfg.setdefault("pisaci", {}).setdefault(pr.get(), {})
            pc.update(velicina=fit.get(), sivo=gray.get(), obostrano=mode, biljeske=annots.get())
            save_cfg(self.cfg)
            for w in (ok_btn, cancel_btn):
                w.configure(state="disabled")
            d.unbind("<Return>")
            d.unbind("<Escape>")
            d.protocol("WM_DELETE_WINDOW", lambda: None)

            def unlock():
                for w in (ok_btn, cancel_btn):
                    w.configure(state="normal")
                d.bind("<Return>", go)
                d.bind("<Escape>", lambda ev: d.destroy())
                d.protocol("WM_DELETE_WINDOW", d.destroy)
            prog = lambda txt: (info.configure(text=txt), d.update_idletasks())  # noqa: E731
            args = (fit.get() == "prilagodi", annots.get(), gray.get(), prog)
            try:
                if mode == 3 and len(pages) > 1:
                    odd, even = pages[0::2], pages[1::2]
                    for _ in range(k):
                        self._print_pages(t, pr.get(), odd, 1, *args, duplex=1)
                        if not messagebox.askokcancel(
                                APP, f"Prva strana je ispisana ({len(odd)} list(a)).\n\n"
                                     "1. Uzmi ispisane papire iz pisača (ne mijenjaj im redoslijed).\n"
                                     "2. Okreni ih i vrati u ladicu tako da se ispisuje na praznu stranu, "
                                     "a vrh stranice ide prvi u pisač.\n"
                                     "3. Klikni U redu za ispis druge strane.\n\n"
                                     "Savjet: probaj prvo s 2 lista da vidiš kako tvoj pisač uvlači papir.",
                                parent=d):
                            break
                        self._print_pages(t, pr.get(), even, 1, *args, duplex=1)
                else:
                    self._print_pages(t, pr.get(), pages, k, *args,
                                      duplex={0: 1, 1: 2, 2: 3}.get(mode, 1))
            except Exception as ex:
                messagebox.showerror(APP, f"Ispis nije uspio:\n{ex}", parent=d)
                unlock()
                return
            d.destroy()
            self.status(f"Poslano na pisač {pr.get()}: {len(pages)} str. × {k}")

        bf = tk.Frame(d, bg=BOJE["bg"])
        bf.pack(fill="x", padx=16, pady=(0, 14))
        ok_btn = tk.Button(bf, text="  🖨  Ispiši  ", command=go, bg=BOJE["accent"], fg="white", relief="flat",
                           font=("Segoe UI", 10, "bold"), padx=10, pady=4)
        ok_btn.pack(side="right")
        cancel_btn = tk.Button(bf, text="Odustani", command=d.destroy, relief="flat", padx=10, pady=4)
        cancel_btn.pack(side="right", padx=8)
        d.bind("<Return>", go)
        d.bind("<Escape>", lambda ev: d.destroy())
        d.grab_set()
        ok_btn.focus_set()

    # polja DEVMODE-a koja se pamte po pisaču (zastavica u dm.Fields)
    DM_POLJA = (("Orientation", 0x1), ("PaperSize", 0x2), ("DefaultSource", 0x200), ("PrintQuality", 0x400),
                ("Color", 0x800), ("Duplex", 0x1000), ("Collate", 0x8000), ("MediaType", 0x2000000))

    def _pcfg(self, name):
        return dict(self.cfg.get("pisaci", {}).get(name, {}))

    def _default_devmode(self, name):
        """Zadane postavke pisača + ono što je korisnik zadnji put odabrao u Svojstvima."""
        import win32print
        h = win32print.OpenPrinter(name)
        try:
            dm = win32print.GetPrinter(h, 2)["pDevMode"]
        finally:
            win32print.ClosePrinter(h)
        saved = self._pcfg(name).get("dm") or {}
        for key, flag in self.DM_POLJA:
            if key in saved:
                try:
                    setattr(dm, key, int(saved[key]))
                    dm.Fields = dm.Fields | flag
                except Exception:
                    pass
        return dm

    def _printer_props(self, name, parent):
        """Otvori prozor postavki pisača (obostrano, papir, ladica, kvaliteta...). Vraća devmode ili None."""
        import win32print
        import win32con
        try:
            dm = self._devmodes.get(name) or self._default_devmode(name)
            h = win32print.OpenPrinter(name)
            try:
                hwnd = int(parent.wm_frame(), 16)
                r = win32print.DocumentProperties(hwnd, h, name, dm, dm,
                                                  win32con.DM_IN_PROMPT | win32con.DM_IN_BUFFER |
                                                  win32con.DM_OUT_BUFFER)
            finally:
                win32print.ClosePrinter(h)
            if r != 1:  # IDOK
                return None
            self._devmodes[name] = dm
            keep = {}
            for key, flag in self.DM_POLJA:
                if dm.Fields & flag:
                    try:
                        keep[key] = int(getattr(dm, key))
                    except Exception:
                        pass
            self.cfg.setdefault("pisaci", {}).setdefault(name, {})["dm"] = keep
            save_cfg(self.cfg)
            return dm
        except Exception as ex:
            messagebox.showerror(APP, f"Ne mogu otvoriti svojstva pisača:\n{ex}", parent=parent)
            return None

    def _printer_has_duplex(self, name):
        """True / False / None (ne zna se)."""
        try:
            import win32print
            h = win32print.OpenPrinter(name)
            try:
                port = win32print.GetPrinter(h, 2)["pPortName"]
            finally:
                win32print.ClosePrinter(h)
            return win32print.DeviceCapabilities(name, port, 7) == 1   # 7 = DC_DUPLEX
        except Exception:
            return None

    def _print_pages(self, t, name, pages, copies, fit, annots, gray, progress, duplex=None):
        import win32print
        import win32ui
        import win32gui
        import win32con
        from PIL import Image, ImageWin
        dm = self._devmodes.get(name)
        if dm is None:
            dm = self._default_devmode(name)
        if duplex:
            try:
                dm.Duplex = duplex          # 1 = jednostrano, 2 = duža strana, 3 = kraća strana
                dm.Fields = dm.Fields | 0x1000   # DM_DUPLEX
            except Exception:
                pass
        hdc = win32gui.CreateDC("WINSPOOL", name, dm)
        dc = win32ui.CreateDCFromHandle(hdc)
        try:
            pw = dc.GetDeviceCaps(win32con.HORZRES)      # ispisivo područje u točkicama
            ph = dc.GetDeviceCaps(win32con.VERTRES)
            dpix = dc.GetDeviceCaps(win32con.LOGPIXELSX)
            dpiy = dc.GetDeviceCaps(win32con.LOGPIXELSY)
            offx = dc.GetDeviceCaps(win32con.PHYSICALOFFSETX)
            offy = dc.GetDeviceCaps(win32con.PHYSICALOFFSETY)
            rdpi = max(150, min(300, dpix))                 # rezolucija iscrtavanja
            title = os.path.basename(t.path) if t.path else "Lađa PDF"
            dc.StartDoc(title)
            done = 0
            seq = []
            for _ in range(copies):
                seq += pages
                if duplex in (2, 3) and copies > 1 and len(pages) % 2:
                    seq.append(None)     # prazna stranica da iduća kopija krene na novom listu
            total = len(seq)
            for pno in seq:
                if pno is None:
                    dc.StartPage()
                    dc.EndPage()
                    continue
                done += 1
                progress(f"Ispisujem {done}/{total}...")
                page = t.doc[pno]
                r = page.rect
                rotate = (r.width > r.height) != (pw > ph)
                pg_w_in, pg_h_in = r.width / 72, r.height / 72
                if rotate:
                    pg_w_in, pg_h_in = pg_h_in, pg_w_in
                if fit:
                    sc = min(pw / (pg_w_in * dpix), ph / (pg_h_in * dpiy))
                    w, h = int(pg_w_in * dpix * sc), int(pg_h_in * dpiy * sc)
                    x0, y0 = (pw - w) // 2, (ph - h) // 2
                else:
                    w, h = int(pg_w_in * dpix), int(pg_h_in * dpiy)
                    # stvarna veličina: poravnaj s rubom papira, ne s rubom ispisivog područja
                    x0 = (pw + 2 * offx - w) // 2 - offx
                    y0 = (ph + 2 * offy - h) // 2 - offy
                # iscrtaj u rezoluciji odredišta (ne veće od 300 dpi) — A3/A0 ne pune memoriju
                eff = max(72, min(rdpi, w / pg_w_in))
                pix = page.get_pixmap(dpi=int(eff), annots=annots, alpha=False,
                                      colorspace=fitz.csGRAY if gray else fitz.csRGB)
                img = Image.frombytes("L" if gray else "RGB", (pix.width, pix.height), pix.samples)
                pix = None
                if rotate:
                    img = img.rotate(90, expand=True)
                dc.StartPage()
                ImageWin.Dib(img).draw(dc.GetHandleOutput(), (x0, y0, x0 + w, y0 + h))
                dc.EndPage()
            dc.EndDoc()
        except Exception:
            try:
                dc.AbortDoc()
            except Exception:
                pass
            raise
        finally:
            dc.DeleteDC()

    def show_in_folder(self):
        t = self.need()
        if not t or not t.path:
            return
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(t.path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", t.path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(t.path)])

    # ----------------------------------------------------------- prezentacija
    def presentation(self):
        t = self.need()
        if not t:
            return
        w = tk.Toplevel(self.root)
        w.configure(bg="black")
        w.attributes("-fullscreen", True)
        cv = tk.Canvas(w, bg="black", highlightthickness=0, cursor="none")
        cv.pack(fill="both", expand=True)
        st = {"p": t.cur_page, "img": None}

        def show():
            w.update_idletasks()
            W, H = w.winfo_width(), w.winfo_height()
            page = t.doc[st["p"]]
            z = min(W / page.rect.width, H / page.rect.height)
            pix = page.get_pixmap(matrix=fitz.Matrix(z, z), annots=True)
            st["img"] = tk.PhotoImage(data=pix.tobytes("ppm"))
            cv.delete("all")
            cv.create_image(W / 2, H / 2, image=st["img"])
            cv.create_text(W - 20, H - 12, text=f"{st['p'] + 1} / {t.doc.page_count}", fill="#555", anchor="e")

        def step(d):
            n = st["p"] + d
            if 0 <= n < t.doc.page_count:
                st["p"] = n
                show()

        def close(_=None):
            t.goto(st["p"])
            w.destroy()
        for k in ("<Right>", "<Down>", "<Next>", "<space>", "<Return>", "<Button-1>"):
            w.bind(k, lambda e: step(1))
        for k in ("<Left>", "<Up>", "<Prior>", "<BackSpace>", "<Button-3>"):
            w.bind(k, lambda e: step(-1))
        w.bind("<Home>", lambda e: (st.update(p=0), show()))
        w.bind("<End>", lambda e: (st.update(p=t.doc.page_count - 1), show()))
        w.bind("<Escape>", close)
        w.bind("<F5>", close)
        w.focus_force()
        w.after(100, show)

    def shortcuts(self):
        messagebox.showinfo("Prečaci", """Ctrl+O  Otvori          Ctrl+S  Spremi
Ctrl+P  Ispiši          Ctrl+W  Zatvori karticu
Ctrl+F  Traži           F3 / Shift+F3  Sljedeći / prethodni
Ctrl+G  Idi na stranicu Ctrl+Z  Poništi bilješku
Ctrl+C  Kopiraj odabir  Ctrl+A  Odaberi tekst stranice
Ctrl + kotačić  Zoom    Ctrl+0 / 1 / 2  100% / širina / stranica
Ctrl+R / Ctrl+L  Rotiraj stranicu
Ctrl+N  Noćni način     F4  Bočna traka
F5  Prezentacija        F11  Cijeli zaslon
← →  Stranica           PgUp / PgDn / Space  Pomicanje
H  Ruka   T  Odabir teksta   Esc  Natrag na ruku
Dvoklik na bilješku = uredi
Desni klik = izbornik (kopiraj, rotiraj, obriši...)
Srednji klik na karticu = zatvori""")


def samotest(out):
    """Provjera izgrađenog .exe-a (koristi GitHub Actions)."""
    try:
        d = fitz.open()
        p = d.new_page()
        p.insert_text((72, 72), "Lađa PDF test čćžšđ")
        p.add_highlight_annot(p.search_for("test"))
        pix = p.get_pixmap(dpi=50)
        r = tk.Tk()
        tk.PhotoImage(master=r, data=pix.tobytes("ppm"))
        r.destroy()
        if sys.platform.startswith("win"):
            import win32print, win32ui, win32gui, win32con  # noqa: F401,E401
            from PIL import Image, ImageWin  # noqa: F401
            win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL)
        res = "OK"
    except Exception as ex:
        res = f"GRESKA: {ex!r}"
    with open(out, "w", encoding="utf-8") as f:
        f.write(res)


def main():
    if "--samotest" in sys.argv:
        samotest(sys.argv[-1])
        return
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    try:
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        root.iconbitmap(default=os.path.join(base, "ladja.ico"))
    except Exception:
      try:
        ico = tk.PhotoImage(width=32, height=32)
        ico.put("#8a5a2b", to=(2, 18, 30, 26))
        ico.put("#ffffff", to=(10, 4, 22, 18))
        ico.put("#c0392b", to=(12, 9, 20, 12))
        root.iconphoto(True, ico)
      except Exception:
        pass
    App(root, sys.argv[1:])
    root.mainloop()


if __name__ == "__main__":
    main()
