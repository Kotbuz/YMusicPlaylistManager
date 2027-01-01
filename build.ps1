$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Виртуальное окружение не найдено. Создайте .venv и установите зависимости.'
}
& $python -m PyInstaller --noconfirm 'YMusicPlaylistManager.spec'
if ($LASTEXITCODE -ne 0) { throw 'Сборка PyInstaller завершилась с ошибкой.' }
Write-Host 'Готово: dist\YMusicPlaylistManager\YMusicPlaylistManager.exe'
