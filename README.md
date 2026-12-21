# Preuzimanje

Stranica: https://giljevicivan-gif.github.io/preuzmi/

Datoteka scan.bin je sifrirana (AES-256-GCM, lozinka). Izvorne skripte su u privatnom repou scan-folder-setup.

## Daljinski pristup

- Instalacija: https://raw.githubusercontent.com/giljevicivan-gif/preuzmi/main/daljinski/Daljinski_Setup.exe
  (bez administratora, u %LOCALAPPDATA%\Programs\DaljinskiPristup, prečac na radnoj površini, uklanjanje preko Postavki sustava)
- `Daljinski.zip` - isti program bez instalacije; iz njega se programi ažuriraju
- `daljinski/verzija.json` - instalirani programi ovdje provjeravaju ima li nove verzije i sami se ažuriraju.
  Za novu verziju zamijeni `Daljinski.zip` i u `verzija.json` upiši novu verziju i `zip_sha256`.

## Lađa PDF

Čitač i uređivač PDF-a (bilješke, potpis, spajanje/dijeljenje, lozinke...).

- Instalacija: https://raw.githubusercontent.com/giljevicivan-gif/preuzmi/main/ladja-pdf/LadjaPDF_Setup.exe
  (bez administratora, u %LOCALAPPDATA%\Programs\LadjaPDF, prečac na radnoj površini, "Otvori pomoću" za PDF,
  uklanjanje preko Postavki sustava)
- Izvorni kod: `ladja-pdf/izvor/` (`LadjaPDF.py`, `installer.nsi`, `ladja.ico`)
- **Nova verzija:** promijeni bilo što u `ladja-pdf/izvor/` i pošalji na `main`. GitHub Actions
  (`.github/workflows/ladja-pdf.yml`) sam napravi `LadjaPDF_Setup.exe`, `LadjaPDF.zip` i `verzija.json`
  (verzija = datum + broj izgradnje). Instalirani programi to vide kod pokretanja i nude nadogradnju.

## POS pisač

Test slova (č ć š ž đ) i kodnih stranica za ESC/POS pisače računa. Jedna datoteka, bez instalacije.

- Preuzimanje: https://raw.githubusercontent.com/giljevicivan-gif/preuzmi/main/pos-pisac/POSPisac.exe
- **Novi pisač:** u programu klikni "Kopiraj rezultat"; zadnji redak je gotov profil. Dodaj ga u `pos-pisac/profili.json`
  (polja: `naziv`, `esc_t`, `esc_r`, `kodiranje`, `sirina`, `rezanje` djelomicno/potpuno/nema, `ladica` pin2/pin5/nema,
  `veliki`, `klijent`, `provjereno`) i pošalji na `main`. Programi ga povuku kod sljedećeg pokretanja, bez nove verzije.
- **Nova verzija programa:** promijeni `pos-pisac/izvor/` i pošalji na `main`. GitHub Actions
  (`.github/workflows/pos-pisac.yml`) napravi `POSPisac.exe` i `verzija.json`; pokrenuti programi nude nadogradnju.

## Relej (Daljinski pristup)

Na Linux serveru (Ubuntu/Debian), jedna naredba (ista naredba i za nadogradnju):

    curl -fsSL https://raw.githubusercontent.com/giljevicivan-gif/preuzmi/main/relej/postavi.sh | sudo bash
