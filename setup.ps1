# diagram_mcp 安装：Node 依赖、Playwright Chromium、固定版本 PlantUML jar（含 SHA256 校验）。
# 用法: powershell -ExecutionPolicy Bypass -File .\setup.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

function Need($Name, $Hint) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "缺少 $Name。$Hint"
    }
}

function Test-Sha256($Path, $Expected) {
    if (-not (Test-Path $Path)) {
        return $false
    }
    $Actual = (Get-FileHash -Path $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    return $Actual -eq $Expected.ToLowerInvariant()
}

Need "node" "请安装 Node.js 20+。"
Need "java" "请安装 JRE 17+。"
Need "npm" "请安装 npm。"

Write-Host "[1/3] 安装 mermaid、playwright、roughjs、jsdom"
npm install --no-audit --no-fund

Write-Host "[2/3] 安装 Playwright Chromium"
npx playwright install chromium

$JarVersion = "1.2026.9"
$JarSha256 = "aa4a1d06f8911c4b842beff4828dd955be431692b631a312d04c0e9fab9581de"
$JarUrl = "https://github.com/plantuml/plantuml/releases/download/v$JarVersion/plantuml-$JarVersion.jar"
$VendorDir = Join-Path $Root "vendor"
$JarPath = Join-Path $VendorDir "plantuml.jar"
$JarTmp = Join-Path $VendorDir "plantuml.jar.tmp"
New-Item -ItemType Directory -Force -Path $VendorDir | Out-Null

if (Test-Sha256 $JarPath $JarSha256) {
    Write-Host "[3/3] PlantUML jar 已存在且 SHA256 校验通过"
} else {
    Write-Host "[3/3] 下载 PlantUML $JarVersion"
    if (Test-Path $JarTmp) { Remove-Item -Force $JarTmp }
    Invoke-WebRequest -Uri $JarUrl -OutFile $JarTmp
    if (-not (Test-Sha256 $JarTmp $JarSha256)) {
        Remove-Item -Force $JarTmp
        throw "PlantUML jar SHA256 校验失败，已清理临时文件。"
    }
    Move-Item -Force $JarTmp $JarPath
}

Write-Host "安装完成。在本目录启动: python -m diagram_mcp"
