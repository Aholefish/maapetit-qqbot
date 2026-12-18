Option Explicit
' Open the local console in the default browser.
Dim sh, fso, root, portFile, port, url, f
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)

portFile = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\MaaPetitQQBot\port.txt"
If Not fso.FileExists(portFile) Then portFile = root & "\port.txt"

If Not fso.FileExists(portFile) Then
  MsgBox "Console is not running. Please start the plugin first.", 48, "MaaPetit QQ Bot"
  WScript.Quit 1
End If

Set f = fso.OpenTextFile(portFile, 1)
port = Trim(f.ReadAll)
f.Close
If port = "" Then port = "18080"

url = "http://127.0.0.1:" & port & "/"
sh.Run url
