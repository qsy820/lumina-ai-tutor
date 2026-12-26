Option Explicit
Dim fso, shell, scriptDir, pythonwPath, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)

pythonwPath = "C:\AnacondaPrompt\pythonw.exe"
If Not fso.FileExists(pythonwPath) Then
    pythonwPath = "pythonw.exe"
End If

shell.CurrentDirectory = scriptDir
cmd = """" & pythonwPath & """ """ & scriptDir & "\main.py"""
shell.Run cmd, 0, False
