# The window of the Windows app: shows the installation, then opens the page and turns the app off.
# The work itself is done by "TuanKiet x VieNeu.bat" (VIENEU_WORKER=1), whose output is read here.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

$root = Split-Path (Split-Path $PSScriptRoot)
$dir = $env:VIENEU_APPDIR
$log = Join-Path $dir 'nhat-ky.txt'

[xml]$xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="TuanKiet x VieNeu" Width="480" SizeToContent="Height" ResizeMode="CanMinimize" WindowStartupLocation="CenterScreen"
        Background="White" FontFamily="Segoe UI" FontSize="15" Foreground="#1c2f38">
  <Window.Resources>
    <Style TargetType="Button">
      <Setter Property="Padding" Value="20,10"/><Setter Property="FontWeight" Value="SemiBold"/><Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Background" Value="White"/><Setter Property="Foreground" Value="#155f3d"/><Setter Property="Margin" Value="0,0,12,0"/>
      <Setter Property="Template"><Setter.Value><ControlTemplate TargetType="Button">
        <Border x:Name="b" Background="{TemplateBinding Background}" BorderBrush="#1d7a50" BorderThickness="1.5" CornerRadius="9" Padding="{TemplateBinding Padding}">
          <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/></Border>
        <ControlTemplate.Triggers><Trigger Property="IsMouseOver" Value="True"><Setter TargetName="b" Property="Opacity" Value="0.85"/></Trigger>
          <Trigger Property="IsKeyboardFocused" Value="True"><Setter TargetName="b" Property="BorderBrush" Value="#d9466b"/></Trigger></ControlTemplate.Triggers>
      </ControlTemplate></Setter.Value></Setter>
    </Style>
  </Window.Resources>
  <StackPanel Margin="32,28,32,30">
    <TextBlock x:Name="Head" FontSize="22" FontWeight="SemiBold" TextWrapping="Wrap"/>
    <TextBlock x:Name="Number" FontSize="54" FontWeight="SemiBold" Foreground="#1d7a50" Margin="0,6,0,4"/>
    <ProgressBar x:Name="Bar" Height="10" Maximum="100" Foreground="#1d7a50" Background="#e9eff1" BorderThickness="0" Margin="0,8,0,0"/>
    <StackPanel x:Name="Steps" Margin="0,18,0,0"/>
    <TextBlock x:Name="Note" Foreground="#52666f" TextWrapping="Wrap" Margin="0,16,0,0" LineHeight="22"/>
    <StackPanel x:Name="Buttons" Orientation="Horizontal" Margin="0,20,0,0" Visibility="Collapsed">
      <Button x:Name="Main" Background="#1d7a50" Foreground="White"/><Button x:Name="Other"/>
    </StackPanel>
  </StackPanel>
</Window>
'@
$win = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader $xaml))
foreach ($n in 'Head', 'Number', 'Bar', 'Steps', 'Note', 'Buttons', 'Main', 'Other') { Set-Variable $n $win.FindName($n) }
$icon = Join-Path $root 'apps\studio_web\icon.ico'
if (Test-Path $icon) { $win.Icon = [Windows.Media.Imaging.BitmapFrame]::Create([Uri]$icon) }

$names = 'Tải công cụ cài đặt', 'Tải Python', 'Tải thư viện', 'Tải giọng đọc', 'Mở app'
$rows = foreach ($n in $names) { $t = New-Object Windows.Controls.TextBlock; $t.Text = $n; $t.Margin = '0,3'; [void]$Steps.Children.Add($t); $t }
$s = @{ Step = -1; Url = ''; Work = $null; State = 'start'; Shown = 0.0; Error = '' }

