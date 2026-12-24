Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!addplugindir /x86-unicode "${PLUGINS}"

!define STUDIO "SNOWYDAY 2"
!define STUDIO_DIR "$LOCALAPPDATA\Programs\${STUDIO}"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${STUDIO}"

Name "${STUDIO}"
OutFile "${OUTPUT}"
InstallDir "${STUDIO_DIR}"
RequestExecutionLevel user
AutoCloseWindow true
ShowInstDetails nevershow
SetCompressor /SOLID lzma
SetCompressorDictSize 32

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "SNOWYDAY"
VIAddVersionKey "CompanyName" "heirofplums"
VIAddVersionKey "FileDescription" "${STUDIO} Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "2026 heirofplums"

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  ; Never let /D redirect the close helper or payload over a v1 installation.
  StrCpy $INSTDIR "${STUDIO_DIR}"
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "SNOWYDAY requires 64-bit Windows." /SD IDOK
    Abort
  ${EndIf}
  System::Call 'kernel32::CreateMutexW(p 0, i 1, w "Local\SNOWYDAY-2-Setup") p .r0 ?e'
  Pop $1
  StrCmp $1 183 0 +3
    SetErrorLevel 1
    Abort
FunctionEnd

Section "${STUDIO}"
  SetShellVarContext current
  SetDetailsPrint none
  InitPluginsDir
  IfSilent check_running
  File /oname=$PLUGINSDIR\SNOWYDAY.ico "${ICON}"
  SpiderBanner::Show /MODERN /ICON "$PLUGINSDIR\SNOWYDAY.ico"
  FindWindow $0 "#32770" "" $HWNDPARENT
  FindWindow $0 "#32770" "" $HWNDPARENT $0
  GetDlgItem $0 $0 1000
  SendMessage $0 ${WM_SETTEXT} 0 "STR:Installing, please wait..."
check_running:
  File /oname=$PLUGINSDIR\CloseInstalledStudio.exe "${CLOSE_STUDIO}"
retry_close:
  ExecWait '"$PLUGINSDIR\CloseInstalledStudio.exe" "$INSTDIR\Studio\electron\SNOWYDAY.exe"' $0
  StrCmp $0 0 install_files
  MessageBox MB_RETRYCANCEL|MB_ICONINFORMATION "Close ${STUDIO} to continue setup." /SD IDCANCEL IDRETRY retry_close
  SetErrorLevel 2
  Quit
install_files:
  SetOverwrite on
  SetOutPath "$INSTDIR\Studio"
  File /r "${STAGING}\*"
  WriteUninstaller "$INSTDIR\Uninstall ${STUDIO}.exe"
  CreateShortcut "$SMPROGRAMS\${STUDIO}.lnk" "$INSTDIR\Studio\electron\SNOWYDAY.exe"
  CreateShortcut "$DESKTOP\${STUDIO}.lnk" "$INSTDIR\Studio\electron\SNOWYDAY.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${STUDIO}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "heirofplums"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\Studio\electron\SNOWYDAY.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall ${STUDIO}.exe"'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Function .onInstSuccess
  IfSilent finished
  HideWindow
  Exec '"$INSTDIR\Studio\electron\SNOWYDAY.exe"'
finished:
FunctionEnd

Function un.onInit
  ; Only remove files from this release's per-user directory.
  StrCmp $INSTDIR "${STUDIO_DIR}" +2
  Abort
FunctionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$SMPROGRAMS\${STUDIO}.lnk"
  Delete "$DESKTOP\${STUDIO}.lnk"
  RMDir /r "$INSTDIR\Studio"
  Delete "$INSTDIR\Uninstall ${STUDIO}.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
SectionEnd
