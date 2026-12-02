Dim shell, scriptPath
Set shell = CreateObject("WScript.Shell")
scriptPath = Left(WScript.ScriptFullName, InStrRev(WScript.ScriptFullName, "\"))
shell.CurrentDirectory = scriptPath
shell.Run "powershell -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & scriptPath & "Radio Slop - Close.ps1""", 0, False
