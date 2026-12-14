# Script kiểm tra cú pháp toàn bộ code và đóng gói file ZIP sạch để up lên host mới
$pythonExe = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    $pythonExe = "python"
}

@'
import py_compile, zipfile, os

files_to_check = [
    "bot.py",
    "core_services.py",
    "main.py",
    "app.py",
    "mcp_host_bridge.py",
    "cogs/ai_chatbot.py",
    "cogs/anti_alt.py",
    "cogs/anti_raid_scam.py",
    "cogs/autoboost.py",
    "cogs/custom_rpc.py",
    "cogs/host_renewal.py",
    "cogs/mk_extras.py",
    "cogs/product_panel.py",
    "cogs/security_ticket_secret.py",
    "cogs/server_fund.py",
    "cogs/web_dashboard.py",
    "cogs/word_guard.py",
]
for f in files_to_check:
    py_compile.compile(f, doraise=True)
    print(f"[SYNTAX OK] {f}")

full_host_files = [
    "bot.py",
    "core_services.py",
    "main.py",
    "app.py",
    "requirements.txt",
    "Procfile",
    "railway.json",
    "render.yaml",
    "Dockerfile",
    "docker-compose.yml",
    ".env.example",
    "DEPLOY_GUIDE.md",
    "cloudflare_gemini_proxy.js",
    "web/dashboard.html",
    "config/config.json",
    "config/giveaway_config.json",
    "config/ticket_panel_config.json",
    "config/legit_config.json",
    "config/bill_config.json",
    "config/qr_ui_config.json",
    "config/menus_ui_config.json",
    "config/banggia_config.json",
    "config/panel_config.json",
    "config/donate_ui_config.json",
    "config/sepay_config.json",
    "config/backup_config.json",
    "config/host_renewal.json",
    "config/bot_config.example.json",
    "config/rpc_config.example.json",
    "data/store_products.json",
    "cogs/ai_chatbot.py",
    "cogs/anti_alt.py",
    "cogs/anti_raid_scam.py",
    "cogs/autoboost.py",
    "cogs/custom_rpc.py",
    "cogs/host_renewal.py",
    "cogs/mk_extras.py",
    "cogs/product_panel.py",
    "cogs/security_ticket_secret.py",
    "cogs/server_fund.py",
    "cogs/web_dashboard.py",
    "cogs/word_guard.py",
]

for zname in ["deploy_new_host.zip", "deploy.zip"]:
    with zipfile.ZipFile(zname, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in full_host_files:
            if os.path.exists(path):
                zf.write(path, path)
    print(f"[PACKAGED] {zname} ({os.path.getsize(zname):,} bytes)")

code_only_files = [
    "bot.py",
    "core_services.py",
    "main.py",
    "app.py",
    "cloudflare_gemini_proxy.js",
    "config/host_renewal.json",
    "web/dashboard.html",
    "cogs/web_dashboard.py",
    "cogs/word_guard.py",
    "cogs/anti_alt.py",
    "cogs/anti_raid_scam.py",
    "cogs/host_renewal.py",
    "cogs/ai_chatbot.py",
    "cogs/autoboost.py",
    "cogs/custom_rpc.py",
    "cogs/mk_extras.py",
    "cogs/product_panel.py",
    "cogs/security_ticket_secret.py",
    "cogs/server_fund.py",
]
with zipfile.ZipFile("deploy_code_only.zip", "w", zipfile.ZIP_DEFLATED) as zf:
    for path in code_only_files:
        if os.path.exists(path):
            zf.write(path, path)
print(f"[PACKAGED] deploy_code_only.zip ({os.path.getsize('deploy_code_only.zip'):,} bytes)")
'@ | & $pythonExe -
