$ErrorActionPreference = 'Stop'
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File', "`"$PSCommandPath`"")
    exit
}

$dir = $PSScriptRoot
$svc = 'LanClipboard'
$nssm = Join-Path $dir 'tools\nssm.exe'

try {
    if (-not (Test-Path -LiteralPath $nssm)) { throw "未找到 $nssm" }
    if (-not (Get-Service -Name $svc -ErrorAction SilentlyContinue)) {
        Write-Host '该服务本来就没安装。' -ForegroundColor Yellow
    } else {
        & $nssm stop $svc 2>$null | Out-Null
        Start-Sleep -Milliseconds 800
        & $nssm remove $svc confirm 2>$null | Out-Null
        Start-Sleep -Milliseconds 500
        Write-Host '✔ 已卸载系统服务：局域网剪贴板' -ForegroundColor Green
    }
} catch {
    Write-Host ('卸载失败：' + $_.Exception.Message) -ForegroundColor Red
}

Write-Host ''
Read-Host '按回车键退出'