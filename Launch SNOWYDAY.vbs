Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = root
portable = root & "\dist\SNOWYDAY.Portable.2.0.0.exe"
If fso.FileExists(portable) Then
    shell.Run """" & portable & """", 1, False
Else
    shell.Run "node """ & root & "\build\run.cjs"" dev", 0, False
End If
