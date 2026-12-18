Option Explicit
' Start MaaPetit QQ Bot daemon silently (no window).
Dim sh, fso, root, py, cmd, daemonCmd
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)

py = root & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(py) Then py = "pythonw.exe"

sh.CurrentDirectory = root
daemonCmd = """" & py & """ """ & root & "\launcher.py"" daemon"
On Error Resume Next
sh.Run daemonCmd, 0, False
If Err.Number <> 0 Then
  MsgBox "Failed to start. Please run install first (see README).", 16, "MaaPetit QQ Bot"
End If
