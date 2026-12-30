# DMZ Paneli.exe üretir: powershell -File derle.ps1
Set-Location $PSScriptRoot
$g = "$env:TEMP\dmz_derle"
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "DMZ Paneli" --icon "$PSScriptRoot\dmz.ico" --version-file "$PSScriptRoot\surum.txt" `
  --add-data "$PSScriptRoot\arayuz.html;." --add-data "$PSScriptRoot\yukseltmeler.json;." --add-data "$PSScriptRoot\veri.npz;." --add-data "$PSScriptRoot\dmz.ico;." `
  --hidden-import winrt.windows.foundation --hidden-import winrt.windows.foundation.collections --hidden-import winrt.windows.globalization --hidden-import winrt.windows.storage.streams `
  --exclude-module tkinter --exclude-module matplotlib --exclude-module scipy --exclude-module pandas --exclude-module torch --exclude-module onnxruntime --exclude-module PyQt5 --exclude-module PyQt6 --exclude-module PySide6 --exclude-module gtk --exclude-module cv2 --exclude-module IPython --exclude-module pytest `
  --distpath "$PSScriptRoot\cikti" --workpath $g --specpath $g panel.pyw
