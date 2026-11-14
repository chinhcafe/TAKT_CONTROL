# Creates splash.png, the startup screen of the exe. Run once; the PNG is committed.
# ASCII only: Windows PowerShell 5.1 reads a file without BOM as ANSI. Vietnamese letters are built from char codes.
Add-Type -AssemblyName System.Drawing

$title = 'Gi' + [char]0x00E1 + 'm s' + [char]0x00E1 + 't Tact Time'
$subtitle = [char]0x0110 + 'ang kh' + [char]0x1EDF + 'i ' + [char]0x0111 + [char]0x1ED9 + 'ng...'
$out = Join-Path $PSScriptRoot 'splash.png'

$bmp = New-Object System.Drawing.Bitmap 480, 270
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
$g.Clear([System.Drawing.Color]::FromArgb(255, 15, 23, 42))

$accent = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(255, 34, 197, 94))
$g.FillRectangle($accent, 0, 0, 480, 6)

$titleFont = New-Object System.Drawing.Font 'Segoe UI', 26, ([System.Drawing.FontStyle]::Bold)
$subFont = New-Object System.Drawing.Font 'Segoe UI', 11
$white = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::White)
$grey = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(255, 148, 163, 184))

$g.DrawString($title, $titleFont, $white, 30, 96)
$g.DrawString($subtitle, $subFont, $grey, 32, 156)

$bmp.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose()
$bmp.Dispose()
Write-Output "wrote $out"
