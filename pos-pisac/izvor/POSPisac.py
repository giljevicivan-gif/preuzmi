# -*- coding: utf-8 -*-
"""POS pisač - test slova (č ć š ž đ) i kodnih stranica za ESC/POS pisače računa.

Ispisuje probne listiće, pokazuje koju postavku treba upisati u Kasu i čuva
popis provjerenih pisača (profili.json na GitHubu, nadopunjuje se bez nove verzije).
Ne mijenja postavke pisača ni Windowsa.
"""
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.request
from tkinter import messagebox, ttk

APP = "POS pisač"
VERZIJA = "dev"   # GitHub Actions ovdje upisuje broj verzije kod izgradnje
BAZA = "https://raw.githubusercontent.com/giljevicivan-gif/preuzmi/main/pos-pisac/"
NADOGRADNJA_URL = BAZA + "verzija.json"
PROFILI_URL = BAZA + "profili.json"
SLOVA = "ČĆŠŽĐčćšžđ"
KODIRANJA = {"CP852 (Latin 2)": "cp852", "Windows-1250": "cp1250", "ISO-8859-2": "iso8859_2",
             "Domaća 7-bit (ESC R), Ć na ]": "jus", "Domaća 7-bit (ESC R), Č na ]": "jus2"}
# 7-bitna hrvatska/slovenska slova (Epson ESC R 14): zauzimaju @ [ \ ] ^ ` { | } ~
JUS = str.maketrans("ŽŠĐĆČžšđćč", "@[\\]^`{|}~")
JUS2 = str.maketrans("ŽŠĐČĆžšđčć", "@[\\]^`{|}~")


def kodiraj(tekst, p):
    k = p["kodiranje"]
    if k in ("jus", "jus2"):
        tekst = tekst.replace("@", "(a)").replace("[", "(").replace("]", ")").replace("{", "(").replace("}", ")")
        tekst = tekst.replace("\\", "/").replace("|", "/").replace("~", "-").replace("`", "'")
        return tekst.translate(JUS if k == "jus" else JUS2).encode("ascii", "replace")
    return tekst.encode(k, "replace")


def pocetak(p):
    b = b"\x1bt" + bytes([int(p["esc_t"])])
    if p.get("esc_r") is not None:
        b += b"\x1bR" + bytes([int(p["esc_r"])])
    return b
NO_WINDOW = 0x08000000
MAPA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "POSPisac")


def resurs(ime):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), ime)


def ver(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v)))


