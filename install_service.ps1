$ErrorActionPreference = 'Stop'
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File', "`"$PSCommandPath`"")
    exit
}

$dir = $PSScriptRoot
$svc = 'LanClipboard'
$nssm = Join-Path $dir 'tools\nssm.exe'
$script = Join-Path $dir 'clipboard.py'
$work = 'C:\LanClipboard'   # ASCII 工作目录（junction 指向脚本目录），避免中文路径引发服务 7024 错误
$port = 8770

try {
    $python = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python314\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
        if ($cmd) { $python = $cmd.Source } else { throw '未找到 python.exe，请确认已安装 Python 3.8+。' }
    }
    if (-not (Test-Path -LiteralPath $nssm)) { throw "未找到 $nssm（请下载 nssm.exe 放进 tools 目录，见 README）" }
    if (-not (Test-Path -LiteralPath $script)) { throw "未找到 $script" }

    # 工作目录用 ASCII 路径的 junction 指向脚本目录
    if (Test-Path -LiteralPath $work) {
        $item = Get-Item -LiteralPath $work -Force
        if ($item.LinkType -notin @('Junction','SymbolicLink')) {
            throw "$work 已存在且不是链接目录，请先改名或删除后重试。"
        }
    } else {
        & cmd /c mklink /J "$work" "$dir" | Out-Null
    }

    # 已存在则先移除
    if (Get-Service -Name $svc -ErrorAction SilentlyContinue) {
        & $nssm stop $svc 2>$null | Out-Null
        Start-Sleep -Milliseconds 800
        & $nssm remove $svc confirm 2>$null | Out-Null
        Start-Sleep -Milliseconds 800
    }

    # 结束手动启动的同名进程，避免端口占用
    Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
        Where-Object { $_.CommandLine -match 'clipboard\.py' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 600

    New-Item -ItemType Directory -Force -Path (Join-Path $work 'logs') | Out-Null

    & $nssm install $svc $python 'clipboard.py --no-browser' | Out-Null
    & $nssm set $svc AppDirectory $work | Out-Null
    & $nssm set $svc DisplayName '局域网剪贴板' | Out-Null
    & $nssm set $svc Description '局域网剪贴板：手机与电脑互传文字、图片和任意文件' | Out-Null
    & $nssm set $svc Start SERVICE_AUTO_START | Out-Null
    & $nssm set $svc AppStdout (Join-Path $work 'logs\server.log') | Out-Null
    & $nssm set $svc AppStderr (Join-Path $work 'logs\server.log') | Out-Null
    & $nssm set $svc AppStdoutCreationDisposition 4 | Out-Null
    & $nssm set $svc AppStderrCreationDisposition 4 | Out-Null
    & $nssm start $svc | Out-Null

    # 放行防火墙端口
    if (-not (Get-NetFirewallRule -DisplayName '局域网剪贴板' -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName '局域网剪贴板' -Direction Inbound -Protocol TCP -LocalPort $port -Action Allow | Out-Null
    }

    $ok = $false
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $r = Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/list" -UseBasicParsing -TimeoutSec 2
            if ($r.StatusCode -eq 200) { $ok = $true; break }
        } catch {}
    }

    Write-Host ''
    if ($ok) {
        Write-Host '✔ 已安装并启动系统服务：局域网剪贴板（开机自动启动）' -ForegroundColor Green
        Write-Host "  本机访问：http://127.0.0.1:$port/"
        $ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1).IPAddress
        Write-Host "  手机/平板访问：http://${ip}:$port/"
    } else {
        Write-Host '服务已注册，但暂时没有响应，请查看 C:\LanClipboard\logs\server.log' -ForegroundColor Yellow
    }
} catch {
    Write-Host ('安装失败：' + $_.Exception.Message) -ForegroundColor Red
}

Write-Host ''
Read-Host '按回车键退出'