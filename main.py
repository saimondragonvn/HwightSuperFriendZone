# -*- coding: utf-8 -*-
"""
=============================================================================
MULTI-BOT LAUNCHER TRÊN PTERODACTYL (KATABUMP)
Khởi chạy song song nhiều Discord Bot và tự động hồi sinh nếu có bot bị crash.
=============================================================================
"""
import sys
import time
import os
import subprocess

print("=" * 65)
print("🚀 ĐANG KHỞI CHẠY HỆ THỐNG DISCORD BOT TRÊN KATABUMP HOST")
print("=" * 65)

# Tự động phát hiện môi trường Python tối ưu (ưu tiên .venv nếu có)
py_exe = sys.executable
if sys.platform.startswith("win") and os.path.exists(os.path.join(".venv", "Scripts", "python.exe")):
    py_exe = os.path.abspath(os.path.join(".venv", "Scripts", "python.exe"))
elif os.path.exists(os.path.join(".venv", "bin", "python")):
    py_exe = os.path.abspath(os.path.join(".venv", "bin", "python"))

print(f"🐍 Python Executable: {py_exe}")

# Danh sách các bot cần chạy:
BOT_SCRIPTS = [
    {"name": "BOT STORE CHÍNH", "file": "bot.py"},
]

# Tự động phát hiện bot thứ 2 nếu có file bot2.py hoặc bot_2.py
if os.path.exists("bot2.py"):
    BOT_SCRIPTS.append({"name": "BOT THỨ 2", "file": "bot2.py"})
elif os.path.exists("bot_2.py"):
    BOT_SCRIPTS.append({"name": "BOT THỨ 2", "file": "bot_2.py"})

processes = []

for item in BOT_SCRIPTS:
    print(f"▶️ [LAUNCHER] Đang kích hoạt: {item['name']} ({item['file']})...")
    p = subprocess.Popen([py_exe, item["file"]])
    processes.append((item, p))
    time.sleep(2)

print("\n" + "=" * 65)
print(f"✅ ĐÃ KHỞI CHẠY THÀNH CÔNG {len(processes)} BOT!")
print("Launcher đang duy trì tiến trình để host không bị tắt...")
print("=" * 65 + "\n")

try:
    while True:
        for idx, (item, p) in enumerate(processes):
            poll = p.poll()
            if poll is not None:
                print(f"⚠️ [CẢNH BÁO] {item['name']} đã dừng (Mã thoát: {poll}). Đang tự khởi động lại sau 5 giây...")
                time.sleep(5)
                new_p = subprocess.Popen([py_exe, item["file"]])
                processes[idx] = (item, new_p)
                print(f"🔄 Đã hồi sinh {item['name']} thành công!")
        time.sleep(5)
except KeyboardInterrupt:
    print("\n🛑 Đang tắt toàn bộ tiến trình bot...")
    for item, p in processes:
        p.terminate()
