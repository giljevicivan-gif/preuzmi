; Lađa PDF — instalacija (NSIS). Gradi je GitHub Actions: makensis /DVERZIJA=x installer.nsi
; Instalira bez administratora u %LOCALAPPDATA%\Programs\LadjaPDF (tamo se program i sam nadograđuje).
Unicode true
!include "MUI2.nsh"

!ifndef VERZIJA
  !define VERZIJA "0"
!endif
!define APPNAME "Lađa PDF"
!define UNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\LadjaPDF"

Name "${APPNAME}"
OutFile "LadjaPDF_Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\LadjaPDF"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "${APPNAME} ${VERZIJA}"
VIProductVersion "1.0.0.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "FileDescription" "${APPNAME} - instalacija"
VIAddVersionKey "ProductVersion" "${VERZIJA}"
VIAddVersionKey "CompanyName" "Ivan Giljević"
VIAddVersionKey "LegalCopyright" "Ivan Giljević"
VIAddVersionKey "FileVersion" "${VERZIJA}"

!define MUI_ICON "ladja.ico"
!define MUI_UNICON "ladja.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "Instalirat će se ${APPNAME} ${VERZIJA} — čitač i uređivač PDF-a.$\r$\n$\r$\nNe treba administrator. Program se kasnije sam nadograđuje.$\r$\n$\r$\nKlikni Dalje za nastavak."
!define MUI_FINISHPAGE_RUN "$INSTDIR\LadjaPDF.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Pokreni ${APPNAME}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Croatian"

Section "Instaliraj"
  nsExec::Exec 'taskkill /f /im LadjaPDF.exe'
  Sleep 500
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\_internal"
  File /r "dist\LadjaPDF\*.*"
  WriteUninstaller "$INSTDIR\Ukloni.exe"

  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\LadjaPDF.exe"
  CreateShortcut "$SMPROGRAMS\${APPNAME}.lnk" "$INSTDIR\LadjaPDF.exe"

  ; Postavke -> Aplikacije (uklanjanje)
  WriteRegStr HKCU "${UNINST}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINST}" "DisplayVersion" "${VERZIJA}"
  WriteRegStr HKCU "${UNINST}" "Publisher" "Ivan Giljević"
  WriteRegStr HKCU "${UNINST}" "DisplayIcon" "$INSTDIR\LadjaPDF.exe"
  WriteRegStr HKCU "${UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST}" "UninstallString" '"$INSTDIR\Ukloni.exe"'
  WriteRegDWORD HKCU "${UNINST}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST}" "NoRepair" 1

  ; "Otvori pomoću" za PDF (ne mijenja zadani program — to korisnik bira sam)
  WriteRegStr HKCU "Software\Classes\LadjaPDF.Dokument" "" "PDF dokument"
  WriteRegStr HKCU "Software\Classes\LadjaPDF.Dokument\DefaultIcon" "" "$INSTDIR\LadjaPDF.exe,0"
  WriteRegStr HKCU "Software\Classes\LadjaPDF.Dokument\shell\open\command" "" '"$INSTDIR\LadjaPDF.exe" "%1"'
  WriteRegStr HKCU "Software\Classes\.pdf\OpenWithProgids" "LadjaPDF.Dokument" ""
  WriteRegStr HKCU "Software\Classes\Applications\LadjaPDF.exe" "FriendlyAppName" "${APPNAME}"
  WriteRegStr HKCU "Software\Classes\Applications\LadjaPDF.exe\SupportedTypes" ".pdf" ""
  WriteRegStr HKCU "Software\Classes\Applications\LadjaPDF.exe\shell\open\command" "" '"$INSTDIR\LadjaPDF.exe" "%1"'
  ; da se Lađa PDF pojavi u Postavke -> Zadane aplikacije
  WriteRegStr HKCU "Software\LadjaPDF\Capabilities" "ApplicationName" "${APPNAME}"
  WriteRegStr HKCU "Software\LadjaPDF\Capabilities" "ApplicationDescription" "Čitač i uređivač PDF-a"
  WriteRegStr HKCU "Software\LadjaPDF\Capabilities\FileAssociations" ".pdf" "LadjaPDF.Dokument"
  WriteRegStr HKCU "Software\RegisteredApplications" "LadjaPDF" "Software\LadjaPDF\Capabilities"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'

  ; tiha instalacija = automatska nadogradnja iz programa -> ponovno pokreni program
  IfSilent 0 +2
    Exec '"$INSTDIR\LadjaPDF.exe"'
SectionEnd

Section "Uninstall"
  nsExec::Exec 'taskkill /f /im LadjaPDF.exe'
  Sleep 500
  Delete "$DESKTOP\${APPNAME}.lnk"
  Delete "$SMPROGRAMS\${APPNAME}.lnk"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "${UNINST}"
  DeleteRegKey HKCU "Software\Classes\LadjaPDF.Dokument"
  DeleteRegValue HKCU "Software\Classes\.pdf\OpenWithProgids" "LadjaPDF.Dokument"
  DeleteRegKey HKCU "Software\Classes\Applications\LadjaPDF.exe"
  DeleteRegKey HKCU "Software\LadjaPDF"
  DeleteRegValue HKCU "Software\RegisteredApplications" "LadjaPDF"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd
