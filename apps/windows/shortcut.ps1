# The desktop icon. WScript.Shell cannot write names outside the Windows code page (a user called
# "Tuấn" on an English Windows), so it gets short 8.3 paths, and the finished file is moved.
$fso = New-Object -ComObject Scripting.FileSystemObject
$desktop = if ($env:VIENEU_DESKTOP) { $env:VIENEU_DESKTOP } else { [Environment]::GetFolderPath('Desktop') }
$file = Join-Path $env:VIENEU_APPDIR 'icon.lnk'
$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $fso.GetFolder($env:VIENEU_APPDIR).ShortPath 'icon.lnk'))
$s.TargetPath = $fso.GetFile($env:TARGET).ShortPath
$s.IconLocation = $fso.GetFile($env:ICON).ShortPath
$s.WorkingDirectory = $fso.GetFolder((Get-Location).Path).ShortPath
$s.WindowStyle = 7
$s.Save()
Move-Item -LiteralPath $file -Destination (Join-Path $desktop 'TuanKiet x VieNeu.lnk') -Force
