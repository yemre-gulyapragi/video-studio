# Creates the "Video Studio" shortcut on the desktop (kept ASCII: PowerShell 5.1 reads BOM-less files as ANSI).
$root = $PSScriptRoot
$electron = Join-Path $root "desktop\node_modules\electron\dist\electron.exe"
if (-not (Test-Path $electron)) {
  Write-Error "Electron not found. Run kurulum.cmd first."
  exit 1
}

$link = Join-Path ([Environment]::GetFolderPath("Desktop")) "Video Studio.lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($link)
$shortcut.TargetPath = $electron
$shortcut.Arguments = '"' + (Join-Path $root "desktop") + '"'
$shortcut.WorkingDirectory = $root
$shortcut.IconLocation = "$electron,0"
$shortcut.Description = "Video Studio"
$shortcut.Save()
Write-Host "Shortcut created: $link"
