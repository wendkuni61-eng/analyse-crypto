; Construction : voir installateur/construire.sh
Target amd64-unicode
ManifestDPIAware true
SetCompressor /SOLID lzma
!include MUI2.nsh
!define NOM "Analyse Crypto"
!define CLE "Software\Microsoft\Windows\CurrentVersion\Uninstall\AnalyseCrypto"
Name "${NOM}"
OutFile "${SORTIE}"
InstallDir "$LOCALAPPDATA\Programs\Analyse Crypto"
RequestExecutionLevel user  ; aucun droit administrateur nécessaire
!define MUI_ICON "${SOURCE}\icone.ico"
!define MUI_UNICON "${SOURCE}\icone.ico"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION Ouvrir
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "French"

Function Ouvrir
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\python\pythonw.exe" -m analyse_crypto.bureau'
FunctionEnd

Section
  SetOutPath "$INSTDIR"
  SetOverwrite off  ; garde les réglages de l'utilisateur
  File "${SOURCE}\config.json"
  SetOverwrite ifdiff
  File "${SOURCE}\resultats_*.json"
  File "${SOURCE}\icone.ico"
  File /r "${SOURCE}\analyse_crypto"
  File /r "${SOURCE}\python"
  WriteUninstaller "$INSTDIR\Desinstaller.exe"
  ; Le dossier de travail des raccourcis est celui de SetOutPath.
  CreateShortcut "$DESKTOP\${NOM}.lnk" "$INSTDIR\python\pythonw.exe" "-m analyse_crypto.bureau" "$INSTDIR\icone.ico"
  CreateShortcut "$SMPROGRAMS\${NOM}.lnk" "$INSTDIR\python\pythonw.exe" "-m analyse_crypto.bureau" "$INSTDIR\icone.ico"
  WriteRegStr HKCU "${CLE}" "DisplayName" "${NOM}"
  WriteRegStr HKCU "${CLE}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${CLE}" "DisplayIcon" "$INSTDIR\icone.ico"
  WriteRegStr HKCU "${CLE}" "UninstallString" '"$INSTDIR\Desinstaller.exe"'
  WriteRegDWORD HKCU "${CLE}" "NoModify" 1
  WriteRegDWORD HKCU "${CLE}" "NoRepair" 1
SectionEnd

Section Uninstall
  Delete "$DESKTOP\${NOM}.lnk"
  Delete "$SMPROGRAMS\${NOM}.lnk"
  RMDir /r "$INSTDIR\analyse_crypto"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\maj-neuf"
  RMDir /r "$INSTDIR\maj-ancien"
  Delete "$INSTDIR\*.json"
  Delete "$INSTDIR\icone.ico"
  Delete "$INSTDIR\Desinstaller.exe"
  RMDir "$INSTDIR"
  RMDir /r "$LOCALAPPDATA\AnalyseCrypto"
  DeleteRegKey HKCU "${CLE}"
SectionEnd
