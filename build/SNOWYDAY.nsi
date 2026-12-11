Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!addplugindir /x86-unicode "${PLUGINS}"

Name "SNOWYDAY"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\SNOWYDAY"
RequestExecutionLevel user
AutoCloseWindow true
ShowInstDetails nevershow
SetCompressor /SOLID lzma
SetCompressorDictSize 32

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "SNOWYDAY"
VIAddVersionKey "CompanyName" "heirofplums"
VIAddVersionKey "FileDescription" "SNOWYDAY Setup"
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
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "SNOWYDAY requires 64-bit Windows." /SD IDOK
    Abort
  ${EndIf}
  System::Call 'kernel32::CreateMutexW(p 0, i 1, w "Local\SNOWYDAY-Setup") p .r0 ?e'
  Pop $1
  StrCmp $1 183 0 +3
    SetErrorLevel 1
    Abort
FunctionEnd

Section "SNOWYDAY"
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
  MessageBox MB_RETRYCANCEL|MB_ICONINFORMATION "Close SNOWYDAY to continue setup." /SD IDCANCEL IDRETRY retry_close
  SetErrorLevel 2
  Quit
install_files:
  SetOverwrite on
  SetOutPath "$INSTDIR\Studio"
  File /r "${STAGING}\*"
  WriteUninstaller "$INSTDIR\Uninstall SNOWYDAY.exe"
  CreateShortcut "$SMPROGRAMS\SNOWYDAY.lnk" "$INSTDIR\Studio\electron\SNOWYDAY.exe"
  CreateShortcut "$DESKTOP\SNOWYDAY.lnk" "$INSTDIR\Studio\electron\SNOWYDAY.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SNOWYDAY" "DisplayName" "SNOWYDAY"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SNOWYDAY" "Publisher" "heirofplums"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SNOWYDAY" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SNOWYDAY" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SNOWYDAY" "DisplayIcon" "$INSTDIR\Studio\electron\SNOWYDAY.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SNOWYDAY" "UninstallString" '"$INSTDIR\Uninstall SNOWYDAY.exe"'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SNOWYDAY" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SNOWYDAY" "NoRepair" 1
SectionEnd

Function .onInstSuccess
  IfSilent finished
  HideWindow
  Exec '"$INSTDIR\Studio\electron\SNOWYDAY.exe"'
finished:
FunctionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$SMPROGRAMS\SNOWYDAY.lnk"
  Delete "$DESKTOP\SNOWYDAY.lnk"
  RMDir /r "$INSTDIR\Studio"
  Delete "$INSTDIR\Uninstall SNOWYDAY.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SNOWYDAY"
SectionEnd