def dohvati(url, timeout=10):
    req = urllib.request.Request(f"{url}?t={int(time.time())}",
                                 headers={"User-Agent": "POSPisac", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ------------------------------------------------------------------ profili
def ucitaj_profile():
    """Profili s GitHuba (spremi kopiju), inače zadnja kopija, inače ugrađeni."""
    kopija = os.path.join(MAPA, "profili.json")
    try:
        data = json.loads(dohvati(PROFILI_URL).decode("utf-8-sig"))
        os.makedirs(MAPA, exist_ok=True)
        with open(kopija, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        return data, "s interneta"
    except Exception:
        pass
    for put, izvor in ((kopija, "zadnja spremljena kopija"), (resurs("profili.json"), "ugrađeni popis")):
        try:
            with open(put, encoding="utf-8-sig") as f:
                return json.load(f), izvor
        except Exception:
            continue
    return {"profili": []}, "nema popisa"


def moji_profili():
    try:
        with open(os.path.join(MAPA, "moji_profili.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def spremi_moj(p):
    lst = [x for x in moji_profili() if x.get("naziv") != p["naziv"]] + [p]
    os.makedirs(MAPA, exist_ok=True)
    with open(os.path.join(MAPA, "moji_profili.json"), "w", encoding="utf-8") as f:
        json.dump(lst, f, ensure_ascii=False, indent=1)


# ------------------------------------------------------------------ ESC/POS
def redak_profila(p):
    """ESC t n (+ ESC R n) pa slova u kodiranju profila, na kraju vrati na 0."""
    return pocetak(p) + kodiraj(SLOVA, p) + b"\x1bt\x00\x1bR\x00"


REZANJE = {"djelomicno": ("Djelomično", b"\x1dV\x42\x00"), "potpuno": ("Potpuno", b"\x1dV\x41\x00"),
           "nema": ("Nema rezača", b"")}
LADICA = {"pin2": ("Pin 2 (najčešće)", b"\x1bp\x00\x19\xfa"), "pin5": ("Pin 5", b"\x1bp\x01\x19\xfa"),
          "nema": ("Nema ladice", b"")}


def kraj(b, p=None):
    rez = REZANJE.get((p or {}).get("rezanje", "djelomicno"), REZANJE["djelomicno"])[1]
    return bytes(b) + b"\n" * 5 + rez


def listic_rezanje(p):
    return kraj(b"\x1b@TEST REZANJA\n" + REZANJE.get(p.get("rezanje", "djelomicno"))[0].encode("ascii", "replace")
                + b"\n", p)


def listic_ladica(p):
    return b"\x1b@" + LADICA.get(p.get("ladica", "pin2"), LADICA["pin2"])[1]


def listic_profili(profili, sirina=42):
    b = bytearray(b"\x1b@")
    b += b"PROFILI PISACA\nTrazi se: C C S Z D c c s z d\n" + b"-" * sirina + b"\n"
    for i, p in enumerate(profili, 1):
        naziv = p["naziv"].encode("ascii", "replace")[: sirina - 4]
        b += b"%02d " % i + naziv + b"\n   " + redak_profila(p) + b"\n"
    b += b"-" * sirina + b"\nBroj ispravnog retka odaberi u programu.\n"
    return kraj(b)


def listic_puni():
    b = bytearray(b"\x1b@")
    b += b"PUNI TEST SLOVA\nTrazi se: C C S Z D c c s z d\n\n1. DIO: broj stranice + stupac A, B ili C\n"
    for n in range(80):
        b += b"\x1bt\x00" + b"%03d" % n + b"\x1bt" + bytes([n])
        for stupac, kod in ((b"A", "cp852"), (b"B", "cp1250"), (b"C", "iso8859_2")):
            b += b" " + stupac + b":" + SLOVA.encode(kod)
        b += b"\x1bt\x00\n"
    b += b"\n2. DIO: domaca slova (ESC R)\n"
    for n in range(21):
        b += b"R%02d " % n + b"\x1bR" + bytes([n]) + b"^][@\\~}{`|" + b"\x1bR\x00\n"
    b += b"\n3. DIO: ispis kao slika\n" + slika() + b"\nKRAJ\n"
    return kraj(b)


def listic_jedan(p, sirina):
    b = bytearray(b"\x1b@")
    b += b"PROVJERA POSTAVKE\n" + p["naziv"].encode("ascii", "replace") + b"\n" + b"-" * sirina + b"\n"
    b += redak_profila(p) + b"\n"
    tekst = "Čevapčići 2x ... Šljivovica, Žličnjaci, Đuveč"
    b += pocetak(p) + kodiraj(tekst, p) + b"\x1bt\x00\x1bR\x00\n"
    b += b"-" * sirina + b"\n" + (b"1234567890" * 7)[:sirina] + b"\n"
    b += b"(gornji redak mora stati tocno u sirinu)\n"
    return kraj(b)


def listic_racun(p, sirina):
    """Probni račun: stavke normalno, UKUPNO dvostruke visine i širine (GS ! 0x11) i podebljano."""
    def red(lijevo, desno, s=sirina):
        return lijevo[: s - len(desno) - 1].ljust(s - len(desno)) + desno

    b = bytearray(b"\x1b@" + pocetak(p))
    b += b"\x1ba\x01\x1bE\x01" + kodiraj("PROBNI RAČUN", p) + b"\x1bE\x00\n"
    b += kodiraj("(nije fiskalni račun)", p) + b"\n\x1ba\x00" + b"-" * sirina + b"\n"
    for naziv, kol, cij in (("Matematička 1/2 Target", 2, 1.40), ("Bilježnica A4 kocke", 1, 2.10),
                            ("Šiljilo s posudicom", 3, 0.90)):
        b += kodiraj(naziv, p) + b"\n"
        b += kodiraj(red(f"  {kol} x {cij:.2f}".replace(".", ","), f"{kol * cij:.2f}".replace(".", ",")), p) + b"\n"
    b += b"-" * sirina + b"\n"
    ukupno = f"{2 * 1.40 + 2.10 + 3 * 0.90:.2f}".replace(".", ",")
    if p.get("veliki", True):
        b += b"\x1bE\x01\x1d!\x11" + kodiraj(red("UKUPNO", ukupno + " EUR", sirina // 2), p) + b"\x1d!\x00\x1bE\x00\n"
    else:
        b += b"\x1bE\x01" + kodiraj(red("UKUPNO", ukupno + " EUR"), p) + b"\x1bE\x00\n"
    b += b"-" * sirina + b"\n" + kodiraj("Način plaćanja: Kartice", p) + b"\n"
    b += b"\x1ba\x01" + kodiraj("HVALA NA POVJERENJU", p) + b"\x1ba\x00\n"
    return kraj(b + b"\x1bt\x00\x1bR\x00", p)


def slika():
    try:
        from PIL import Image, ImageDraw, ImageFont
        font = None
        for ime in ("arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"):
            try:
                font = ImageFont.truetype(ime, 32)
                break
            except OSError:
                continue
        if font is None:
            return b"(nema fonta)\n"
        im = Image.new("1", (384, 48), 1)
        ImageDraw.Draw(im).text((4, 4), "ČĆŠŽĐ čćšžđ", font=font, fill=0)
        return b"\x1dv0\x00" + bytes([48, 0, 48, 0]) + bytes(x ^ 0xFF for x in im.tobytes()) + b"\n"
    except Exception:
        return b"(slika preskocena)\n"


# ------------------------------------------------------------------ Windows
def pisaci():
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
         "Get-CimInstance Win32_Printer | ForEach-Object { $_.Name }"],
        capture_output=True, creationflags=NO_WINDOW, timeout=30).stdout.decode("utf-8-sig")
    return sorted(r.strip() for r in out.splitlines() if r.strip())


def posalji(ime, podaci):
    from ctypes import wintypes as w

    class DocInfo(ctypes.Structure):
        _fields_ = [("naziv", w.LPWSTR), ("izlaz", w.LPWSTR), ("vrsta", w.LPWSTR)]

    sp = ctypes.WinDLL("winspool.drv", use_last_error=True)
    sp.OpenPrinterW.argtypes = [w.LPWSTR, ctypes.POINTER(w.HANDLE), ctypes.c_void_p]
    sp.StartDocPrinterW.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(DocInfo)]
    sp.StartDocPrinterW.restype = w.DWORD
    sp.WritePrinter.argtypes = [w.HANDLE, ctypes.c_char_p, w.DWORD, ctypes.POINTER(w.DWORD)]
    for f in (sp.StartPagePrinter, sp.EndPagePrinter, sp.EndDocPrinter, sp.ClosePrinter):
        f.argtypes = [w.HANDLE]

    def ok(x):
        if not x:
            raise ctypes.WinError(ctypes.get_last_error())

    h = w.HANDLE()
    ok(sp.OpenPrinterW(ime, ctypes.byref(h), None))
    try:
        ok(sp.StartDocPrinterW(h, 1, ctypes.byref(DocInfo("POS pisac test", None, "RAW"))))
        try:
            ok(sp.StartPagePrinter(h))
            n = w.DWORD()
            ok(sp.WritePrinter(h, podaci, len(podaci), ctypes.byref(n)))
            ok(sp.EndPagePrinter(h))
        finally:
            sp.EndDocPrinter(h)
    finally:
        sp.ClosePrinter(h)


# ------------------------------------------------------------------ prozor
class Program:
    def __init__(self, root):
        self.root = root
        root.title(f"{APP}  {VERZIJA}")
        root.geometry("680x760")
        self.profili, izvor = ucitaj_profile()
        f = ttk.Frame(root, padding=14)
        f.pack(fill="both", expand=True)

        ttk.Label(f, text="1. Pisač računa", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        r = ttk.Frame(f)
        r.pack(fill="x", pady=(2, 10))
        self.pisac = ttk.Combobox(r, state="readonly")
        self.pisac.pack(side="left", fill="x", expand=True)
        ttk.Button(r, text="Osvježi", command=self.osvjezi).pack(side="left", padx=(6, 0))

        ttk.Label(f, text="2. Brzi test: poznati pisači", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(f, text=f"Popis profila: {izvor}. Ispiši listić i odaberi broj retka s ispravnim slovima.",
                  foreground="#555").pack(anchor="w")
        r = ttk.Frame(f)
        r.pack(fill="x", pady=(2, 10))
        ttk.Button(r, text="Ispiši listić profila", command=self.ispisi_profile).pack(side="left")
        ttk.Label(r, text="  Ispravan redak:").pack(side="left")
        self.redak = ttk.Combobox(r, width=40, state="readonly")
        self.redak.pack(side="left", fill="x", expand=True)
        self.redak.bind("<<ComboboxSelected>>", self.odabran_profil)

        ttk.Label(f, text="3. Nepoznat pisač: puni test", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(f, text="Svih 80 stranica. Nađi redak sa slovima i upiši broj i stupac.",
                  foreground="#555").pack(anchor="w")
        r = ttk.Frame(f)
        r.pack(fill="x", pady=(2, 4))
        ttk.Button(r, text="Ispiši puni test", command=lambda: self.ispis(listic_puni())).pack(side="left")
        ttk.Label(r, text="  Broj:").pack(side="left")
        self.broj = ttk.Spinbox(r, from_=0, to=255, width=5)
        self.broj.set(18)
        self.broj.pack(side="left")
        ttk.Label(r, text=" Stupac:").pack(side="left")
        self.stupac = ttk.Combobox(r, width=17, state="readonly",
                                   values=[f"{s}: {k}" for s, k in zip("ABCDE", KODIRANJA)])
        self.stupac.current(0)
        self.stupac.pack(side="left")
        ttk.Label(f, text="Za domaća slova (2. dio listića, R broj) odaberi stupac D ili E i upiši R broj.",
                  foreground="#555").pack(anchor="w")
        r = ttk.Frame(f)
        r.pack(fill="x", pady=(0, 10))
        ttk.Label(r, text="Širina:").pack(side="left")
        self.sirina = ttk.Spinbox(r, from_=24, to=64, width=5)
        self.sirina.set(42)
        self.sirina.pack(side="left")
        ttk.Button(r, text="Provjeri ovu postavku", command=self.provjeri).pack(side="left", padx=6)

        ttk.Label(f, text="4. Ostalo za ovaj pisač", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        r = ttk.Frame(f)
        r.pack(fill="x", pady=(2, 4))
        ttk.Label(r, text="Klijent:").pack(side="left")
        self.klijent = ttk.Entry(r)
        self.klijent.pack(side="left", fill="x", expand=True)
        r = ttk.Frame(f)
        r.pack(fill="x", pady=(0, 4))
        ttk.Label(r, text="Rezanje:").pack(side="left")
        self.rezanje = ttk.Combobox(r, width=14, state="readonly", values=[v[0] for v in REZANJE.values()])
        self.rezanje.current(0)
        self.rezanje.pack(side="left")
        ttk.Button(r, text="Test rezanja", command=lambda: self.ispis(listic_rezanje(self.profil()))).pack(
            side="left", padx=(4, 14))
        ttk.Label(r, text="Ladica:").pack(side="left")
        self.ladica = ttk.Combobox(r, width=16, state="readonly", values=[v[0] for v in LADICA.values()])
        self.ladica.current(0)
        self.ladica.pack(side="left")
        ttk.Button(r, text="Otvori ladicu", command=self.test_ladice).pack(side="left", padx=4)
        r = ttk.Frame(f)
        r.pack(fill="x", pady=(0, 10))
        self.veliki = tk.BooleanVar(value=True)
        ttk.Checkbutton(r, text="Veliki ispis (UKUPNO) radi", variable=self.veliki).pack(side="left")
        ttk.Button(r, text="Probni račun", command=self.racun).pack(side="left", padx=6)
        ttk.Button(r, text="Spremi kao profil", command=self.spremi).pack(side="left")

        ttk.Label(f, text="Rezultat za Kasu", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.rez = tk.Text(f, height=8, wrap="word", font=("Consolas", 10))
        self.rez.pack(fill="both", expand=True, pady=(2, 6))
        r = ttk.Frame(f)
        r.pack(fill="x")
        ttk.Button(r, text="Kopiraj rezultat", command=self.kopiraj).pack(side="left")
        ttk.Button(r, text="Provjeri nadogradnje", command=lambda: self.nadogradnje(True)).pack(side="right")

        self.trenutni = None
        self.napuni_profile()
        self.osvjezi()
        root.after(3000, self.nadogradnje)

    def svi_profili(self):
        return self.profili.get("profili", []) + moji_profili()

    def napuni_profile(self):
        self.redak["values"] = [f"{i:02d} {p['naziv']}" for i, p in enumerate(self.svi_profili(), 1)]

    def osvjezi(self):
        try:
            lst = pisaci()
        except Exception as e:
            lst = []
            messagebox.showwarning(APP, f"Ne mogu dohvatiti popis pisača.\n\n{e}")
        self.pisac["values"] = lst
        pos = [p for p in lst if re.search(r"pos|80|58|receipt|xp|tm-|termal|thermal", p, re.I)]
        if pos:
            self.pisac.set(pos[0])
        elif lst:
            self.pisac.current(0)

    def ispis(self, podaci):
        ime = self.pisac.get()
        if not ime:
            messagebox.showwarning(APP, "Odaberi pisač.")
            return False
        try:
            posalji(ime, podaci)
            return True
        except Exception as e:
            messagebox.showerror(APP, f"Ispis nije uspio.\n\n{e}")
            return False

    def int_sirina(self):
        try:
            return max(24, min(64, int(self.sirina.get())))
        except ValueError:
            return 42

    def ispisi_profile(self):
        if self.ispis(listic_profili(self.svi_profili(), self.int_sirina())):
            messagebox.showinfo(APP, "Listić je poslan. Odaberi broj retka u kojem su sva slova ispravna.")

    def rucni(self):
        kod = list(KODIRANJA.values())[self.stupac.current()]
        n = int(self.broj.get())
        if kod in ("jus", "jus2"):
            return {"naziv": f"ESC R {n} + {kod}", "esc_t": 0, "esc_r": n, "kodiranje": kod,
                    "sirina": self.int_sirina()}
        return {"naziv": f"ESC t {n} + {kod}", "esc_t": n, "kodiranje": kod, "sirina": self.int_sirina()}

    def profil(self):
        """Zadnji prikazani profil (ili ručna postavka) + postavke iz dijela 4."""
        p = dict(self.trenutni) if self.trenutni else self.rucni()
        p["rezanje"] = list(REZANJE)[max(0, self.rezanje.current())]
        p["ladica"] = list(LADICA)[max(0, self.ladica.current())]
        p["veliki"] = bool(self.veliki.get())
        k = self.klijent.get().strip()
        if k:
            p["klijent"] = k
        else:
            p.pop("klijent", None)
        return p

    def racun(self):
        try:
            p = self.profil()
        except ValueError:
            return
        if self.ispis(listic_racun(p, int(p.get("sirina", self.int_sirina())))):
            messagebox.showinfo(APP, "Ako je UKUPNO ispalo krivo (izlazi iz papira ili su čudni znakovi), "
                                     "isključi \"Veliki ispis radi\" i ispiši ponovno.")

    def test_ladice(self):
        p = self.profil()
        if p["ladica"] == "nema":
            messagebox.showinfo(APP, "Odabrano je \"Nema ladice\".")
            return
        self.ispis(listic_ladica(p))

    def provjeri(self):
        try:
            p = self.rucni()
        except ValueError:
            messagebox.showwarning(APP, "Broj stranice mora biti broj.")
            return
        if self.ispis(listic_jedan(p, p["sirina"])):
            self.pokazi(p)

    def odabran_profil(self, _=None):
        p = self.svi_profili()[self.redak.current()]
        self.pokazi(p)
        if messagebox.askyesno(APP, "Ispisati provjeru s nekoliko riječi za ovaj profil?"):
            self.ispis(listic_jedan(p, int(p.get("sirina", self.int_sirina()))))

    def pokazi(self, p):
        self.trenutni = {k: v for k, v in p.items() if k not in ("rezanje", "ladica", "veliki", "klijent")}
        if p.get("rezanje") in REZANJE:
            self.rezanje.current(list(REZANJE).index(p["rezanje"]))
        if p.get("ladica") in LADICA:
            self.ladica.current(list(LADICA).index(p["ladica"]))
        if "veliki" in p:
            self.veliki.set(bool(p["veliki"]))
        if p.get("klijent"):
            self.klijent.delete(0, "end")
            self.klijent.insert(0, p["klijent"])
        self.osvjezi_rezultat()

    def osvjezi_rezultat(self):
        p = self.profil()
        naziv_kod = {v: k for k, v in KODIRANJA.items()}.get(p["kodiranje"], p["kodiranje"])
        t = (f"Pisač u Windowsu: {self.pisac.get()}\n"
             f"Profil: {p['naziv']}\n"
             f"Kodna stranica (ESC t): {p['esc_t']}\n"
             + (f"Domaća slova (ESC R): {p['esc_r']}\n" if p.get("esc_r") is not None else "")
             + f"Kodiranje teksta: {naziv_kod}\n"
             f"Širina retka: {p.get('sirina', self.int_sirina())} znakova\n"
             f"Rezanje: {REZANJE[p['rezanje']][0]}\n"
             f"Ladica: {LADICA[p['ladica']][0]}\n"
             f"Veliki ispis: {'radi' if p['veliki'] else 'NE radi'}\n"
             + (f"Klijent: {p['klijent']}\n" if p.get("klijent") else "")
             + f"(POS pisač {VERZIJA})\n\n"
             f"Za profili.json:\n{json.dumps(p, ensure_ascii=False)}")
        self.rez.delete("1.0", "end")
        self.rez.insert("1.0", t)

    def spremi(self):
        try:
            p = self.profil()
        except ValueError:
            return
        if not self.trenutni:
            p["naziv"] = f"{self.pisac.get() or 'Pisač'} ({p['naziv']})"
        if p.get("klijent") and p["klijent"] not in p["naziv"]:
            p["naziv"] = f"{p['klijent']}: {p['naziv']}"
        p["provjereno"] = True
        spremi_moj(p)
        self.napuni_profile()
        self.pokazi(p)
        messagebox.showinfo(APP, "Profil je spremljen na ovom računalu.\n\n"
                                 "Kopiraj rezultat i pošalji ga, da se doda u zajednički popis na GitHubu.")

    def kopiraj(self):
        try:
            self.osvjezi_rezultat()     # pokupi zadnje promjene iz dijela 4 (klijent, rezanje...)
        except ValueError:
            pass
        self.root.clipboard_clear()
        self.root.clipboard_append(self.rez.get("1.0", "end").strip())

    # ------------------------------------------------------------ nadogradnje
    def nadogradnje(self, rucno=False):
        if not getattr(sys, "frozen", False) and not rucno:
            return

        def rad():
            try:
                info = json.loads(dohvati(NADOGRADNJA_URL, 15).decode("utf-8-sig"))
                self.root.after(0, lambda: self.nova(info, rucno))
            except Exception as e:
                if rucno:
                    poruka = f"Ne mogu provjeriti nadogradnje.\n\n{e}"
                    self.root.after(0, lambda: messagebox.showwarning(APP, poruka))
        threading.Thread(target=rad, daemon=True).start()

    def nova(self, info, rucno):
        novo = info.get("verzija", "")
        if VERZIJA != "dev" and ver(novo) <= ver(VERZIJA):
            if rucno:
                messagebox.showinfo(APP, f"Imaš najnoviju verziju ({VERZIJA}).")
            return
        if not getattr(sys, "frozen", False):
            messagebox.showinfo(APP, f"Na GitHubu je verzija {novo}.")
            return
        if messagebox.askyesno(APP, f"Dostupna je nova verzija {novo} (sada {VERZIJA}).\n\n"
                                    f"Nadograditi sada? Program će se ponovno pokrenuti."):
            self.nadogradi(info)

    def nadogradi(self, info):
        exe = sys.executable
        try:
            data = dohvati(info["exe"], 120)
            if hashlib.sha256(data).hexdigest() != info.get("exe_sha256", "").lower():
                raise ValueError("Preuzeta datoteka nije ispravna (sha256).")
            novi = exe + ".novi"
            with open(novi, "wb") as f:
                f.write(data)
        except Exception as e:
            messagebox.showerror(APP, f"Nadogradnja nije uspjela.\n\n{e}")
            return
        bat = os.path.join(tempfile.gettempdir(), f"pospisac_nadogradnja_{os.getpid()}.bat")
        with open(bat, "w", encoding="mbcs") as f:
            f.write("@echo off\r\n"
                    f":cekaj\r\ntimeout /t 1 /nobreak >nul\r\n"
                    f'move /y "{novi}" "{exe}" >nul 2>&1 || goto cekaj\r\n'
                    f'start "" "{exe}"\r\ndel "%~f0"\r\n')
        subprocess.Popen(["cmd", "/c", bat], creationflags=NO_WINDOW)
        self.root.destroy()


def samotest(izlaz):
    """Za GitHub Actions: provjeri da sve gradi listiće bez pisača."""
    try:
        with open(resurs("profili.json"), encoding="utf-8-sig") as f:
            prof = json.load(f)["profili"]
        assert prof, "prazan profili.json"
        assert len(listic_profili(prof)) > 100
        assert len(listic_puni()) > 5000
        assert len(listic_jedan(prof[0], 42)) > 50
        assert listic_ladica({"ladica": "pin5"}).endswith(b"\x1bp\x01\x19\xfa")
        assert listic_rezanje({"rezanje": "potpuno"}).endswith(b"\x1dV\x41\x00")
        for x in prof:
            assert len(listic_racun(x, int(x.get("sirina", 42)))) > 200
        rez = "OK"
    except Exception as e:
        rez = f"GRESKA {e!r}"
    with open(izlaz, "w") as f:
        f.write(rez)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--samotest":
        samotest(sys.argv[2])
        sys.exit(0)
    root = tk.Tk()
    try:
        root.iconbitmap(resurs("pisac.ico"))
    except Exception:
        pass
    Program(root)
    root.mainloop()
