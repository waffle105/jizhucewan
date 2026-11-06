#!/bin/bash
set -euo pipefail

if [[ "$(uname -s)" != Darwin ]]; then
  echo '本脚本需要在 macOS 上运行。' >&2
  exit 1
fi
ROOT="$(cd "$(dirname "$0")" && pwd -P)"
APP_NAME='朱智杰教练专属脊柱侧弯测量工具'
ARCH="$(uname -m)"
case "$ARCH" in
  arm64) TORCH_VERSION='2.5.1' ;;
  x86_64) TORCH_VERSION='2.2.2' ;;
  *) echo "不支持的架构：$ARCH" >&2; exit 1 ;;
esac
if ! command -v python3.11 >/dev/null 2>&1; then
  echo '需要安装 macOS 版 Python 3.11，并确保 python3.11 命令可用。' >&2
  exit 1
fi
if ! python3.11 -c 'import tkinter' 2>/dev/null; then
  echo 'Python 缺少 Tkinter，请安装包含 Tkinter 的 macOS Python 3.11。' >&2
  exit 1
fi
PYTHON_ARCH="$(python3.11 -c 'import platform; print(platform.machine())')"
if [[ "$PYTHON_ARCH" != "$ARCH" ]]; then
  echo "Python 架构 $PYTHON_ARCH 与系统架构 $ARCH 不同，请安装匹配版本的 Python。" >&2
  exit 1
fi
if [[ ! -f "$ROOT/models/routernet_cpu.pt" ]]; then
  echo '缺少本地模型文件 models/routernet_cpu.pt。' >&2
  exit 1
fi

# A unique directory avoids overwriting any existing deliverable.
WORK="$(mktemp -d "${TMPDIR:-/tmp}/cobb-mac-build.XXXXXXXX")"
echo "构建临时目录：$WORK"
python3.11 -m venv "$WORK/venv"
PY="$WORK/venv/bin/python"
"$PY" -m pip install --upgrade pip
# Pin setuptools to a version compatible with PyInstaller 6.12's pkg_resources hook.
"$PY" -m pip install 'setuptools==69.5.1'
"$PY" -m pip install "torch==$TORCH_VERSION" 'numpy==1.26.4' 'opencv-python-headless==4.10.0.84' \
  'Pillow==11.1.0' 'einops==0.8.2' 'pydicom==3.0.2' 'pyinstaller==6.12.0'

# Validate the model and geometry before creating any installable image.
"$PY" "$ROOT/src/self_test.py" "$WORK/source-self-test.json"
"$PY" -m PyInstaller --noconfirm --onedir --windowed --name "$APP_NAME" \
  --osx-bundle-identifier 'local.zhizhijie.scoliosis' \
  --distpath "$WORK/dist" --workpath "$WORK/build" --specpath "$WORK" \
  --paths "$ROOT/src/vendor/routernet" \
  --add-data "$ROOT/models/routernet_cpu.pt:models" \
  --add-data "$ROOT/src/vendor/routernet:vendor/routernet" \
  --hidden-import spineNet --hidden-import decoder --hidden-import resnet \
  --hidden-import precise_pool_cpu --hidden-import self_test \
  --exclude-module scipy --exclude-module pandas --exclude-module matplotlib \
  --exclude-module IPython --exclude-module pytest --exclude-module notebook \
  "$ROOT/src/app.py"

APP="$WORK/dist/$APP_NAME.app"
[[ -d "$APP" ]] || { echo '未生成 .app，停止打包。' >&2; exit 1; }
"$APP/Contents/MacOS/$APP_NAME" --self-test "$WORK/app-self-test.json"
"$PY" -c 'import json,sys; assert json.load(open(sys.argv[1]))["passed"]' "$WORK/app-self-test.json"

mkdir "$WORK/dmg_contents"
ditto "$APP" "$WORK/dmg_contents/$APP_NAME.app"
ln -s /Applications "$WORK/dmg_contents/Applications"
OUTPUT="$ROOT/../软件/macOS"
mkdir -p "$OUTPUT"
STAMP="$(date '+%Y%m%d-%H%M%S')"
DMG="$OUTPUT/${APP_NAME}_${ARCH}_${STAMP}.dmg"
hdiutil create -srcfolder "$WORK/dmg_contents" -volname "$APP_NAME" -format UDZO "$DMG"
hdiutil verify "$DMG"
cp "$WORK/app-self-test.json" "$OUTPUT/构建自检_${ARCH}_${STAMP}.json"
echo "构建完成：$DMG"
echo "构建临时目录仍保留在：$WORK"
