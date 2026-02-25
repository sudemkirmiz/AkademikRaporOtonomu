# -*- coding: utf-8 -*-
"""
PyInstaller Runtime Hook: _ctypes DLL Fix
==========================================
This hook runs BEFORE pyi_rth_mplconfig and other runtime hooks.
It ensures that ffi*.dll files bundled alongside the exe are found
by the Windows DLL loader before _ctypes is imported.
"""
import os
import sys

if getattr(sys, 'frozen', False):
    # _MEIPASS is the temporary directory where PyInstaller extracts files
    bundle_dir = sys._MEIPASS

    # Prepend bundle dir to PATH so Windows finds ffi.dll, ffi-7.dll, ffi-8.dll
    current_path = os.environ.get('PATH', '')
    if bundle_dir not in current_path:
        os.environ['PATH'] = bundle_dir + os.pathsep + current_path

    # On Python 3.8+, also use os.add_dll_directory for explicit DLL search
    if hasattr(os, 'add_dll_directory'):
        try:
            os.add_dll_directory(bundle_dir)
        except OSError:
            pass

    # Force-load _ctypes early to validate DLL availability
    try:
        import ctypes
        import _ctypes  # noqa: F401
        
        # Pre-load known Anaconda DLLs into process memory before extensions are imported.
        # This solves "Belirtilen modül bulunamadı" errors.
        preload_dlls = [
            'zlib.dll',
            'libcrypto-3-x64.dll', 
            'libssl-3-x64.dll', 
            'sqlite3.dll', 
            'libexpat.dll'
        ]
        
        for dll_name in preload_dlls:
            try:
                dll_path = os.path.join(bundle_dir, dll_name)
                if os.path.exists(dll_path):
                    ctypes.CDLL(dll_path)
            except Exception as e:
                print(f"[rth_ctypes_fix] WARNING: Failed to preload {dll_name}: {e}")
            
    except ImportError as e:
        import traceback
        print(f"[rth_ctypes_fix] FATAL: Cannot load _ctypes: {e}")
        print(f"[rth_ctypes_fix] PATH = {os.environ.get('PATH', '')}")
        print(f"[rth_ctypes_fix] Bundle dir contents:")
        try:
            for f in sorted(os.listdir(bundle_dir)):
                if 'ffi' in f.lower() or 'ctypes' in f.lower():
                    print(f"  {f}")
        except Exception:
            pass
        traceback.print_exc()
