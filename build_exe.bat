@echo off
pyinstaller --noconfirm --onefile --windowed ^
  --name "NexGen_CAD_Mapper" ^
  --add-data "assets;assets" ^
  --collect-all ezdxf ^
  --collect-all pdfplumber ^
  --collect-all pypdfium2 ^
  --collect-all reportlab ^
  --collect-all arabic_reshaper ^
  --collect-all bidi ^
  main.py
echo Build finished. Copy dist\NexGen_CAD_Mapper.exe next to NexGen_Smart_Suite.exe
pause
