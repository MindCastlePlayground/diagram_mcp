#!/usr/bin/env bash
# diagram_mcp 安装：Node 依赖、Playwright Chromium、固定版本 PlantUML jar（含 SHA256 校验）。
# 用法: bash setup.sh

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

JAR_VERSION="1.2026.9"
JAR_SHA256="aa4a1d06f8911c4b842beff4828dd955be431692b631a312d04c0e9fab9581de"
JAR_URL="https://github.com/plantuml/plantuml/releases/download/v${JAR_VERSION}/plantuml-${JAR_VERSION}.jar"
JAR_PATH="$ROOT/vendor/plantuml.jar"
JAR_TMP="$ROOT/vendor/plantuml.jar.tmp"

need() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "缺少 $1。$2" >&2
    exit 1
  fi
}

verify_sha256() {
  local file="$1"
  local expected="$2"
  local actual=""
  if command -v sha256sum >/dev/null 2>&1; then
    actual="$(sha256sum "$file" | awk '{print $1}')"
  elif command -v shasum >/dev/null 2>&1; then
    actual="$(shasum -a 256 "$file" | awk '{print $1}')"
  else
    actual="$(python3 - "$file" <<'PY'
import hashlib, sys
h = hashlib.sha256()
with open(sys.argv[1], "rb") as f:
    for chunk in iter(lambda: f.read(65536), b""):
        h.update(chunk)
print(h.hexdigest())
PY
)"
  fi
  [[ "$actual" == "$expected" ]]
}

need node "请安装 Node.js 20+。"
need java "请安装 JRE 17+。PlantUML 不需要 Graphviz，序列图和类图由 jar 直接渲染。"
need npm "请安装 npm。"

echo "[1/3] 安装 mermaid、playwright、roughjs、jsdom"
npm install --no-audit --no-fund

echo "[2/3] 安装 Playwright Chromium"
npx playwright install chromium

echo "[3/3] 准备 PlantUML ${JAR_VERSION}"
mkdir -p "$ROOT/vendor"
if [[ -f "$JAR_PATH" ]] && verify_sha256 "$JAR_PATH" "$JAR_SHA256"; then
  echo "PlantUML jar 校验通过，跳过下载。"
else
  rm -f "$JAR_TMP"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL -o "$JAR_TMP" "$JAR_URL"
  else
    python3 - "$JAR_URL" "$JAR_TMP" <<'PY'
import sys
import urllib.request
urllib.request.urlretrieve(sys.argv[1], sys.argv[2])
PY
  fi
  if ! verify_sha256 "$JAR_TMP" "$JAR_SHA256"; then
    rm -f "$JAR_TMP"
    echo "PlantUML jar SHA256 校验失败，已清理临时文件。" >&2
    exit 1
  fi
  mv -f "$JAR_TMP" "$JAR_PATH"
fi

python3 - <<'PY'
from diagram_mcp.constants import Meta
print(f"[OK] {Meta.name} v{Meta.version}")
PY

echo
echo "安装完成。在本目录启动："
echo "  python3 -m diagram_mcp"
echo "MCP 客户端示例见 README.md。"
