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
TEME = {
    "Svijetla": {"bg": "#e9eef5", "panel": "#f7f9fc", "panel2": "#dde5ef", "fg": "#1b2533", "muted": "#566175",
                 "accent": "#1f6fb2", "accent2": "#e8890c", "canvas": "#c5d0dd", "sel": "#1f6fb2",
                 "sep": "#b8c3d1", "shadow": "#98a5b6", "title": "#1b2533", "link": "#1f5f99", "btn_fg": "#ffffff",
                 "ikona": "#24364d"},
    "Plava": {"bg": "#1e3a5c", "panel": "#24476f", "panel2": "#2f5a88", "fg": "#f1f5fa", "muted": "#bccbdd",
              "accent": "#f0a030", "accent2": "#ffcc4d", "canvas": "#58779a", "sel": "#f0a030",
              "sep": "#3f6a9a", "shadow": "#16304a", "title": "#ffffff", "link": "#ffe08a", "btn_fg": "#1e3a5c",
              "ikona": "#f1f5fa"},
    "Tamna": {"bg": "#1f2430", "panel": "#272d3b", "panel2": "#2f3647", "fg": "#e6e9ef", "muted": "#9aa3b5",
              "accent": "#2e8bc0", "accent2": "#f0a030", "canvas": "#3a4152", "sel": "#2e8bc0",
              "sep": "#444b5c", "shadow": "#1a1e27", "title": "#ffffff", "link": "#cfe6ff", "btn_fg": "#ffffff",
              "ikona": "#e6e9ef"},
}
BOJE = dict(TEME["Svijetla"])


def postavi_temu(ime):
    BOJE.clear()
    BOJE.update(TEME.get(ime, TEME["Svijetla"]))


OZNAKE_BOJE = {"Žuta": (1, 0.93, 0.2), "Zelena": (0.4, 0.9, 0.4), "Plava": (0.4, 0.75, 1),
               "Ružičasta": (1, 0.5, 0.75), "Crvena": (0.9, 0.15, 0.15), "Crna": (0, 0, 0)}

