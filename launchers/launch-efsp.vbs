Dim fso, shell, dir, bat
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
bat = dir & "\run-efsp.bat"
shell.CurrentDirectory = dir
shell.Run Chr(34) & bat & Chr(34), 0, False
