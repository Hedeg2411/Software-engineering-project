# PyInstaller spec for MaleMail (one-folder build, windowed). Build: pyinstaller --noconfirm malemail.spec
# Note: config/ (credentials.json, microsoft_client.json) is NOT bundled - see README.

a = Analysis(
    ["malemail/__main__.py"],
    pathex=["."],
    datas=[("malemail/resources", "malemail/resources")],
    hiddenimports=["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtSvg"],
    excludes=["tkinter", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MaleMail",
    icon="malemail/resources/logo.ico",
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="MaleMail")
