' Start the Paper Trader watchdog with no window.
Option Explicit
Dim fso, shell, folder
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = folder
shell.Run """" & fso.BuildPath(folder, "run_watchdog.bat") & """ --silent", 0, False
