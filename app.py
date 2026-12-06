# -*- coding: utf-8 -*-
"""
File khởi chạy dự phòng app.py cho host Pterodactyl / KataBump
Khi host mặc định chạy python app.py, file này sẽ tự động chuyển hướng chạy bot.py
"""
import runpy

if __name__ == "__main__":
    runpy.run_path("bot.py", run_name="__main__")
