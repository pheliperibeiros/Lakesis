# -*- mode: python ; coding: utf-8 -*-
# Spec do PyInstaller para o Lakesis (modo "pasta", ideal para instalador).
# Rode a partir da pasta deste arquivo:  pyinstaller --noconfirm --clean lakesis.spec
import os
from PyInstaller.utils.hooks import collect_data_files

SCRIPT = "cortador_videos.py"      # <- nome do seu script principal

datas = collect_data_files("customtkinter")          # temas/fontes do CustomTkinter
datas += [
    ("vendor/bin/ffmpeg.exe", "bin"),                # o app procura em <recursos>/bin/
    ("vendor/bin/ffprobe.exe", "bin"),
    ("licenses", "licenses"),
]
if os.path.exists("icone.ico"):
    datas += [("icone.ico", ".")]                    # usado por iconbitmap() em runtime

a = Analysis(
    [SCRIPT],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=["numpy", "pandas", "matplotlib", "scipy", "PIL.ImageQt", "unittest", "pydoc"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Lakesis",
    console=False,
    upx=False,                       # UPX aumenta falsos positivos de antivírus
    icon="icone.ico" if os.path.exists("icone.ico") else None,
    version="version_info.txt",      # metadados exibidos em Propriedades > Detalhes
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Lakesis",
)