ALATI = [  # ključ, natpis ispod ikone, opis
    ("ruka", "Ruka", "Ruka — pomicanje, linkovi, popunjavanje obrazaca (H)"),
    ("tekst", "Odaberi", "Odabir teksta — povuci za kopiranje (T)"),
    ("highlight", "Marker", "Označi tekst (marker)"),
    ("underline", "Podcrtaj", "Podcrtaj tekst"),
    ("strike", "Precrtaj", "Precrtaj tekst"),
    ("note", "Bilješka", "Ljepljiva bilješka"),
    ("freetext", "Tekst", "Tekstni okvir — piši po stranici"),
    ("fill", "Ispuni", "Brzo ispuni — tekst, današnji datum, kvačica ✓ ili križić ✗"),
    ("ink", "Crtaj", "Slobodno crtanje"),
    ("rect", "Okvir", "Pravokutnik"),
    ("circle", "Krug", "Krug / elipsa"),
    ("arrow", "Strelica", "Strelica"),
    ("sign", "Potpis", "Potpis — klikni gdje ga želiš staviti"),
    ("stamp", "Pečat", "Pečat (ODOBRENO, PLAĆENO...)"),
    ("image", "Slika", "Slika / pečat tvrtke / skenirani potpis iz datoteke"),
    ("eraser", "Gumica", "Gumica — klikni na bilješku za brisanje"),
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


_ZAMJENE = str.maketrans({"č": "c", "ć": "c", "š": "s", "ž": "z", "đ": "d"})
_STOP = {"kako", "da", "se", "je", "u", "na", "i", "za", "mi", "me", "moze", "mogu", "li", "sto", "ne", "znam",
         "zelim", "hocu", "treba", "trebam", "neki", "neku", "nesto", "jedan", "jednu", "to", "ovo", "taj", "bi",
         "s", "sa", "iz", "od", "do", "po", "kad", "gdje", "di", "a", "ali", "ili", "moj", "moju", "mog", "svoj",
         "svoju", "ga", "ju", "ih", "the", "kao", "malo", "jos", "sve", "napraviti", "napravit", "uciniti"}


def norm_tokens(text):
    t = text.lower().translate(_ZAMJENE).replace("dj", "d")
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return [w for w in t.split() if w and w not in _STOP]


def _sim(q, e):
    if q == e:
        return 1.0
    n = 0
    for a, b in zip(q, e):
        if a != b:
            break
        n += 1
    if n >= 4 or (n >= 3 and min(len(q), len(e)) <= 4):
        return 0.6 + 0.4 * n / max(len(q), len(e))
    if len(q) >= 4:
        import difflib
        r = difflib.SequenceMatcher(None, q, e).ratio()
        if r >= 0.78:
            return r * 0.85
    return 0.0


def guide_search(entries, query, limit=10):
    q = norm_tokens(query)
    if not q:
        return []
    qtxt = " ".join(q)
    scored = []
    for e in entries:
        tok = e.get("_tok") or set()
        sc = 0.0
        for w in q:
            best = max((_sim(w, t) for t in tok), default=0.0)
            sc += best if w != "pdf" else best * 0.2
        if len(q) > 1 and qtxt in e.get("_txt", ""):
            sc += 1.5
        if sc > 0.55:
            scored.append((sc, e))
    scored.sort(key=lambda x: -x[0])
    return [e for _, e in scored[:limit]]


def racun_iz_xml(data):
    """Kratak čitljivi prikaz e-Računa (UBL 2.1 / EN 16931). Vraća None ako nije račun."""
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(data)
    except Exception:
        return None

    def ln(el):
        return el.tag.split("}")[-1]
    if ln(root) not in ("Invoice", "CreditNote", "CrossIndustryInvoice"):
        return None

    def first(el, *path):
        cur = [el]
        for p in path:
            nxt = []
            for c in cur:
                nxt += [x for x in c if ln(x) == p]
            cur = nxt
            if not cur:
                return None
        return cur[0]

    def txt(el, *path):
        x = first(el, *path)
        return (x.text or "").strip() if x is not None else ""

    def party(tag):
        p = first(root, tag, "Party")
        if p is None:
            return ""
        name = txt(p, "PartyLegalEntity", "RegistrationName") or txt(p, "PartyName", "Name")
        oib = txt(p, "PartyTaxScheme", "CompanyID") or txt(p, "PartyLegalEntity", "CompanyID")
        adr = ", ".join(x for x in (txt(p, "PostalAddress", "StreetName"), txt(p, "PostalAddress", "CityName")) if x)
        return "\n   ".join(x for x in (name, ("OIB/PDV ID: " + oib) if oib else "", adr) if x)
    out = [("Odobrenje" if ln(root) == "CreditNote" else "Račun") + f" broj: {txt(root, 'ID')}",
           f"Datum izdavanja: {txt(root, 'IssueDate')}    Dospijeće: {txt(root, 'DueDate')}", "",
           "Prodavatelj:\n   " + party("AccountingSupplierParty"), "",
           "Kupac:\n   " + party("AccountingCustomerParty"), "", "Stavke:"]
    for line in [x for x in root if ln(x) in ("InvoiceLine", "CreditNoteLine")]:
        qty = txt(line, "InvoicedQuantity") or txt(line, "CreditedQuantity")
        out.append(f"   • {txt(line, 'Item', 'Name')}   {qty} × {txt(line, 'Price', 'PriceAmount')}"
                   f"   = {txt(line, 'LineExtensionAmount')}")
    cur = txt(root, "DocumentCurrencyCode")
    out += ["", f"Osnovica: {txt(root, 'LegalMonetaryTotal', 'TaxExclusiveAmount')} {cur}",
            f"PDV: {txt(root, 'TaxTotal', 'TaxAmount')} {cur}",
            f"ZA PLATITI: {txt(root, 'LegalMonetaryTotal', 'PayableAmount')} {cur}"]
    iban = txt(root, "PaymentMeans", "PayeeFinancialAccount", "ID")
    if iban:
        out.append(f"IBAN: {iban}    Poziv na broj: {txt(root, 'PaymentMeans', 'PaymentID')}")
    return "\n".join(out)


def office_u_pdf(path):
    """Word/Excel/PowerPoint -> PDF preko instaliranog Microsoft Officea, inače LibreOffice. Vraća putanju PDF-a."""
    path = os.path.abspath(path)
    ext = os.path.splitext(path)[1].lower()
    out_dir = tempfile.mkdtemp(prefix="ladja_office_")
    out = os.path.join(out_dir, os.path.splitext(os.path.basename(path))[0] + ".pdf")
    errors = []
    if sys.platform.startswith("win"):
        try:
            import win32com.client
            if ext in (".doc", ".docx", ".rtf", ".odt"):
                app = win32com.client.DispatchEx("Word.Application")
                app.Visible = False
                try:
                    d = app.Documents.Open(path, ReadOnly=True, AddToRecentFiles=False)
                    d.ExportAsFixedFormat(out, 17)
                    d.Close(False)
                finally:
                    app.Quit()
            elif ext in (".xls", ".xlsx", ".ods", ".csv"):
                app = win32com.client.DispatchEx("Excel.Application")
                app.Visible = False
                app.DisplayAlerts = False
                try:
                    wb = app.Workbooks.Open(path, ReadOnly=True)
                    wb.ExportAsFixedFormat(0, out)
                    wb.Close(False)
                finally:
                    app.Quit()
            elif ext in (".ppt", ".pptx", ".odp"):
                app = win32com.client.DispatchEx("PowerPoint.Application")
                try:
                    pr = app.Presentations.Open(path, ReadOnly=True, WithWindow=False)
                    pr.SaveAs(out, 32)
                    pr.Close()
                finally:
                    app.Quit()
            if os.path.isfile(out):
                return out
        except Exception as ex:
            errors.append(f"Microsoft Office: {ex}")
    cands = ["soffice"]
    for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
        if base:
            cands.append(os.path.join(base, "LibreOffice", "program", "soffice.exe"))
    for c in cands:
        try:
            subprocess.run([c, "--headless", "--convert-to", "pdf", "--outdir", out_dir, path],
                           capture_output=True, timeout=180, creationflags=0x08000000 if os.name == "nt" else 0)
            if os.path.isfile(out):
                return out
        except Exception as ex:
            errors.append(f"LibreOffice: {ex}")
    raise RuntimeError("Za pretvorbu treba instaliran Microsoft Office ili LibreOffice.\n\n" + "\n".join(errors[:2]))


def centriraj(win, parent=None):
    """Postavi prozor na sredinu roditelja (ili ekrana)."""
    try:
        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        if w <= 1 or h <= 1:
            win.update()                     # prozor još nije prikazan -> neka se složi pa izmjeri
            w, h = win.winfo_width(), win.winfo_height()
        if w <= 1 or h <= 1:
            w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        if parent is not None and parent.winfo_viewable():
            px, py, pw, ph = parent.winfo_rootx(), parent.winfo_rooty(), parent.winfo_width(), parent.winfo_height()
        else:
            px, py, pw, ph = 0, 0, sw, sh
        x = min(max(0, px + (pw - w) // 2), max(0, sw - w))
        y = min(max(0, py + (ph - h) // 3), max(0, sh - h - 40))
        win.geometry(f"+{x}+{y}")
    except Exception:
        pass


def hexcol(rgb):
    return "#%02x%02x%02x" % tuple(int(c * 255) for c in rgb)


class Ikone:
    """Ikone u boji, nacrtane u kodu (ne ovise o fontovima sustava). Crta se 4x veće pa smanjuje."""

    def __init__(self, size):
        self.size = size
        self.cache = {}
        try:
            from PIL import Image, ImageDraw, ImageTk  # noqa: F401
            self.ok = True
        except Exception:
            self.ok = False

    def get(self, name):
        if not self.ok:
            return None
        if name in self.cache:
            return self.cache[name]
        from PIL import Image, ImageDraw, ImageTk
        fn = getattr(self, "i_" + name, None)
        if fn is None:
            return None
        im = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
        try:
            fn(ImageDraw.Draw(im), im)
        except Exception:
            return None
        im = im.resize((self.size, self.size), Image.LANCZOS)
        ph = ImageTk.PhotoImage(im)
        self.cache[name] = ph
        return ph

    # pomoćno
    @property
    def ink(self):
        return BOJE.get("ikona", "#24364d")

    def _font(self, px, bold=True):
        from PIL import ImageFont
        try:
            return ImageFont.truetype(unicode_font(bold) or "arial.ttf", px)
        except Exception:
            return ImageFont.load_default()

    def _text(self, d, xy, txt, px, fill):
        f = self._font(px)
        try:
            d.text(xy, txt, font=f, fill=fill, anchor="mm")
        except Exception:
            d.text(xy, txt, font=f, fill=fill)

    def _magnifier(self, d):
        d.ellipse((8, 8, 64, 64), fill="#dbeafe", outline=self.ink, width=8)
        d.line((56, 56, 88, 88), fill=self.ink, width=13)

    # ikone
    def i_open(self, d, im):
        d.rounded_rectangle((8, 16, 44, 32), 5, fill="#d9971a")
        d.rounded_rectangle((8, 24, 88, 80), 6, fill="#d9971a")
        d.polygon([(8, 40), (94, 40), (84, 82), (8, 82)], fill="#f6c343")

    def i_save(self, d, im):
        d.rounded_rectangle((10, 8, 86, 88), 10, fill="#2f6fd6")
        d.rectangle((24, 12, 72, 40), fill="#ffffff")
        d.rectangle((56, 16, 66, 36), fill="#2f6fd6")
        d.rounded_rectangle((22, 54, 74, 84), 4, fill="#e8eef8")

    def i_print(self, d, im):
        d.rectangle((26, 6, 70, 36), fill="#ffffff", outline=self.ink, width=4)
        d.rounded_rectangle((6, 30, 90, 70), 10, fill="#5f6f82")
        d.rectangle((22, 56, 74, 90), fill="#ffffff", outline=self.ink, width=4)
        for y in (66, 76):
            d.line((30, y, 66, y), fill="#8a97a8", width=4)
        d.ellipse((74, 38, 82, 46), fill="#4cd964")

    def i_mail(self, d, im):
        d.rounded_rectangle((6, 20, 90, 78), 6, fill="#ffffff", outline="#2f6fd6", width=7)
        d.line((8, 24, 48, 54, 88, 24), fill="#2f6fd6", width=7, joint="curve")

    def _circle_arrow(self, d, left):
        d.ellipse((6, 6, 90, 90), fill=BOJE["accent"])
        pts = [(60, 26), (60, 70), (30, 48)] if left else [(36, 26), (36, 70), (66, 48)]
        d.polygon(pts, fill="#ffffff")

    def i_prev(self, d, im):
        self._circle_arrow(d, True)

    def i_next(self, d, im):
        self._circle_arrow(d, False)

    def i_zoomout(self, d, im):
        self._magnifier(d)
        d.line((22, 36, 50, 36), fill=self.ink, width=8)

    def i_zoomin(self, d, im):
        self.i_zoomout(d, im)
        d.line((36, 22, 36, 50), fill=self.ink, width=8)

    def i_search(self, d, im):
        self._magnifier(d)

    def i_rotate(self, d, im):
        import math
        d.arc((12, 12, 84, 84), start=-60, end=210, fill=BOJE["accent"], width=11)
        a = math.radians(-60)
        cx, cy = 48 + 36 * math.cos(a), 48 + 36 * math.sin(a)
        d.polygon([(cx + 14, cy - 2), (cx - 14, cy - 10), (cx - 2, cy + 18)], fill=BOJE["accent"])

    def i_night(self, d, im):
        d.ellipse((10, 10, 86, 86), fill="#f4c542")
        d.ellipse((34, -2, 104, 64), fill=(0, 0, 0, 0))

    def i_present(self, d, im):
        d.rounded_rectangle((4, 10, 92, 66), 6, fill="#2b3a4f")
        d.polygon([(40, 24), (40, 52), (62, 38)], fill="#ffffff")
        d.line((48, 66, 48, 82), fill=self.ink, width=6)
        d.line((28, 86, 68, 86), fill=self.ink, width=6)

    def i_up(self, d, im):
        d.line((16, 62, 48, 30, 80, 62), fill=self.ink, width=11, joint="curve")

    def i_down(self, d, im):
        d.line((16, 34, 48, 66, 80, 34), fill=self.ink, width=11, joint="curve")

    def i_guide(self, d, im):
        d.ellipse((4, 4, 92, 92), fill="#2fa35b")
        self._text(d, (48, 50), "?", 66, "#ffffff")

    def i_ruka(self, d, im):
        skin, edge = "#f3c58f", "#9a6a3a"
        for x, top in ((28, 18), (40, 10), (52, 12), (64, 20)):
            d.rounded_rectangle((x, top, x + 11, 58), 5, fill=skin, outline=edge, width=3)
        d.polygon([(10, 50), (20, 44), (30, 58), (28, 70)], fill=skin, outline=edge)
        d.rounded_rectangle((26, 44, 76, 90), 14, fill=skin, outline=edge, width=3)

    def i_tekst(self, d, im):
        d.line((48, 14, 48, 82), fill=self.ink, width=8)
        d.line((32, 12, 64, 12), fill=self.ink, width=7)
        d.line((32, 84, 64, 84), fill=self.ink, width=7)
        d.rectangle((60, 34, 90, 62), fill="#9cc3ff")

    def i_highlight(self, d, im):
        d.rectangle((8, 74, 88, 90), fill="#ffe14d")
        d.polygon([(30, 60), (68, 22), (84, 38), (46, 76)], fill="#ffd21f", outline=self.ink, width=4)
        d.polygon([(30, 60), (46, 76), (24, 82)], fill=self.ink)

    def i_underline(self, d, im):
        self._text(d, (48, 40), "U", 62, self.ink)
        d.line((16, 84, 80, 84), fill=BOJE["accent"], width=9)

    def i_strike(self, d, im):
        self._text(d, (48, 48), "S", 66, self.ink)
        d.line((10, 50, 86, 50), fill="#e03b3b", width=9)

    def i_note(self, d, im):
        d.polygon([(10, 10), (86, 10), (86, 62), (62, 86), (10, 86)], fill="#ffe066", outline="#c9a400")
        d.polygon([(62, 86), (86, 62), (62, 62)], fill="#e0b800")
        for y in (28, 42, 56):
            d.line((22, y, 72 if y < 56 else 52, y), fill="#a07f00", width=5)

    def i_freetext(self, d, im):
        d.rounded_rectangle((8, 12, 88, 84), 8, fill="#ffffff", outline=self.ink, width=5)
        self._text(d, (48, 49), "T", 60, BOJE["accent"])

    def i_fill(self, d, im):
        d.rounded_rectangle((6, 24, 90, 74), 6, fill="#ffffff", outline=self.ink, width=5)
        d.line((20, 48, 36, 64, 66, 30), fill="#2fa35b", width=11, joint="curve")

    def i_ink(self, d, im):
        d.polygon([(22, 66), (64, 24), (78, 38), (36, 80)], fill="#ffb020", outline=self.ink, width=3)
        d.polygon([(64, 24), (72, 16), (86, 30), (78, 38)], fill="#ff7aa8", outline=self.ink, width=3)
        d.polygon([(22, 66), (36, 80), (12, 90)], fill="#f1d7a8", outline=self.ink, width=3)

    def i_rect(self, d, im):
        d.rounded_rectangle((10, 20, 86, 76), 4, outline="#2f6fd6", width=10)

    def i_circle(self, d, im):
        d.ellipse((10, 16, 86, 80), outline="#2fa35b", width=10)

    def i_arrow(self, d, im):
        d.line((14, 82, 70, 26), fill="#e03b3b", width=10)
        d.polygon([(86, 10), (52, 20), (76, 44)], fill="#e03b3b")

    def i_sign(self, d, im):
        import math
        d.line((8, 82, 88, 82), fill=BOJE["muted"], width=4)
        pts = [(10 + i * 2, 54 - 20 * math.sin(i / 4.0) * (1 - i / 50)) for i in range(38)]
        d.line(pts, fill="#1d3f9e", width=7, joint="curve")
        d.line((74, 30, 88, 62), fill="#1d3f9e", width=7)

    def i_stamp(self, d, im):
        d.ellipse((34, 4, 62, 30), fill="#b5332e")
        d.rectangle((42, 26, 54, 46), fill="#b5332e")
        d.rounded_rectangle((14, 44, 82, 66), 6, fill="#d9443c")
        d.rectangle((10, 66, 86, 76), fill="#7a1f1b")
        d.line((14, 88, 82, 88), fill="#d9443c", width=5)

    def i_image(self, d, im):
        d.rounded_rectangle((6, 12, 90, 84), 8, fill="#e8f1ff", outline=self.ink, width=5)
        d.ellipse((58, 22, 74, 38), fill="#f4c542")
        d.polygon([(12, 78), (38, 42), (56, 64), (66, 52), (86, 78)], fill="#2fa35b")

    def i_eraser(self, d, im):
        d.polygon([(16, 60), (54, 22), (84, 52), (46, 90)], fill="#ff8fb1", outline=self.ink, width=4)
        d.polygon([(16, 60), (31, 45), (61, 75), (46, 90)], fill="#8fb8ff", outline=self.ink, width=4)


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
        tk.Label(t, text=self.text, bg="#1b2533", fg="#ffffff", padx=6, pady=3,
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
        self.display_name = None   # npr. "Ugovor.docx.pdf" za pretvorene datoteke
        self.wcache = {}           # polja obrasca po stranici
        self.last_field = None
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

        pf = ttk.Frame(self.side)
        self.attlist = tk.Listbox(pf, bg=BOJE["panel"], fg=BOJE["fg"], bd=0, highlightthickness=0,
                                  selectbackground=BOJE["sel"], font=("Segoe UI", 9), activestyle="none")
        self.attlist.pack(fill="both", expand=True)
        self.attlist.bind("<Double-Button-1>", lambda e: self.app.attachment_open())
        bf = ttk.Frame(pf)
        bf.pack(fill="x")
        for txt, fn in (("Otvori", self.app.attachment_open), ("Spremi...", self.app.attachment_save),
                        ("Dodaj...", self.app.attachment_add)):
            ttk.Button(bf, text=txt, command=fn).pack(side="left", expand=True, fill="x", padx=1, pady=2)
        self.side.add(pf, text="Privici")
        self.att_frame = pf
        self.toc.bind("<Button-3>", self.toc_menu)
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
        self.fill_attachments()
        self.canvas.bind("<Tab>", lambda e: (self.next_field(), "break")[1])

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
        name = os.path.basename(self.path) if self.path else (self.display_name or "Bez naslova.pdf")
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
            c.create_rectangle(x0 + 3, y0 + 3, x0 + w + 3, y0 + h + 3, fill=BOJE["shadow"], outline="", tags="shadow")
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
        c.delete("form")
        if self.app.show_forms.get() and self.doc.is_form_pdf:
            for pno in vis:
                for r in self.widget_rects(pno):
                    c.create_rectangle(*self.to_canvas(pno, r), outline="#3d85d8", width=1, fill="#cfe2ff",
                                       stipple="gray25", tags="form")

    def widget_rects(self, pno):
        if pno not in self.wcache:
            try:
                page = self.doc[pno]
                self.wcache[pno] = [fitz.Rect(w.rect) for w in (page.widgets() or [])
                                    if w.field_type != fitz.PDF_WIDGET_TYPE_BUTTON]
            except Exception:
                self.wcache[pno] = []
        return self.wcache[pno]

    def field_order(self):
        out = []
        for p in self.doc:
            for w in p.widgets() or []:
                if w.field_type in (fitz.PDF_WIDGET_TYPE_BUTTON, fitz.PDF_WIDGET_TYPE_SIGNATURE):
                    continue
                r = fitz.Rect(w.rect) * p.rotation_matrix
                out.append((p.number, round(r.y0 / 6), r.x0, w.xref))
        out.sort()
        return [(pno, xref) for pno, _, _, xref in out]

    def next_field(self):
        if not self.doc.is_form_pdf:
            return
        order = self.field_order()
        if not order:
            return
        i = order.index(self.last_field) + 1 if self.last_field in order else 0
        pno, xref = order[i % len(order)]
        page = self.doc[pno]
        for w in page.widgets() or []:
            if w.xref == xref:
                self.goto(pno, fitz.Rect(w.rect))
                self.edit_widget(pno, w)
                return

    def invalidate(self, pno):
        if pno in self.items:
            self.canvas.delete(self.items.pop(pno))
            self.photos.pop(pno, None)
        self.thumb_photos.pop(pno, None)
        self.wcache.pop(pno, None)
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
        for idx, (lvl, title, page, *_) in enumerate(toc):
            par = parents.get(lvl - 1, "")
            iid = self.toc.insert(par, "end", text=title, values=(page, idx), open=lvl == 1)
            parents[lvl] = iid
        if not toc:
            self.toc.insert("", "end", text="(nema sadržaja — desni klik za dodavanje)", values=(0, -1))

    def toc_menu(self, e):
        iid = self.toc.identify_row(e.y)
        if iid:
            self.toc.selection_set(iid)
        idx = int(self.toc.item(iid, "values")[1]) if iid else -1
        m = tk.Menu(self.app.root, tearoff=0)
        m.add_command(label=f"Dodaj oznaku za stranicu {self.cur_page + 1}...", command=self.toc_add)
        if idx >= 0:
            m.add_command(label="Preimenuj...", command=lambda: self.toc_rename(idx))
            m.add_command(label="Postavi na trenutnu stranicu", command=lambda: self.toc_repage(idx))
            m.add_command(label="Obriši", command=lambda: self.toc_delete(idx))
        m.tk_popup(e.x_root, e.y_root)

    def _set_toc(self, toc):
        try:
            self.doc.set_toc(toc)
        except Exception as ex:
            messagebox.showerror(APP, f"Sadržaj se ne može spremiti:\n{ex}")
            return
        self.set_modified()
        self.structural = True
        self.fill_toc()

    def toc_add(self):
        t = simpledialog.askstring("Sadržaj", "Naziv oznake:", parent=self.app.root,
                                   initialvalue=f"Stranica {self.cur_page + 1}")
        if t:
            toc = self.doc.get_toc(simple=True)
            toc.append([1, t, self.cur_page + 1])
            self._set_toc(toc)

    def toc_rename(self, idx):
        toc = self.doc.get_toc(simple=True)
        t = simpledialog.askstring("Sadržaj", "Novi naziv:", parent=self.app.root, initialvalue=toc[idx][1])
        if t:
            toc[idx][1] = t
            self._set_toc(toc)

    def toc_repage(self, idx):
        toc = self.doc.get_toc(simple=True)
        toc[idx][2] = self.cur_page + 1
        self._set_toc(toc)

    def toc_delete(self, idx):
        toc = self.doc.get_toc(simple=True)
        lvl = toc[idx][0]
        end = idx + 1
        while end < len(toc) and toc[end][0] > lvl:
            end += 1
        del toc[idx:end]
        self._set_toc(toc)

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

    def fill_attachments(self):
        self.attlist.delete(0, "end")
        try:
            names = self.doc.embfile_names()
        except Exception:
            names = []
        self.att_names = names
        for n in names:
            try:
                size = self.doc.embfile_info(n).get("size", 0)
            except Exception:
                size = 0
            self.attlist.insert("end", f"📎 {n}  ({size / 1024:.0f} KB)")
        if not names:
            self.attlist.insert("end", "  (nema privitaka)")
        try:
            self.side.tab(self.att_frame, text=f"Privici ({len(names)})" if names else "Privici")
        except Exception:
            pass
        if names and any(n.lower().endswith(".xml") for n in names):
            self.app.status("📎 Dokument ima privitak (npr. e-Račun XML) — vidi karticu Privici lijevo.")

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
        elif mode == "fill":
            self.fill_menu(e, pno, cx, cy)
            return
        elif mode == "image":
            self.image_menu(e, pno, cx, cy)
            return
        elif mode == "crop":
            self.app.tool.set("ruka")
            self.app.tool_changed()
            if rect.width < 20 or rect.height < 20:
                return
            r = messagebox.askyesnocancel(APP, "Obrezati samo ovu stranicu?\n\nDa = samo ova stranica\n"
                                               "Ne = sve stranice iste veličine\nOdustani = ništa")
            if r is None:
                return
            ref = fitz.Rect(page.mediabox)
            targets = [pno] if r else [p.number for p in self.doc if fitz.Rect(p.mediabox) == ref]
            for i in targets:
                pg = self.doc[i]
                cb = pg.cropbox
                nr = (rect + (cb.x0, cb.y0, cb.x0, cb.y0)) & pg.mediabox
                try:
                    pg.set_cropbox(nr)
                except Exception as ex:
                    messagebox.showerror(APP, f"Obrezivanje nije uspjelo:\n{ex}")
                    return
            self.app._pages_changed(self, pno)
            return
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

    # ----------------------------------------------------------- brzo ispuni / slika
    def fill_menu(self, e, pno, cx, cy):
        import datetime
        today = datetime.date.today().strftime("%d.%m.%Y.")
        m = tk.Menu(self.app.root, tearoff=0)
        m.add_command(label="Aa   Upiši tekst...", command=lambda: self.place_fill(pno, cx, cy, "text"))
        m.add_command(label=f"📅   Današnji datum  ({today})", command=lambda: self.place_fill(pno, cx, cy, "date", today))
        m.add_command(label="✓   Kvačica", command=lambda: self.place_fill(pno, cx, cy, "check"))
        m.add_command(label="✗   Križić", command=lambda: self.place_fill(pno, cx, cy, "cross"))
        m.add_command(label="●   Točka", command=lambda: self.place_fill(pno, cx, cy, "dot"))
        if self.app.cfg.get("ime_prezime"):
            ime = self.app.cfg["ime_prezime"]
            m.add_command(label=f"👤   {ime}", command=lambda: self.place_fill(pno, cx, cy, "date", ime))
        m.add_separator()
        m.add_command(label="Postavi svoje ime za brzi upis...", command=self.app.set_full_name)
        m.tk_popup(e.x_root, e.y_root)

    def place_fill(self, pno, cx, cy, kind, txt=None):
        page = self.doc[pno]
        fs = max(8, round(self.app.width.get() * 5))
        col = (0.05, 0.05, 0.2)
        annot = None
        if kind in ("text", "date"):
            if kind == "text":
                txt = simpledialog.askstring("Ispuni", "Tekst:", parent=self.app.root)
                if not txt:
                    return
            # širina mjerena fontom koji ima č ć ž š đ (helv ih krivo mjeri), uz malo zalihe
            try:
                tw = fitz.get_text_length(txt, fontname="helv", fontsize=fs)
            except Exception:
                tw = 0
            try:
                tw = max(tw, text_kw(False)[1](txt, fontsize=fs))
            except Exception:
                tw = max(tw, len(txt) * fs * 0.65)
            w, h = tw * 1.15 + 18, fs * 1.6 + 6
            rect = self.disp_rect(pno, cx + (w / 2 - 3) * self.zoom, cy, w, h)
            annot = page.add_freetext_annot(rect, txt, fontsize=fs, fontname="helv", text_color=col,
                                            rotate=page.rotation)
        else:
            sz = fs * 1.2
            x0, y0, _, _ = self.layout[pno]
            bx, by = (cx - x0) / self.zoom, (cy - y0) / self.zoom

            def P(dx, dy):
                pt = fitz.Point(bx + dx * sz, by + dy * sz) * page.derotation_matrix
                return (pt.x, pt.y)
            if kind == "dot":
                annot = page.add_circle_annot(self.disp_rect(pno, cx, cy, sz * 0.5, sz * 0.5))
                annot.set_colors(stroke=col, fill=col)
            else:
                strokes = ([[P(-0.5, 0.0), P(-0.15, 0.4), P(0.55, -0.5)]] if kind == "check" else
                           [[P(-0.45, -0.45), P(0.45, 0.45)], [P(-0.45, 0.45), P(0.45, -0.45)]])
                annot = page.add_ink_annot(strokes)
                annot.set_colors(stroke=col)
                annot.set_border(width=max(1.2, fs / 7))
        annot.set_info(title="Ispuni")
        annot.update()
        self.undo.append((pno, annot.xref))
        self.after_edit(pno)

    def image_menu(self, e, pno, cx, cy):
        imgs = [p for p in self.app.cfg.get("slike", []) if os.path.exists(p)]
        m = tk.Menu(self.app.root, tearoff=0)
        for lab, v in (("mala", 90), ("srednja", 150), ("velika", 230)):
            m.add_radiobutton(label=f"Veličina: {lab}", value=v, variable=self.app.img_size)
        m.add_separator()
        for p in imgs:
            m.add_command(label="🖼   " + os.path.basename(p), command=lambda p=p: self.place_image(pno, cx, cy, p))
        m.add_command(label="➕   Odaberi novu sliku (pečat, potpis, logo)...",
                      command=lambda: self.new_image(pno, cx, cy))
        if imgs:
            m.add_command(label="Očisti popis slika", command=lambda: (self.app.cfg.update(slike=[]),
                                                                        save_cfg(self.app.cfg)))
        m.tk_popup(e.x_root, e.y_root)

    def new_image(self, pno, cx, cy):
        p = self.app.add_stamp_image()
        if p:
            self.place_image(pno, cx, cy, p)

    def place_image(self, pno, cx, cy, path):
        page = self.doc[pno]
        try:
            pix = fitz.Pixmap(path)
            iw, ih = pix.width, pix.height
            pix = None
        except Exception as ex:
            messagebox.showerror(APP, f"Slika se ne može učitati:\n{ex}")
            return
        w = float(self.app.img_size.get())
        h = w * ih / max(iw, 1)
        if page.rotation in (90, 270):
            w, h = h, w
        annot = page.add_stamp_annot(self.disp_rect(pno, cx, cy, w, h), stamp=path)
        annot.set_info(title="Slika")
        annot.update()
        self.undo.append((pno, annot.xref))
        self.after_edit(pno)
        self.app.cfg["slika_velicina"] = self.app.img_size.get()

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
        self.last_field = (pno, w.xref)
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
        # glavni prozor uvijek na sredini ekrana (veličina se pamti)
        m = re.match(r"(\d+)x(\d+)", self.cfg.get("geom", "1280x820"))
        w, h = (int(m.group(1)), int(m.group(2))) if m else (1280, 820)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = max(800, min(w, sw - 40)), max(500, min(h, sh - 90))
        root.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2 - 25)}")
        if self.cfg.get("maks"):
            try:
                root.after(50, lambda: root.state("zoomed"))
            except Exception:
                pass
        root.minsize(800, 500)
        root.configure(bg=BOJE["bg"])
        postavi_temu(self.cfg.get("tema", "Svijetla"))
        root.configure(bg=BOJE["bg"])
        self.tool = tk.StringVar(value="ruka")
        self.night = tk.BooleanVar(value=False)
        self.width = tk.DoubleVar(value=2.0)
        self.stamp_text = tk.StringVar(value=PECATI[0])
        self.show_forms = tk.BooleanVar(value=self.cfg.get("isticanje_polja", True))
        self.img_size = tk.IntVar(value=int(self.cfg.get("slika_velicina", 150)))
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
        if not files:
            files = [p for p in self.cfg.get("otvoreno", []) if os.path.exists(p)]
        for f in files:
            self.open_file(f)
        self.root.after(4000, self.check_updates)
        if getattr(sys, "frozen", False) and sys.platform.startswith("win") and not self.cfg.get("pitao_zadani"):
            self.root.after(7000, self.ask_default_once)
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
        w = self.prozor()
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
        self._save_geom()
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

    def prozor(self):
        """Novi dijaloški prozor koji se otvara na sredini programa."""
        d = tk.Toplevel(self.root)
        d.geometry("+-3000+-3000")          # izvan ekrana dok se ne složi sadržaj, pa na sredinu
        d.after(40, lambda: centriraj(d, self.root))   # nakon što Tk primijeni veličinu prozora
        return d

    def _save_geom(self):
        try:
            maks = self.root.state() == "zoomed"
        except Exception:
            maks = False
        self.cfg["maks"] = maks
        if not maks:
            self._save_geom()

    # ----------------------------------------------------------- tema / ponovno pokretanje
    def choose_theme(self):
        ime = self.tema_var.get()
        if ime == self.cfg.get("tema", "Svijetla"):
            return
        self.cfg["tema"] = ime
        save_cfg(self.cfg)
        if messagebox.askyesno(APP, f"Odabrana je tema \"{ime}\".\n\nPrimijeniti odmah? Program će se ponovno "
                                    f"otvoriti s istim dokumentima (pitat će za spremanje ako treba)."):
            self.restart()

    def restart(self):
        files = [t.path for t in self.tabs if t.path]
        for t in list(self.tabs):
            if not self.close_tab(t):
                return
        self._save_geom()
        self.cfg["boja"] = list(self.color)
        self.cfg["olovka"] = list(self.pen_color)
        save_cfg(self.cfg)
        cmd = [sys.executable] + ([] if getattr(sys, "frozen", False) else [os.path.abspath(__file__)]) + files
        try:
            subprocess.Popen(cmd, close_fds=True)
        except Exception as ex:
            messagebox.showerror(APP, f"Ponovno pokretanje nije uspjelo — zatvori i otvori program ručno.\n{ex}")
        self.root.destroy()

    def toggle_forms(self):
        self.cfg["isticanje_polja"] = self.show_forms.get()
        save_cfg(self.cfg)
        if self.cur:
            self.cur.draw_overlays()

    def set_full_name(self):
        v = simpledialog.askstring(APP, "Tvoje ime i prezime (za brzi upis u obrasce):",
                                   initialvalue=self.cfg.get("ime_prezime", ""), parent=self.root)
        if v is not None:
            self.cfg["ime_prezime"] = v.strip()
            save_cfg(self.cfg)

    # ----------------------------------------------------------- zadani program
    def ask_default_once(self):
        self.cfg["pitao_zadani"] = True
        save_cfg(self.cfg)
        if messagebox.askyesno(APP, "Želiš li da se svi PDF-ovi (npr. iz e-pošte) otvaraju u Lađa PDF-u?"):
            self.set_default_app()

    def set_default_app(self):
        if not sys.platform.startswith("win"):
            messagebox.showinfo(APP, "Ovo se postavlja u postavkama sustava.")
            return
        t = self.cur
        path = t.path if t and t.path else None
        if not path:
            path = os.path.join(tempfile.gettempdir(), "Lađa PDF primjer.pdf")
            d = fitz.open()
            d.new_page().insert_text((72, 100), "Lađa PDF", fontsize=20)
            d.save(path)
            d.close()
        messagebox.showinfo(APP, "Otvorit će se prozor \"Kako želite otvoriti ovu datoteku?\".\n\n"
                                 "1. Odaberi Lađa PDF (ako ga nema, klikni \"Više aplikacija\").\n"
                                 "2. Klikni \"Uvijek\" (ili označi \"Uvijek koristi ovu aplikaciju\").\n\n"
                                 "Nakon toga svi PDF-ovi otvaraju se u Lađa PDF-u.")
        try:
            subprocess.Popen(["rundll32.exe", "shell32.dll,OpenAs_RunDLL", path])
        except Exception as ex:
            messagebox.showerror(APP, str(ex))

    # ----------------------------------------------------------- e-pošta
    def send_email(self):
        t = self.need()
        if not t:
            return
        path = t.path
        if t.modified or not path:
            r = messagebox.askyesnocancel(APP, "Dokument ima nespremljene promjene.\n\nSpremiti ga prije slanja?\n\n"
                                               "Ne = pošalji kopiju s promjenama, original ostaje kakav je")
            if r is None:
                return
            if r:
                if not self.save(t):
                    return
                path = t.path
            else:
                folder = tempfile.mkdtemp(prefix="ladja_posalji_")
                path = os.path.join(folder, os.path.basename(t.path) if t.path else (t.display_name or "dokument.pdf"))
                t.doc.save(path, garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
        path = os.path.abspath(path)
        subject = os.path.splitext(os.path.basename(path))[0]
        if sys.platform.startswith("win"):
            try:
                import win32com.client
                ol = win32com.client.Dispatch("Outlook.Application")
                m = ol.CreateItem(0)
                m.Subject = subject
                m.Attachments.Add(path)
                m.Display(False)
                self.status("Otvorena nova poruka u Outlooku s PDF-om u prilogu.")
                return
            except Exception:
                pass
            threading.Thread(target=self._mapi_send, args=(path, subject), daemon=True).start()
            return
        self._email_fallback(path)

    def _mapi_send(self, path, subject):
        """Zadani program za e-poštu (Thunderbird, Pošta...) preko Simple MAPI."""
        try:
            import ctypes
            from ctypes import wintypes

            class MapiFileDescW(ctypes.Structure):
                _fields_ = [("ulReserved", wintypes.ULONG), ("flFlags", wintypes.ULONG),
                            ("nPosition", wintypes.ULONG), ("lpszPathName", wintypes.LPWSTR),
                            ("lpszFileName", wintypes.LPWSTR), ("lpFileType", ctypes.c_void_p)]

            class MapiMessageW(ctypes.Structure):
                _fields_ = [("ulReserved", wintypes.ULONG), ("lpszSubject", wintypes.LPWSTR),
                            ("lpszNoteText", wintypes.LPWSTR), ("lpszMessageType", wintypes.LPWSTR),
                            ("lpszDateReceived", wintypes.LPWSTR), ("lpszConversationID", wintypes.LPWSTR),
                            ("flFlags", wintypes.ULONG), ("lpOriginator", ctypes.c_void_p),
                            ("nRecipCount", wintypes.ULONG), ("lpRecips", ctypes.c_void_p),
                            ("nFileCount", wintypes.ULONG), ("lpFiles", ctypes.POINTER(MapiFileDescW))]
            fd = MapiFileDescW(0, 0, 0xFFFFFFFF, path, os.path.basename(path), None)
            msg = MapiMessageW(0, subject, "", None, None, None, 0, None, 0, None, 1, ctypes.pointer(fd))
            fn = ctypes.WinDLL("mapi32.dll").MAPISendMailW
            fn.argtypes = [ctypes.c_size_t, ctypes.c_size_t, ctypes.POINTER(MapiMessageW), wintypes.ULONG,
                           wintypes.ULONG]
            r = fn(0, 0, ctypes.byref(msg), 0x1 | 0x8, 0)   # MAPI_LOGON_UI | MAPI_DIALOG
            if r not in (0, 1):                              # 1 = korisnik odustao
                raise OSError(f"MAPI greška {r}")
        except Exception:
            self.root.after(0, lambda: self._email_fallback(path))

    def _email_fallback(self, path):
        messagebox.showinfo(APP, "Nije pronađen program za e-poštu (Outlook ili drugi).\n\nOtvorit ću mapu s "
                                 "datotekom: dovuci je mišem u poruku (Gmail, web pošta...).")
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path)])

    # ----------------------------------------------------------- brzi ispis
    def quick_print(self):
        t = self.need()
        if not t:
            return
        name = self.cfg.get("pisac")
        if not sys.platform.startswith("win") or not name:
            return self.print_doc()
        try:
            import win32print  # noqa: F401
        except ImportError:
            return self.print_doc()
        pc = self._pcfg(name)
        mode = int(pc.get("obostrano", self.cfg.get("ispis_obostrano", 0)))
        if mode == 3:
            return self.print_doc()
        if not hasattr(self, "_devmodes"):
            self._devmodes = {}
        try:
            self._print_pages(t, name, list(range(t.doc.page_count)), 1,
                              pc.get("velicina", "prilagodi") == "prilagodi", pc.get("biljeske", True),
                              pc.get("sivo", False), lambda txt: (self.status(txt), self.root.update_idletasks()),
                              duplex={0: 1, 1: 2, 2: 3}.get(mode, 1))
            self.status(f"Brzi ispis poslan na {name}.")
        except Exception as ex:
            messagebox.showerror(APP, f"Brzi ispis nije uspio:\n{ex}\n\nProbaj obični ispis (Ctrl+P).")

    # ----------------------------------------------------------- slike za pečat
    def add_stamp_image(self):
        f = filedialog.askopenfilename(title="Odaberi sliku pečata, potpisa ili loga",
                                       filetypes=[("Slike", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp")])
        if not f:
            return None
        out = f
        if messagebox.askyesno(APP, "Ukloniti bijelu pozadinu?\n\nPreporučeno za skenirani pečat ili potpis: "
                                    "vidi se samo žig ili potpis, bez bijelog pravokutnika."):
            try:
                from PIL import Image
                im = Image.open(f).convert("RGBA")
                im.thumbnail((1200, 1200))
                data = []
                for r, g, b, a in im.getdata():
                    lum = (r + g + b) / 3
                    na = 0 if lum > 235 else (a if lum < 175 else int(a * (235 - lum) / 60))
                    data.append((r, g, b, na))
                im.putdata(data)
                bbox = im.getbbox()
                if bbox:
                    im = im.crop(bbox)
                folder = os.path.join(os.path.expanduser("~"), ".ladja_slike")
                os.makedirs(folder, exist_ok=True)
                out = os.path.join(folder, os.path.splitext(os.path.basename(f))[0] + ".png")
                im.save(out)
            except Exception as ex:
                messagebox.showwarning(APP, f"Pozadina se ne može ukloniti, koristim originalnu sliku.\n{ex}")
                out = f
        lst = self.cfg.setdefault("slike", [])
        if out in lst:
            lst.remove(out)
        lst.insert(0, out)
        del lst[12:]
        save_cfg(self.cfg)
        return out

    # ----------------------------------------------------------- privici
    def _att_selected(self):
        t = self.need()
        if not t:
            return None, None
        s = t.attlist.curselection()
        names = getattr(t, "att_names", [])
        if not s or s[0] >= len(names):
            if names:
                messagebox.showinfo(APP, "Najprije klikni na privitak u popisu.")
            return t, None
        return t, names[s[0]]

    def attachment_open(self):
        t, name = self._att_selected()
        if not name:
            return
        data = t.doc.embfile_get(name)
        if name.lower().endswith(".xml"):
            txt = racun_iz_xml(data)
            if txt:
                self.show_text(f"e-Račun — {name}", txt)
                return
        folder = tempfile.mkdtemp(prefix="ladja_privitak_")
        path = os.path.join(folder, os.path.basename(name))
        with open(path, "wb") as f:
            f.write(data)
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as ex:
            messagebox.showerror(APP, f"Ne mogu otvoriti privitak:\n{ex}")

    def attachment_save(self):
        t, name = self._att_selected()
        if not name:
            return
        path = filedialog.asksaveasfilename(initialfile=os.path.basename(name))
        if path:
            with open(path, "wb") as f:
                f.write(t.doc.embfile_get(name))
            self.status("Privitak spremljen: " + path)

    def attachment_add(self):
        t = self.need()
        if not t:
            return
        f = filedialog.askopenfilename(title="Dodaj privitak u PDF")
        if not f:
            return
        name = os.path.basename(f)
        if name in t.doc.embfile_names():
            t.doc.embfile_del(name)
        with open(f, "rb") as fh:
            t.doc.embfile_add(name, fh.read(), filename=name)
        t.structural = True
        t.set_modified()
        t.fill_attachments()

    def show_text(self, title, txt):
        d = self.prozor()
        d.title(title)
        d.configure(bg=BOJE["bg"])
        tx = tk.Text(d, width=80, height=28, bg=BOJE["panel"], fg=BOJE["fg"], font=("Consolas", 10), wrap="word")
        tx.pack(fill="both", expand=True, padx=8, pady=8)
        tx.insert("1.0", txt)
        tx.configure(state="disabled")
        tk.Button(d, text="Kopiraj", command=lambda: self.copy_to_clipboard(txt)).pack(side="left", padx=8, pady=(0, 8))
        tk.Button(d, text="Zatvori", command=d.destroy).pack(side="right", padx=8, pady=(0, 8))

    # ----------------------------------------------------------- obrezivanje / memorandum
    def start_crop(self):
        if not self.need():
            return
        self.tool.set("crop")
        self.status("Obrezivanje: povuci okvir preko dijela stranice koji želiš ZADRŽATI (Esc = odustani).")

    def add_letterhead(self):
        t = self.need()
        if not t:
            return
        f = filedialog.askopenfilename(title="Odaberi PDF s memorandumom (zaglavljem)", filetypes=[("PDF", "*.pdf")])
        if not f:
            return
        try:
            src = fitz.open(f)
        except Exception as ex:
            messagebox.showerror(APP, str(ex))
            return
        under = messagebox.askyesnocancel(APP, "Gdje staviti memorandum?\n\nDa = ispod teksta (preporučeno)\n"
                                               "Ne = iznad teksta\nOdustani = ništa")
        if under is None:
            return
        for p in t.doc:
            r = (fitz.Rect(p.rect) * p.derotation_matrix).normalize()
            # 2 stranice memoranduma: prva za prvu stranicu, druga za ostale
            sp = 0 if (src.page_count == 1 or p.number == 0) else 1
            p.show_pdf_page(r, src, sp, overlay=not under, rotate=-p.rotation)
        self._pages_changed(t, t.cur_page)

    # ----------------------------------------------------------- skeniranje
    def scan_to_pdf(self):
        if not sys.platform.startswith("win"):
            messagebox.showinfo(APP, "Skeniranje radi na Windowsima.")
            return
        try:
            import win32com.client
            dlg = win32com.client.Dispatch("WIA.CommonDialog")
        except Exception as ex:
            messagebox.showerror(APP, f"Skeniranje nije dostupno:\n{ex}")
            return
        folder = tempfile.mkdtemp(prefix="ladja_sken_")
        pages = []
        while True:
            try:
                img = dlg.ShowAcquireImage(1, 0, 131072, "{B96B3CAE-0728-11D3-9D7B-0000F81EF32E}", False, True, False)
            except Exception as ex:
                if not pages:
                    messagebox.showerror(APP, "Skener nije pronađen ili je skeniranje prekinuto.\n\n"
                                              "Provjeri je li skener uključen i spojen.\n\n" + str(ex))
                    return
                break
            if img is None:
                break
            path = os.path.join(folder, f"str{len(pages) + 1:03d}.{img.FileExtension or 'jpg'}")
            img.SaveFile(path)
            pages.append(path)
            if not messagebox.askyesno(APP, f"Skenirano stranica: {len(pages)}\n\nSkenirati još jednu stranicu?"):
                break
        if not pages:
            return
        out = fitz.open()
        for p in pages:
            im = fitz.open(p)
            r = im[0].rect
            land = r.width > r.height
            pg = out.new_page(width=842 if land else 595, height=595 if land else 842)
            pg.insert_image(pg.rect, filename=p, keep_proportion=True)
        tab = self.add_tab(fitz.open("pdf", out.tobytes(garbage=3, deflate=True)), None)
        tab.display_name = "Sken.pdf"
        tab.set_modified()
        self.status(f"Skenirano {len(pages)} str. — spremi pomoću 'Spremi kao' (Ctrl+Shift+S).")

    # ----------------------------------------------------------- Word / Excel / PowerPoint
    def open_office_dialog(self):
        f = filedialog.askopenfilenames(title="Odaberi Word, Excel ili PowerPoint datoteku",
                                        filetypes=[("Office", "*.doc *.docx *.rtf *.odt *.xls *.xlsx *.ods *.csv "
                                                              "*.ppt *.pptx *.odp")])
        for p in f:
            self.open_office(p)

    def open_office(self, path):
        self.status("Pretvaram u PDF... (može potrajati)")
        self.root.config(cursor="watch")
        self.root.update()
        try:
            pdf = office_u_pdf(path)
        except Exception as ex:
            messagebox.showerror(APP, f"Pretvorba nije uspjela:\n{ex}")
            return
        finally:
            self.root.config(cursor="")
        doc = fitz.open(pdf)
        data = doc.tobytes()
        doc.close()
        tab = self.add_tab(fitz.open("pdf", data), None)
        tab.display_name = os.path.splitext(os.path.basename(path))[0] + ".pdf"
        self.update_tab_title(tab)
        self.status("Pretvoreno u PDF — spremi pomoću 'Spremi kao' (Ctrl+Shift+S).")

    # ----------------------------------------------------------- VODIČ
    def load_guide(self):
        if getattr(self, "_guide", None) is not None:
            return self._guide
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        try:
            with open(os.path.join(base, "vodic.json"), encoding="utf-8") as f:
                self._guide = json.load(f)
        except Exception:
            self._guide = []
        for e in self._guide:
            e["_tok"] = set(norm_tokens(e.get("naslov", "") + " " + " ".join(e.get("kljucne", []))))
            e["_txt"] = " ".join(norm_tokens(" ".join(e.get("kljucne", [])) + " " + e.get("naslov", "")))
        return self._guide

    GUMB_ZA = {"open_dialog": "open", "save": "save", "save_as": "save", "print_doc": "print",
               "quick_print": "print", "send_email": "mail", "rotate_page": "rotate", "toggle_night": "night",
               "presentation": "present", "do_search": "search", "zoom_step": "zoom", "fit": "zoom",
               "signature_pad": "tool:sign", "page_step": "next", "goto_dialog": "next"}

    def open_guide(self, query=""):
        if getattr(self, "_guide_win", None) is not None and self._guide_win.winfo_exists():
            self._guide_win.deiconify()
            self._guide_win.lift()
            self._guide_entry.focus_set()
            return
        entries = self.load_guide()
        d = self.prozor()
        self._guide_win = d
        d.title("Vodič — što želiš napraviti?")
        d.configure(bg=BOJE["bg"])
        d.geometry("820x520")
        d.transient(self.root)
        top = tk.Frame(d, bg=BOJE["bg"])
        top.pack(fill="x", padx=12, pady=(12, 6))
        tk.Label(top, text="Upiši što želiš napraviti, npr. \"spojiti dva pdf-a\" ili \"isprintat obostrano\":",
                 bg=BOJE["bg"], fg=BOJE["fg"], font=("Segoe UI", 10)).pack(anchor="w")
        qv = tk.StringVar(value=query)
        ent = tk.Entry(top, textvariable=qv, font=("Segoe UI", 14), bg=BOJE["panel"], fg=BOJE["fg"],
                       insertbackground=BOJE["fg"], relief="solid", bd=1)
        ent.pack(fill="x", pady=(4, 0), ipady=4)
        self._guide_entry = ent
        body = tk.Frame(d, bg=BOJE["bg"])
        body.pack(fill="both", expand=True, padx=12, pady=6)
        lb = tk.Listbox(body, width=34, font=("Segoe UI", 10), bg=BOJE["panel"], fg=BOJE["fg"], bd=1,
                        relief="solid", selectbackground=BOJE["sel"], selectforeground=BOJE["btn_fg"],
                        activestyle="none", exportselection=False)
        lb.pack(side="left", fill="y")
        right = tk.Frame(body, bg=BOJE["bg"])
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        tx = tk.Text(right, wrap="word", font=("Segoe UI", 11), bg=BOJE["panel"], fg=BOJE["fg"], bd=1,
                     relief="solid", padx=12, pady=10, height=14)
        tx.pack(fill="both", expand=True)
        tx.tag_configure("h", font=("Segoe UI", 14, "bold"))
        tx.tag_configure("n", font=("Segoe UI", 11, "bold"), foreground=BOJE["accent"])
        tx.tag_configure("tip", font=("Segoe UI", 10, "italic"), foreground=BOJE["muted"])
        btns = tk.Frame(right, bg=BOJE["bg"])
        btns.pack(fill="x", pady=(8, 0))
        do_btn = tk.Button(btns, text="▶  Napravi umjesto mene", bg="#2fa35b", fg="#ffffff", relief="flat",
                           font=("Segoe UI", 10, "bold"), padx=10, pady=4, activebackground="#258a4b",
                           activeforeground="#ffffff", cursor="hand2")
        do_btn.pack(side="left")
        show_btn = tk.Button(btns, text="👉  Pokaži gdje je", bg=BOJE["accent"], fg=BOJE["btn_fg"], relief="flat",
                             font=("Segoe UI", 10, "bold"), padx=10, pady=4, cursor="hand2")
        show_btn.pack(side="left", padx=8)
        tk.Button(btns, text="Zatvori", relief="flat", padx=10, pady=4, command=d.destroy).pack(side="right")
        st = {"res": []}

        def show(entry):
            tx.configure(state="normal")
            tx.delete("1.0", "end")
            tx.insert("end", entry.get("naslov", "") + "\n\n", "h")
            for i, k in enumerate(entry.get("koraci", []), 1):
                tx.insert("end", f"{i}.  ", "n")
                tx.insert("end", k + "\n\n")
            if entry.get("savjet"):
                tx.insert("end", "💡 " + entry["savjet"], "tip")
            tx.configure(state="disabled")
            ak = entry.get("akcija") or ""
            do_btn.configure(state="normal" if ak else "disabled", command=lambda: self.guide_do(ak))
            key = ak if ak.startswith("tool:") else self.GUMB_ZA.get(ak)
            show_btn.configure(state="normal" if key and key in self.gumbi else "disabled",
                               command=lambda: self.point_at(key))

        def refresh(*_):
            q = qv.get().strip()
            res = guide_search(entries, q) if q else entries[:]
            st["res"] = res
            lb.delete(0, "end")
            for e in res:
                lb.insert("end", "  " + e.get("naslov", ""))
            if res:
                lb.selection_clear(0, "end")
                lb.selection_set(0)
                show(res[0])
            else:
                tx.configure(state="normal")
                tx.delete("1.0", "end")
                tx.insert("end", "Nisam našao odgovor.\n\n", "h")
                tx.insert("end", "Probaj drugim riječima, npr. \"spojiti\", \"potpis\", \"lozinka\", \"smanjiti\", "
                                 "\"obostrano\".")
                tx.configure(state="disabled")
                do_btn.configure(state="disabled")
                show_btn.configure(state="disabled")

        def pick(_=None):
            s = lb.curselection()
            if s and s[0] < len(st["res"]):
                show(st["res"][s[0]])
        lb.bind("<<ListboxSelect>>", pick)
        qv.trace_add("write", refresh)
        ent.bind("<Down>", lambda e: (lb.focus_set(), "break")[1])
        ent.bind("<Return>", lambda e: (self.guide_do(st["res"][0].get("akcija", "")) if st["res"] and
                                        st["res"][0].get("akcija") else None))
        d.bind("<Escape>", lambda e: d.destroy())
        refresh()
        ent.focus_set()

    def guide_do(self, ak):
        if not ak:
            return
        if ak.startswith("tool:"):
            self.tool.set(ak[5:])
            self.tool_changed()
            self.point_at(ak)
            return
        special = {"check_updates": lambda: self.check_updates(manual=True),
                   "zoom_step": lambda: self.zoom_step(1.2), "move_page": lambda: self.move_page(1),
                   "rotate_page": lambda: self.rotate_page(90), "page_step": lambda: self.page_step(1),
                   "fit": lambda: self.fit("width"), "pick_color": lambda: self.pick_color("marker"),
                   "do_search": lambda: (self.search_entry.focus_set(), self.point_at("search"))}
        fn = special.get(ak) or getattr(self, ak, None)
        if fn is None:
            return
        try:
            fn()
        except TypeError:
            pass
        except Exception as ex:
            messagebox.showerror(APP, str(ex))

    def point_at(self, key):
        """Pokaži korisniku gumb: žuti oblačić koji trepće ispod njega."""
        w = self.gumbi.get(key)
        if w is None:
            return
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.update_idletasks()
            x = w.winfo_rootx() + w.winfo_width() // 2 - 40
            y = w.winfo_rooty() + w.winfo_height() + 2
        except Exception:
            return
        tip = tk.Toplevel(self.root)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        tip.geometry(f"+{max(0, x)}+{y}")
        lab = tk.Label(tip, text="  ▲  Ovdje!  ", bg="#ffd21f", fg="#1b2533", font=("Segoe UI", 12, "bold"),
                       bd=2, relief="solid")
        lab.pack()
        st = {"n": 0}

        def blink():
            st["n"] += 1
            if st["n"] > 8 or not tip.winfo_exists():
                try:
                    tip.destroy()
                except Exception:
                    pass
                return
            lab.configure(bg="#ffd21f" if st["n"] % 2 else "#ff7a1a")
            tip.after(350, blink)
        blink()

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
                    padding=(5, 2), font=("Segoe UI", 8))
        s.map("Tb.TButton", background=[("active", B["panel2"])])
        s.configure("Tool.TRadiobutton", background=B["panel"], foreground=B["fg"], indicatoron=0,
                    padding=(4, 2), font=("Segoe UI", 8), borderwidth=0)
        s.map("Tool.TRadiobutton", background=[("selected", B["accent"]), ("active", B["panel2"])],
              foreground=[("selected", B["btn_fg"])])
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
        f.add_command(label="Skeniraj u PDF...", command=self.scan_to_pdf)
        f.add_command(label="Otvori Word / Excel / PowerPoint kao PDF...", command=self.open_office_dialog)
        f.add_separator()
        f.add_command(label="Spremi", accelerator="Ctrl+S", command=self.save)
        f.add_command(label="Spremi kao...", accelerator="Ctrl+Shift+S", command=self.save_as)
        f.add_command(label="Spremi kopiju (izravnato — bilješke postaju dio stranice)...", command=self.save_flat)
        f.add_separator()
        f.add_command(label="Ispiši...", accelerator="Ctrl+P", command=self.print_doc)
        f.add_command(label="Brzi ispis (zadnje postavke)", accelerator="Ctrl+Shift+P", command=self.quick_print)
        f.add_command(label="Pošalji e-poštom...", command=self.send_email)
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
        self.tema_var = tk.StringVar(value=self.cfg.get("tema", "Svijetla"))
        tm = tk.Menu(v, tearoff=0)
        for ime in TEME:
            tm.add_radiobutton(label=ime, value=ime, variable=self.tema_var, command=lambda: self.choose_theme())
        v.add_cascade(label="Tema (boje programa)", menu=tm)
        v.add_checkbutton(label="Istakni polja obrasca", variable=self.show_forms, command=self.toggle_forms)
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
        p.add_command(label="Obreži stranicu (povuci okvir)...", command=self.start_crop)
        p.add_command(label="Dodaj memorandum / zaglavlje iz PDF-a...", command=self.add_letterhead)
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
        h.add_command(label="Vodič — kako nešto napraviti", accelerator="F1", command=self.open_guide)
        h.add_separator()
        h.add_command(label="Prečaci tipkovnice", command=self.shortcuts)
        h.add_command(label="Postavi Lađa PDF kao zadani program za PDF...", command=self.set_default_app)
        h.add_command(label="Provjeri nadogradnje...", command=lambda: self.check_updates(manual=True))
        h.add_command(label=f"O programu {APP}", command=lambda: messagebox.showinfo(
            APP, f"{APP}\nVerzija: {VERZIJA}\n\nČitač i uređivač PDF-a.\nNapravljeno u Pythonu (PyMuPDF + tkinter).\n\nBaćinska jezera, 2026."))
        mb.add_cascade(label="Pomoć", menu=h)
        self.root.config(menu=mb)
        self.update_recent_menu()

    # ----------------------------------------------------------- alatna traka
    def build_toolbar(self):
        try:
            scale = max(1.0, self.root.winfo_fpixels("1i") / 96)
        except Exception:
            scale = 1.0
        self.ikone = Ikone(int(28 * scale))
        self.gumbi = {}          # ključ -> widget (Vodič ih zna pokazati)
        bar = ttk.Frame(self.root, style="Tool.TFrame", padding=(6, 3))
        bar.pack(fill="x")

        def btn(parent, key, text, cmd, tip, icon=None, label=True):
            img = self.ikone.get(icon or key)
            if img is not None:
                b = ttk.Button(parent, text=text if label else "", image=img, compound="top" if label else "image",
                               command=cmd, style="Tb.TButton", width=0)
            else:
                b = ttk.Button(parent, text=text, command=cmd, style="Tb.TButton")
            b.pack(side="left", padx=1)
            Tooltip(b, tip)
            self.gumbi[key] = b
            return b

        def sep(parent):
            tk.Frame(parent, width=1, bg=BOJE["sep"]).pack(side="left", fill="y", padx=6, pady=3)

        btn(bar, "open", "Otvori", self.open_dialog, "Otvori PDF (Ctrl+O)")
        btn(bar, "save", "Spremi", self.save, "Spremi (Ctrl+S)")
        btn(bar, "print", "Ispiši", self.print_doc, "Ispiši (Ctrl+P), brzi ispis Ctrl+Shift+P")
        btn(bar, "mail", "Pošalji", self.send_email, "Pošalji e-poštom (Outlook)")
        sep(bar)
        btn(bar, "prev", "Natrag", lambda: self.page_step(-1), "Prethodna stranica (←)")
        pf = ttk.Frame(bar, style="Tool.TFrame")
        pf.pack(side="left", padx=2)
        self.page_var = tk.StringVar(value="")
        pe = ttk.Entry(pf, textvariable=self.page_var, width=5, justify="center")
        pe.pack(side="top", pady=(6, 0))
        pe.bind("<Return>", self.page_entry)
        self.page_total = ttk.Label(pf, text="/ 0", style="Status.TLabel", anchor="center")
        self.page_total.pack(side="top", fill="x")
        btn(bar, "next", "Naprijed", lambda: self.page_step(1), "Sljedeća stranica (→)")
        sep(bar)
        btn(bar, "zoomout", "Smanji", lambda: self.zoom_step(1 / 1.2), "Smanji (Ctrl -)")
        self.zoom_var = tk.StringVar(value="100%")
        zc = ttk.Combobox(bar, textvariable=self.zoom_var, width=9,
                          values=["Širina", "Stranica", "50%", "75%", "100%", "125%", "150%", "200%", "300%", "400%"])
        zc.pack(side="left")
        zc.bind("<<ComboboxSelected>>", self.zoom_combo)
        zc.bind("<Return>", self.zoom_combo)
        self.gumbi["zoom"] = zc
        btn(bar, "zoomin", "Povećaj", lambda: self.zoom_step(1.2), "Povećaj (Ctrl +)")
        sep(bar)
        btn(bar, "rotate", "Okreni", lambda: self.rotate_page(90), "Okreni stranicu (Ctrl+R)")
        btn(bar, "night", "Noćno", lambda: (self.night.set(not self.night.get()), self.toggle_night()),
            "Noćni način — tamne stranice (Ctrl+N)")
        btn(bar, "present", "Prezent.", self.presentation, "Prezentacija preko cijelog zaslona (F5)")

        # vodič i pretraga desno
        g_img = self.ikone.get("guide")
        vb = tk.Button(bar, text=" Vodič ", image=g_img, compound="left" if g_img else "none",
                       command=self.open_guide, bg="#2fa35b", fg="#ffffff", activebackground="#258a4b",
                       activeforeground="#ffffff", relief="flat", font=("Segoe UI", 10, "bold"), padx=8, pady=4,
                       cursor="hand2")
        vb.pack(side="right", padx=(8, 2))
        Tooltip(vb, "Ne znaš kako nešto napraviti? Upiši pitanje (F1)")
        self.gumbi["guide"] = vb
        sf = ttk.Frame(bar, style="Tool.TFrame")
        sf.pack(side="right")
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(sf, textvariable=self.search_var, width=20)
        self.search_entry.pack(side="left")
        self.search_entry.bind("<Return>", self.do_search)
        self.search_entry.bind("<Shift-Return>", lambda e: self.hit_step(-1))
        self.search_entry.bind("<Escape>", lambda e: self.clear_search())
        self.gumbi["search"] = self.search_entry
        btn(sf, "search_btn", "Traži", self.do_search, "Traži u dokumentu (Ctrl+F, Enter = sljedeći)", icon="search")
        btn(sf, "up", "", lambda: self.hit_step(-1), "Prethodni pogodak (Shift+F3)", label=False)
        btn(sf, "down", "", lambda: self.hit_step(1), "Sljedeći pogodak (F3)", label=False)
        self.search_lbl = ttk.Label(sf, text="", width=7)
        self.search_lbl.pack(side="left", padx=4)

        bar2 = ttk.Frame(self.root, style="Tool.TFrame", padding=(6, 0, 6, 3))
        bar2.pack(fill="x")
        tk.Frame(self.root, height=1, bg=BOJE["sep"]).pack(fill="x")
        for key, label, tip in ALATI:
            img = self.ikone.get(key)
            rb = ttk.Radiobutton(bar2, text=label, image=img if img else "", compound="top" if img else "text",
                                 value=key, variable=self.tool, style="Tool.TRadiobutton",
                                 command=self.tool_changed)
            rb.pack(side="left", padx=1)
            Tooltip(rb, tip)
            self.gumbi["tool:" + key] = rb
        sep(bar2)
        cf = ttk.Frame(bar2, style="Tool.TFrame")
        cf.pack(side="left")
        ttk.Label(cf, text="Marker", style="Status.TLabel").grid(row=0, column=0, padx=3)
        ttk.Label(cf, text="Olovka", style="Status.TLabel").grid(row=0, column=1, padx=3)
        ttk.Label(cf, text="Debljina", style="Status.TLabel").grid(row=0, column=2, padx=3)
        self.color_btn = tk.Button(cf, bg=hexcol(self.color), width=3, relief="flat", bd=1,
                                   activebackground=hexcol(self.color), command=lambda: self.pick_color("marker"))
        self.color_btn.grid(row=1, column=0, padx=3, ipady=2)
        Tooltip(self.color_btn, "Boja markera / podcrtavanja (desni klik = brzi izbor)")
        self.color_btn.bind("<Button-3>", lambda e: self.quick_color(e, "marker"))
        self.pen_btn = tk.Button(cf, bg=hexcol(self.pen_color), width=3, relief="flat", bd=1,
                                 activebackground=hexcol(self.pen_color), command=lambda: self.pick_color("pen"))
        self.pen_btn.grid(row=1, column=1, padx=3, ipady=2)
        Tooltip(self.pen_btn, "Boja crteža, teksta i oblika (desni klik = brzi izbor)")
        self.pen_btn.bind("<Button-3>", lambda e: self.quick_color(e, "pen"))
        sp = ttk.Spinbox(cf, from_=0.5, to=12, increment=0.5, textvariable=self.width, width=4)
        sp.grid(row=1, column=2, padx=3)
        Tooltip(sp, "Debljina linije / veličina teksta")
        self.gumbi["color"] = self.color_btn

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
        tk.Label(inner, text=APP, bg=BOJE["canvas"], fg=BOJE["title"], font=("Segoe UI", 26, "bold")).pack(pady=(8, 0))
        tk.Label(inner, text="Otvori PDF (Ctrl+O) ili ga dovuci u prozor", bg=BOJE["canvas"],
                 fg=BOJE["muted"], font=("Segoe UI", 11)).pack(pady=(2, 14))
        tk.Button(inner, text="  Otvori datoteku  ", command=self.open_dialog, bg=BOJE["accent"], fg=BOJE["btn_fg"],
                  relief="flat", font=("Segoe UI", 11, "bold"), activebackground=BOJE["sel"], padx=10, pady=6,
                  cursor="hand2").pack()
        tk.Button(inner, text="  Ne znaš kako nešto napraviti? Otvori Vodič (F1)  ", command=lambda: self.open_guide(),
                  bg="#2fa35b", fg="#ffffff", relief="flat", font=("Segoe UI", 10), activebackground="#258a4b",
                  padx=10, pady=4, cursor="hand2").pack(pady=(8, 0))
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
            l = tk.Label(self.wel_recent, text="📄  " + os.path.basename(r), bg=BOJE["canvas"], fg=BOJE["link"],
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
            "p": (self.print_doc, self.quick_print, True),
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
                 ("<F1>", self.open_guide, True),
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
        d = self.prozor()
        d.title(title)
        d.configure(bg=BOJE["bg"])
        d.transient(self.root)
        tk.Label(d, text=prompt, bg=BOJE["bg"], fg=BOJE["fg"]).pack(anchor="w", padx=10, pady=(10, 2))
        tx = tk.Text(d, width=50, height=8, bg=BOJE["panel2"], fg=BOJE["fg"], insertbackground=BOJE["fg"],
                     font=("Segoe UI", 10), wrap="word")
        tx.pack(padx=10, fill="both", expand=True)
        tx.insert("1.0", initial)
        tx.focus_set()

        def ok(_=None):
            res["v"] = tx.get("1.0", "end-1c")
            d.destroy()
        bf = tk.Frame(d, bg=BOJE["bg"])
        bf.pack(fill="x", pady=8)
        tk.Button(bf, text="U redu (Ctrl+Enter)", command=ok, bg=BOJE["accent"], fg=BOJE["btn_fg"], relief="flat",
                  padx=10).pack(side="right", padx=10)
        tk.Button(bf, text="Odustani", command=d.destroy, relief="flat", padx=10).pack(side="right")
        d.bind("<Control-Return>", ok)
        d.bind("<Escape>", lambda e: d.destroy())
        d.grab_set()
        self.root.wait_window(d)
        return res["v"]

    def ask_choice(self, title, values, current=None):
        res = {"v": None}
        d = self.prozor()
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
            filetypes=[("PDF i dokumenti", "*.pdf *.xps *.oxps *.epub *.cbz *.fb2 *.mobi *.svg *.doc *.docx *.rtf "
                                               "*.odt *.xls *.xlsx *.ods *.ppt *.pptx *.odp"),
                       ("PDF", "*.pdf"), ("Slike", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.gif *.webp"),
                       ("Sve datoteke", "*.*")])
        for f in files:
            self.open_file(f)

    OFFICE_EXT = (".doc", ".docx", ".rtf", ".odt", ".xls", ".xlsx", ".ods", ".csv", ".ppt", ".pptx", ".odp")

    def open_file(self, path):
        path = os.path.abspath(path)
        if os.path.splitext(path)[1].lower() in self.OFFICE_EXT:
            self.open_office(path)
            return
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
        if real_path is None:
            tab.display_name = os.path.splitext(os.path.basename(path))[0] + ".pdf"
            self.update_tab_title(tab)
        if doc.is_form_pdf:
            self.status("📝 Ovaj dokument ima obrazac: klikni na plavo polje (alat Ruka) i upiši. Tab = iduće polje.")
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
        self.cfg["otvoreno"] = [t.path for t in self.tabs if t.path]
        for t in list(self.tabs):
            if not self.close_tab(t):
                return
        self._save_geom()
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
        init = os.path.basename(t.path) if t.path else (t.display_name or "dokument.pdf")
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
        names["crop"] = "Obrezivanje — povuci okvir"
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
        d = self.prozor()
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
        tk.Button(bf, text="Spremi potpis", command=ok, bg=BOJE["accent"], fg=BOJE["btn_fg"], relief="flat",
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
        d = self.prozor()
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
        tk.Button(bf, text="Spoji ✔", command=ok, width=10, bg=BOJE["accent"], fg=BOJE["btn_fg"]).pack(side="bottom", pady=2)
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
        d = self.prozor()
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
        tk.Button(d, text="Spremi", command=ok, bg=BOJE["accent"], fg=BOJE["btn_fg"], relief="flat", padx=12).grid(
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

        d = self.prozor()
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
        ok_btn = tk.Button(bf, text="  🖨  Ispiši  ", command=go, bg=BOJE["accent"], fg=BOJE["btn_fg"], relief="flat",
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
        ik = Ikone(24)
        if ik.get("open") is None or ik.get("guide") is None:
            raise RuntimeError("ikone se ne mogu nacrtati (PIL.ImageTk?)")
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(base, "vodic.json"), encoding="utf-8") as f:
            if len(json.load(f)) < 20:
                raise RuntimeError("vodic.json je prazan")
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
