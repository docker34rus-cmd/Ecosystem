"""Собирает программу в один файл, для которого Python не нужен. Запускать на той системе, для которой нужна сборка."""
import os
import shutil
import subprocess
import sys

sep = ";" if os.name == "nt" else ":"
subprocess.check_call([sys.executable, "-m", "PyInstaller", "--onefile", "--name", "Экосистема", "--noconfirm",
                       "--hidden-import", "avito", "--hidden-import", "extra", "--hidden-import", "access",
                       "--add-data", f"web{sep}web", "--add-data", f"config.example.json{sep}.", "app.py"])
os.makedirs("release", exist_ok=True)
for name in os.listdir("dist"):
    shutil.copy(os.path.join("dist", name), "release")
print("Done: see the release folder")
