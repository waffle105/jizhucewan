$ErrorActionPreference = 'Stop'
$taskRoot = $PSScriptRoot
$taskPython = if (Test-Path -LiteralPath "$taskRoot\.buildenv\Scripts\python.exe") { "$taskRoot\.buildenv\Scripts\python.exe" } else { 'python' }
$taskModel = "$taskRoot\models\routernet_cpu.pt"
if (-not (Test-Path -LiteralPath $taskModel)) {
    $taskPackagedModel = "$taskRoot\软件\Windows\脊柱角度测量\_internal\models\routernet_cpu.pt"
    if (Test-Path -LiteralPath $taskPackagedModel) {
        New-Item -ItemType Directory -Force -Path "$taskRoot\models" | Out-Null
        Copy-Item -LiteralPath $taskPackagedModel -Destination $taskModel
    }
}
if (-not (Test-Path -LiteralPath $taskModel)) { throw 'Local model file not found.' }
& $taskPython -m PyInstaller --noconfirm --onedir --windowed --name '脊柱角度测量' `
    --distpath "$taskRoot\软件\Windows" --workpath "$taskRoot\.packaging" --specpath "$taskRoot" `
    --paths "$taskRoot\src\vendor\routernet" --add-data "$taskModel;models" `
    --add-data "$taskRoot\src\vendor\routernet;vendor\routernet" `
    --hidden-import spineNet --hidden-import decoder --hidden-import resnet `
    --hidden-import precise_pool_cpu --hidden-import self_test `
    --exclude-module scipy --exclude-module pandas --exclude-module matplotlib --exclude-module IPython `
    --exclude-module pytest --exclude-module notebook --exclude-module imageio --exclude-module imageio_ffmpeg `
    --exclude-module av --exclude-module cryptography --exclude-module lxml --exclude-module win32com `
    "$taskRoot\src\app.py"
