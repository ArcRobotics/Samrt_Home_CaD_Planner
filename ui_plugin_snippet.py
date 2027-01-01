"""Drop-in plugin launcher snippet for NexGen main application (ui.py).

Uses subprocess.Popen so PyQt6 runs cleanly alongside CustomTkinter without event-loop conflicts,
automatically launching the compiled companion executable (NexGen_CAD_Mapper.exe) when frozen,
or falling back to Python script execution during development.
"""
import os
import sys
import subprocess


def launch_cad_mapper_plugin(theme_mode: str = "dark") -> None:
    """Call this from a button/menu item in ui.py."""
    if getattr(sys, "frozen", False):
        app_dir = os.path.dirname(sys.executable)
        exe_path = os.path.join(app_dir, "NexGen_CAD_Mapper.exe")
        if os.path.isfile(exe_path):
            subprocess.Popen([exe_path, "--theme", theme_mode], cwd=app_dir)
            return
        raise FileNotFoundError(f"Companion plugin not found: {exe_path}")

    # Development mode (running from Python source)
    app_dir = os.path.dirname(os.path.abspath(__file__))
    script_path = os.path.join(app_dir, "nexgen_cad_mapper", "main.py")
    subprocess.Popen([sys.executable, script_path, "--theme", theme_mode], cwd=app_dir)
