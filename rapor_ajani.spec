# -*- mode: python ; coding: utf-8 -*-
"""
rapor_ajani.spec — PyInstaller build specification
===================================================
Fixes the '_ctypes DLL load failed' crash by:
  1. Explicitly bundling _ctypes.pyd + ffi*.dll from Anaconda paths
  2. Using a custom runtime hook (rth_ctypes_fix.py) to patch PATH
  3. Excluding _ctypes/ffi DLLs from UPX compression
  4. Collecting all matplotlib data & submodules
"""
import os
import sys
import glob
from PyInstaller.utils.hooks import (
    copy_metadata,
    collect_data_files,
    collect_submodules,
    collect_dynamic_libs,
)

ROOT = os.path.abspath('.')

# ─────────────────────────────────────────────────────────────
# Dynamic path detection (Anaconda / venv aware)
# ─────────────────────────────────────────────────────────────
base_python = sys.base_prefix   # Ana Python (Anaconda) dizini
venv_python = sys.prefix        # venv dizini (eğer aktifse)

print(f"[SPEC] Base Python : {base_python}")
print(f"[SPEC] Venv Python : {venv_python}")

# ─────────────────────────────────────────────────────────────
# 1. DATA FILES
# ─────────────────────────────────────────────────────────────
datas = [
    (os.path.join(ROOT, 'frontend'), 'frontend'),
    (os.path.join(ROOT, 'backend'),  'backend'),
]

# Metadata required at runtime
datas += copy_metadata('streamlit')
datas += copy_metadata('pydantic')
datas += copy_metadata('fastapi')

# Full data directories
datas += collect_data_files('streamlit')
datas += collect_data_files('matplotlib')
datas += collect_data_files('pydantic')

# ─────────────────────────────────────────────────────────────
# 2. BINARIES  (the heart of the _ctypes fix)
# ─────────────────────────────────────────────────────────────
binaries = []

def _add_if_exists(path, dest='.'):
    """Safely add a (source, dest) pair if source exists."""
    if os.path.isfile(path):
        binaries.append((path, dest))
        print(f"[SPEC] + binary: {path}")

# --- 2a. _ctypes.pyd from DLLs/ ---
for search_root in [base_python, venv_python]:
    dlls_dir = os.path.join(search_root, 'DLLs')
    if os.path.isdir(dlls_dir):
        _add_if_exists(os.path.join(dlls_dir, '_ctypes.pyd'))
        # Also grab any other essential .pyd files
        for pyd in glob.glob(os.path.join(dlls_dir, '*.pyd')):
            _add_if_exists(pyd)
        for dll in glob.glob(os.path.join(dlls_dir, '*.dll')):
            _add_if_exists(dll)

# --- 2b. ffi*.dll from Library/bin/ (Anaconda layout) ---
for search_root in [base_python, venv_python]:
    lib_bin = os.path.join(search_root, 'Library', 'bin')
    if os.path.isdir(lib_bin):
        # Match ffi.dll, ffi-7.dll, ffi-8.dll, libffi*.dll
        for pattern in ['ffi*.dll', 'libffi*.dll']:
            for dll in glob.glob(os.path.join(lib_bin, pattern)):
                _add_if_exists(dll)
        # Also include OpenSSL DLLs, sqlite3, and expat
        for pattern in ['libcrypto*.dll', 'libssl*.dll', 'sqlite3.dll', 'libexpat.dll']:
            for dll in glob.glob(os.path.join(lib_bin, pattern)):
                _add_if_exists(dll)

# --- 2c. Collect matplotlib's compiled extensions ---
binaries += collect_dynamic_libs('matplotlib')

# ─────────────────────────────────────────────────────────────
# 3. HIDDEN IMPORTS
# ─────────────────────────────────────────────────────────────
hiddenimports = [
    # ctypes core
    'ctypes',
    'ctypes.util',
    '_ctypes',

    # sqlite
    'sqlite3',

    # matplotlib
    'matplotlib',
    'matplotlib.backends.backend_agg',
    'matplotlib.figure',
    'matplotlib.pyplot',

    # uvicorn
    'uvicorn',
    'uvicorn.logging',
    'uvicorn.loops',
    'uvicorn.loops.auto',
    'uvicorn.protocols',
    'uvicorn.protocols.http',
    'uvicorn.protocols.http.auto',
    'uvicorn.protocols.http.h11_impl',
    'uvicorn.protocols.websockets',
    'uvicorn.protocols.websockets.auto',
    'uvicorn.lifespan',
    'uvicorn.lifespan.on',
    'uvicorn.lifespan.off',

    # web stack
    'fastapi',
    'pydantic',
    'starlette',
    'httpx',

    # document processing
    'docx',
    'pypdf',

    # streamlit
    'streamlit',
    'streamlit.web.bootstrap',
    'streamlit.web.cli',
    'streamlit.config',
    'streamlit.runtime.scriptrunner.magic_funcs',

    # database
    'chromadb',

    # project modules
    'backend',
    'backend.main',
    'backend.agent_service',
    'backend.agent_workflow',
    'backend.docx_builder',
    'backend.templates',
    'backend.rag_service',
]

# Collect ALL submodules for complex packages
hiddenimports += collect_submodules('streamlit')
hiddenimports += collect_submodules('matplotlib')
hiddenimports += collect_submodules('pydantic')
hiddenimports += collect_submodules('starlette')
hiddenimports += collect_submodules('uvicorn')

# Deduplicate
hiddenimports = list(set(hiddenimports))

# ─────────────────────────────────────────────────────────────
# 4. UPX EXCLUSION LIST
#    These native DLLs/PYDs MUST NOT be compressed by UPX.
# ─────────────────────────────────────────────────────────────
upx_exclude = [
    '_ctypes.pyd',
    '_ctypes_test.pyd',
    '_sqlite3.pyd',
    'sqlite3.dll',
    'libexpat.dll',
    'ffi.dll',
    'ffi-7.dll',
    'ffi-8.dll',
    'libffi.dll',
    'libffi-7.dll',
    'libffi-8.dll',
    'libcrypto-3-x64.dll',
    'libcrypto-3.dll',
    'libssl-3-x64.dll',
    'libssl-3.dll',
    'python312.dll',
    'vcruntime140.dll',
    'vcruntime140_1.dll',
    'ucrtbase.dll',
]

# ─────────────────────────────────────────────────────────────
# 5. ANALYSIS
# ─────────────────────────────────────────────────────────────
a = Analysis(
    ['launcher.py'],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[os.path.join(ROOT, 'rth_ctypes_fix.py')],
    excludes=[
        'tkinter',
        '_tkinter',
        'test',
    ],
    noarchive=False,
)

# ─────────────────────────────────────────────────────────────
# 6. BUILD
# ─────────────────────────────────────────────────────────────
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='RaporAjani',
    debug=False,                      # Hata ayıklama için açık (üretimde False yap)
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=upx_exclude,         # Kritik DLL'leri UPX'ten koru
    console=False,                    # Hata ayıklama için açık (üretimde False yap)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=upx_exclude,         # COLLECT seviyesinde de UPX'ten koru
    name='RaporAjani',
)