function Draw([int]$step, [double]$percent) {
    $s.Step = [Math]::Max($s.Step, $step)
    $s.Shown = [Math]::Max($s.Shown, $percent)        # never goes back
    $Number.Text = "$([int]$s.Shown)%"; $Bar.Value = $s.Shown
    for ($i = 0; $i -lt $rows.Count; $i++) {
        $rows[$i].FontWeight = if ($i -eq $s.Step) { 'SemiBold' } else { 'Normal' }
        $rows[$i].Foreground = if ($i -lt $s.Step) { '#1d7a50' } elseif ($i -eq $s.Step) { '#1c2f38' } else { '#8a9ba2' }
        $rows[$i].Text = $(if ($i -lt $s.Step) { [string][char]0x2713 + '  ' } else { '    ' }) + $names[$i]
    }
}
function Show-Installing([bool]$on) {
    foreach ($e in $Number, $Steps) { $e.Visibility = if ($on) { 'Visible' } else { 'Collapsed' } }
    $Bar.IsIndeterminate = -not $on
}
function Read-Log {
    if (-not (Test-Path $log)) { return '' }
    $f = [IO.File]::Open($log, 'Open', 'Read', 'ReadWrite, Delete')
    try { (New-Object IO.StreamReader($f, [Text.Encoding]::UTF8)).ReadToEnd() } finally { $f.Close() }
}
function Get-Status {
    try {
        $r = [Net.WebRequest]::Create("$($s.Url.Replace('localhost', '127.0.0.1'))/api/status"); $r.Timeout = 900; $r.Proxy = $null
        $a = $r.GetResponse()
        try { (New-Object IO.StreamReader($a.GetResponseStream())).ReadToEnd() | ConvertFrom-Json } finally { $a.Close() }
    } catch { $null }
}
function Stop-Work {
    if ($s.Work -and -not $s.Work.HasExited) {
        $k = New-Object Diagnostics.ProcessStartInfo 'taskkill.exe', "/T /F /PID $($s.Work.Id)"
        $k.CreateNoWindow = $true; $k.UseShellExecute = $false
        [Diagnostics.Process]::Start($k).WaitForExit(5000) | Out-Null
    }
}
function Start-Work {
    $s.Step = -1; $s.Shown = 0.0; $s.Url = ''; $s.State = 'start'
    $Buttons.Visibility = 'Collapsed'; $Bar.Visibility = 'Visible'
    $Head.Text = 'Đang mở app'; $Note.Text = 'Chờ vài giây.'
    Show-Installing $false
    Remove-Item $log -ErrorAction SilentlyContinue
    $p = New-Object Diagnostics.ProcessStartInfo 'cmd.exe', "/d /c `"`"$root\TuanKiet x VieNeu.bat`" > `"$log`" 2>&1`""
    $p.UseShellExecute = $false; $p.CreateNoWindow = $true; $p.WorkingDirectory = $root
    $p.EnvironmentVariables['VIENEU_WORKER'] = '1'
    $p.EnvironmentVariables['VIENEU_NO_BROWSER'] = '1'       # this window opens the page once it is ready
    $p.EnvironmentVariables['VIENEU_PARENT_PID'] = "$PID"
    $s.Work = [Diagnostics.Process]::Start($p)
}
function Open-Page { if (-not $env:VIENEU_NO_BROWSER) { Start-Process $s.Url } }
function Show-Running {
    $s.State = 'running'
    Show-Installing $false; $Bar.Visibility = 'Collapsed'; $Bar.IsIndeterminate = $false
    $Head.Text = 'App đang chạy'
    $Note.Text = 'Dùng app trong trang web vừa mở. Cứ thu nhỏ cửa sổ này, đóng cửa sổ là tắt app.'
    $Main.Content = 'Mở trang web'; $Other.Content = 'Tắt app'; $Buttons.Visibility = 'Visible'
}
function Show-Failed {
    $s.State = 'failed'
    $Number.Visibility = 'Collapsed'; $Bar.Visibility = 'Collapsed'; $Bar.IsIndeterminate = $false
    $Head.Text = if ($s.Url) { 'App đã dừng' } else { 'Chưa cài xong' }
    $Note.Text = if ($s.Url) { 'Bấm Thử lại để mở lại app. Nếu vẫn bị, bấm Chép lỗi rồi gửi cho người hướng dẫn.' }
                 else { 'Hãy kiểm tra mạng rồi bấm Thử lại, app sẽ cài tiếp phần còn thiếu. Nếu vẫn bị, bấm Chép lỗi rồi gửi cho người hướng dẫn.' }
    $Main.Content = 'Thử lại'; $Other.Content = 'Chép lỗi'; $Buttons.Visibility = 'Visible'
}
$Main.Add_Click({ if ($s.State -eq 'running') { Open-Page } else { Stop-Work; Start-Work } })
$Other.Add_Click({
    if ($s.State -eq 'running') { $win.Close() }
    else { [Windows.Clipboard]::SetText((Read-Log) + $s.Error); $Other.Content = 'Đã chép' }
})

function Update-Window {
    if ($s.State -in 'running', 'failed') {
        if ($s.State -eq 'running' -and $s.Work.HasExited) { Show-Failed }
        return
    }
    $text = Read-Log
    if ($text -match 'http://localhost:\d+') { $s.Url = $Matches[0] }
    if ($text -match 'đang chạy sẵn' -and $s.Work.HasExited) { Open-Page; $s.State = 'failed'; $win.Close(); return }
    if ($s.Work.HasExited) { return Show-Failed }
    if ($text -match '\[\d/3\]') {
        if ($s.State -ne 'install') {
            $s.State = 'install'; $Head.Text = 'Đang cài app'; Show-Installing $true
            $Note.Text = 'Chỉ cài một lần, khoảng 750 MB. Máy cần có mạng. Nếu lỡ đóng cửa sổ, mở lại là app cài tiếp.'
        }
        if ($s.Url) { }
        elseif ($text -match '\[3/3\]') { Draw 2 ([Math]::Min(19.0, $s.Shown + 0.15)) }
        elseif ($text -match '\[2/3\]') { Draw 1 ([Math]::Min(9.0, $s.Shown + 0.3)) }
        else { Draw 0 ([Math]::Min(4.0, $s.Shown + 0.3)) }
    }
    if (-not $s.Url) { return }
    $st = Get-Status
    if (-not $st) { return }
    if ($st.state -eq 'ready') { Show-Running; Open-Page }
    elseif ($st.state -eq 'error') { Stop-Work; $s.Url = ''; Show-Failed }
    elseif ($st.first_run) {
        if ($s.State -ne 'install') { $s.State = 'install'; $Head.Text = 'Đang tải giọng đọc'; Show-Installing $true; $Note.Text = 'Chỉ tải một lần. Máy cần có mạng.' }
        if ($st.progress -ge 99) { Draw 4 97 } else { Draw 3 (20 + 0.75 * $st.progress) }
    }
}
$timer = New-Object Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromMilliseconds(400)
$timer.Add_Tick({ try { Update-Window } catch { $s.Error = "$_ $($_.InvocationInfo.PositionMessage)" } })
$win.Add_ContentRendered({ Set-Content (Join-Path $dir 'window-open') $PID; $win.Activate() | Out-Null })
$win.Add_Closed({ $timer.Stop(); Stop-Work })

# Opened again while the first window is still there: show the page, or bring that window forward.
$first = $false
$id = [BitConverter]::ToString([Security.Cryptography.MD5]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($dir.ToLower())))
$only = New-Object Threading.Mutex($true, "TuanKietVieNeu-$id", [ref]$first)
if (-not $first) {
    Set-Content (Join-Path $dir 'window-open') $PID
    if ((Read-Log) -match 'http://localhost:\d+') { $s.Url = $Matches[0] }
    if ($s.Url -and (Get-Status)) { Open-Page }
    else { try { [void](New-Object -ComObject WScript.Shell).AppActivate('TuanKiet x VieNeu') } catch { } }
    exit
}
Start-Work
$timer.Start()
$win.ShowDialog() | Out-Null
