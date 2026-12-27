# Changelog

All notable changes to this project are automatically versioned and security-verified by **GitHub Vault Guard**.

## [v1.12.0] — 2026-12-27 16:31:16
- **Release**: `v1.12.0 — Them-dang-nhap-quet-ma-qr-discord (2026-12-27)`
- **Level / Type**: `MINOR` / `feat` (from `v1.11.1`)
- **Summary**: Them dang nhap Quet Ma QR Discord Remote Auth v2 (khong pass, khong CAPTCHA, SVG cuc bo zero-dep) lam phuong thuc chinh
- **Diff Stat**: `12 files changed, 801 insertions(+), 140 deletions(-)`
- **Key Files**:
- + `streamfarm/central-host/src/utils/qrSvg.js` (added)
- + `streamfarm/vps-agent/src/discordRemoteAuth.js` (added)
- ~ `streamfarm/central-host/src/bot/panelV2.js` (modified)
- ~ `streamfarm/central-host/src/hub/agentHub.js` (modified)
- ~ `streamfarm/central-host/src/utils/installScript.js` (modified)
- ~ `streamfarm/central-host/src/web/public/app.js` (modified)
- ~ `streamfarm/central-host/src/web/public/index.html` (modified)
- ~ `streamfarm/central-host/src/web/public/portal.html` (modified)
- ~ `streamfarm/central-host/src/web/public/portal.js` (modified)
- ~ `streamfarm/central-host/src/web/server.js` (modified)
- ~ `streamfarm/streambadge-source.tar.gz` (modified)
- ~ `streamfarm/vps-agent/src/discordAuth.js` (modified)
- ~ `streamfarm/vps-agent/src/index.js` (modified)
- ~ `streamfarm/vps-agent/src/processManager.js` (modified)

## [v1.11.1] — 2026-12-27 15:57:26
- **Release**: `v1.11.1 — Tang-timeout-proxy-ssh-provision-len-560s (2026-12-27)`
- **Level / Type**: `PATCH` / `fix` (from `v1.11.0`)
- **Summary**: Tang timeout proxy /ssh-provision len 560s (het HTTP 504) va rut ngan failover NAT SSH tu 240s xuong 40s
- **Diff Stat**: `4 files changed, 38 insertions(+), 10 deletions(-)`
- **Key Files**:
- ~ `.env.example` (modified)
- ~ `streamfarm/central-host/src/utils/sshProvisioner.js` (modified)
- ~ `streamfarm/central-host/src/web/public/app.js` (modified)
- ~ `streamfarm_bridge.py` (modified)

## [v1.11.0] — 2026-12-27 15:22:50
- **Release**: `v1.11.0 — Dong-bo-co-che-dang-nhap-mail (2026-12-27)`
- **Level / Type**: `MINOR` / `feat` (from `v1.10.1`)
- **Summary**: Dong bo co che dang nhap Mail/Pass + 2FA Web Portal vao streamfarm va mo route /portal tren streamfarm_bridge.py
- **Diff Stat**: `24 files changed, 3021 insertions(+), 311 deletions(-)`
- **Key Files**:
- + `streamfarm/central-host/src/web/public/portal.html` (added)
- + `streamfarm/central-host/src/web/public/portal.js` (added)
- + `streamfarm/vps-agent/src/discordAuth.js` (added)
- ~ `mcp_host_bridge.py` (modified)
- ~ `streamfarm/central-host/.env.example` (modified)
- ~ `streamfarm/central-host/src/bot/dmNotifier.js` (modified)
- ~ `streamfarm/central-host/src/bot/interactionHandler.js` (modified)
- ~ `streamfarm/central-host/src/bot/panelV2.js` (modified)
- ~ `streamfarm/central-host/src/db/database.js` (modified)
- ~ `streamfarm/central-host/src/hub/agentHub.js` (modified)
- ~ `streamfarm/central-host/src/utils/installScript.js` (modified)
- ~ `streamfarm/central-host/src/utils/security.js` (modified)
- ~ `streamfarm/central-host/src/utils/sshProvisioner.js` (modified)
- ~ `streamfarm/central-host/src/web/public/app.js` (modified)
- ~ `streamfarm/central-host/src/web/public/index.html` (modified)
- ~ `streamfarm/central-host/src/web/server.js` (modified)
- ~ `streamfarm/streambadge-source.tar.gz` (modified)
- ~ `streamfarm/vps-agent/agent.config.example.json` (modified)
- ~ `streamfarm/vps-agent/install-vps.sh` (modified)
- ~ `streamfarm/vps-agent/src/index.js` (modified)
- ... and 7 additional file(s)

## [v1.10.1] — 2026-12-20 11:14:18
- **Release**: `v1.10.1 — Bat-lai-tu-dong-streamfarm-tren-katabump (2026-12-20)`
- **Level / Type**: `PATCH` / `fix` (from `v1.10.0`)
- **Summary**: Bat lai tu dong StreamFarm tren KataBump va bo sung Phan quyen ai duoc xem Ticket (.ticketperm, .removetic, Dashboard)
- **Diff Stat**: `5 files changed, 585 insertions(+), 66 deletions(-)`
- **Key Files**:
- ~ `bot.py` (modified)
- ~ `cogs/mk_extras.py` (modified)
- ~ `cogs/product_panel.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `web/dashboard.html` (modified)

## [v1.10.0] — 2026-12-20 11:01:30
- **Release**: `v1.10.0 — Ho-tro-tuy-chinh-100-icon-toan (2026-12-20)`
- **Level / Type**: `MINOR` / `feat` (from `v1.9.0`)
- **Summary**: Ho tro tuy chinh 100% Icon toan bot (Kho 26 Icon, Giveaway, Trong Ticket, QR, Bang gia, Gian hang, /icons)
- **Diff Stat**: `6 files changed, 724 insertions(+), 61 deletions(-)`
- **Key Files**:
- ~ `bot.py` (modified)
- ~ `cogs/mk_parity.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `core/__init__.py` (modified)
- ~ `core/ui_theme.py` (modified)
- ~ `web/dashboard.html` (modified)

## [v1.9.0] — 2026-12-20 10:27:35
- **Release**: `v1.9.0 — Hop-nhat-tinh-nang-mkbot-toi-uu (2026-12-20)`
- **Level / Type**: `MINOR` / `feat` (from `v1.8.0`)
- **Summary**: Hop nhat tinh nang mkbot, toi uu Ticket 3 nut (giu chuyen muc), Bao hanh, Nhac gia han, Web Menu & da co so
- **Diff Stat**: `11 files changed, 2959 insertions(+), 938 deletions(-)`
- **Key Files**:
- + `.dockerignore` (added)
- + `cogs/mk_parity.py` (added)
- + `cogs/renewal.py` (added)
- + `cogs/warranty.py` (added)
- + `cogs/web_menu.py` (added)
- + `core/` (added)
- + `web/assets/` (added)
- + `web/menu.html` (added)
- ~ `README.md` (modified)
- ~ `bot.py` (modified)
- ~ `cogs/product_panel.py` (modified)
- ~ `cogs/security_ticket_secret.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `config/menus_ui_config.json` (modified)
- ~ `config/ticket_panel_config.json` (modified)
- ~ `make_zip.ps1` (modified)
- ~ `mcp_host_bridge.py` (modified)
- ~ `requirements.txt` (modified)
- ~ `web/dashboard.html` (modified)

## [v1.8.0] — 2026-12-20 10:01:51
- **Release**: `v1.8.0 — Nang-cap-he-thong-giveaway-chuan-co (2026-12-20)`
- **Level / Type**: `MINOR` / `feat` (from `v1.7.1`)
- **Summary**: Nang cap he thong Giveaway chuan Co so 2 (Reaction, .ga da luong, .rlga, auto-end 5s)
- **Diff Stat**: `6 files changed, 856 insertions(+), 299 deletions(-)`
- **Key Files**:
- + `streamfarm/` (added)
- + `streamfarm_bridge.py` (added)
- ~ `.gitignore` (modified)
- ~ `bot.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `config/giveaway_config.json` (modified)
- ~ `core_services.py` (modified)
- ~ `web/dashboard.html` (modified)

## [v1.7.1] — 2026-12-14 21:28:45
- **Release**: `v1.7.1 — Rut-gon-giao-dien-info-info-sang (2026-12-14)`
- **Level / Type**: `PATCH` / `refactor` (from `v1.7.0`)
- **Summary**: Rut gon giao dien .info / /info sang phong cach lowkey basic toi gian nhung day du thong tin
- **Diff Stat**: `1 file changed, 309 insertions(+), 489 deletions(-)`
- **Key Files**:
- ~ `cogs/info_lookup.py` (modified)

## [v1.7.0] — 2026-12-14 21:21:08
- **Release**: `v1.7.0 — Them-module-tra-cuu-info-va-info (2026-12-14)`
- **Level / Type**: `MINOR` / `feat` (from `v1.6.0`)
- **Summary**: Them module tra cuu .info va /info toan dien cho Server, User (trong & ngoai server), Role, Kenh, Invite, Emoji va Bot
- **Diff Stat**: `6 files changed, 28 insertions(+), 45 deletions(-)`
- **Key Files**:
- + `cogs/info_lookup.py` (added)
- ~ `bot.py` (modified)
- ~ `cogs/mk_extras.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `make_zip.ps1` (modified)
- ~ `mcp_host_bridge.py` (modified)
- ~ `web/dashboard.html` (modified)

## [v1.6.0] — 2026-12-14 21:13:04
- **Release**: `v1.6.0 — Bo-tinh-nang-ai-sua-loi-icon (2026-12-14)`
- **Level / Type**: `MINOR` / `feat` (from `v1.5.0`)
- **Summary**: Bo tinh nang AI, sua loi icon emoji dong tren cac panel & them bo loc Role/User cho tung tu khoa Auto-Reply
- **Diff Stat**: `12 files changed, 764 insertions(+), 2672 deletions(-)`
- **Key Files**:
- ~ `.env.example` (modified)
- ~ `bot.py` (modified)
- ~ `cogs/mk_extras.py` (modified)
- ~ `cogs/product_panel.py` (modified)
- ~ `cogs/server_fund.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `make_zip.ps1` (modified)
- ~ `mcp_host_bridge.py` (modified)
- ~ `web/dashboard.html` (modified)
- - `cloudflare_gemini_proxy.js` (deleted)
- - `cogs/ai_chatbot.py` (deleted)
- - `data/channel_models.json` (deleted)

## [v1.5.0] — 2026-12-14 20:26:10
- **Release**: `v1.5.0 — Them-role-donate-co-thoi-han-30 (2026-12-14)`
- **Level / Type**: `MINOR` / `feat` (from `v1.4.0`)
- **Summary**: Them Role Donate co thoi han 30 ngay+ da moc tu dong thu hoi va he thong co cau tang ti le trung Giveaway theo Role va Nguoi choi
- **Diff Stat**: `5 files changed, 1158 insertions(+), 39 deletions(-)`
- **Key Files**:
- ~ `bot.py` (modified)
- ~ `cogs/server_fund.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `core_services.py` (modified)
- ~ `web/dashboard.html` (modified)

## [v1.4.0] — 2026-12-14 20:14:34
- **Release**: `v1.4.0 — Fix-gemini-http-403-voi-ai-fallback (2026-12-14)`
- **Level / Type**: `MINOR` / `feat` (from `v1.3.2`)
- **Summary**: Fix Gemini HTTP 403 voi AI fallback da tang, them kenh bay chong spam/raid MrBeast, sua auto-reply cum tu, sua chan tu cong khai bo qua Owner, nhac gia han host 4 ngay va ket noi Host MCP Bridge
- **Diff Stat**: `10 files changed, 1553 insertions(+), 402 deletions(-)`
- **Key Files**:
- + `cogs/anti_raid_scam.py` (added)
- + `cogs/host_renewal.py` (added)
- + `config/host_renewal.json` (added)
- + `mcp_host_bridge.py` (added)
- ~ `DEPLOY_GUIDE.md` (modified)
- ~ `bot.py` (modified)
- ~ `cloudflare_gemini_proxy.js` (modified)
- ~ `cogs/ai_chatbot.py` (modified)
- ~ `cogs/mk_extras.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `cogs/word_guard.py` (modified)
- ~ `core_services.py` (modified)
- ~ `make_zip.ps1` (modified)
- ~ `web/dashboard.html` (modified)

## [v1.3.2] — 2026-12-06 15:24:13
- **Release**: `v1.3.2 — Them-nhan-phien-ban-ai-engine-version (2026-12-06)`
- **Level / Type**: `PATCH` / `fix` (from `v1.3.1`)
- **Summary**: Them nhan phien ban AI_ENGINE_VERSION v1.3.2-gemini3 vao /currentmodel, startup log va Web Dashboard de xac minh ban va tren host
- **Diff Stat**: `2 files changed, 7 insertions(+), 4 deletions(-)`
- **Key Files**:
- ~ `cogs/ai_chatbot.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)

## [v1.3.1] — 2026-12-06 14:59:59
- **Release**: `v1.3.1 — Sua-loi-http-404-gemini-2-5 (2026-12-06)`
- **Level / Type**: `PATCH` / `fix` (from `v1.3.0`)
- **Summary**: Sua loi HTTP 404 Gemini 2.5 bang cach chuyen mac dinh sang gemini-3.5-flash-lite, tu dong bo qua model 404 va sua tra cuu AI Cog tren Web Dashboard
- **Diff Stat**: `3 files changed, 76 insertions(+), 30 deletions(-)`
- **Key Files**:
- ~ `bot.py` (modified)
- ~ `cogs/ai_chatbot.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)

## [v1.3.0] — 2026-12-06 13:10:20
- **Release**: `v1.3.0 — Dong-bo-legit-2-chieu-full-server (2026-12-06)`
- **Level / Type**: `MINOR` / `feat` (from `v1.2.0`)
- **Summary**: Dong bo Legit 2 chieu, Full Server Emoji, giao dien Lowkey tu do cho Legit/Bill/Giveaway va khoi phuc Top Chi Tieu 18 thanh vien
- **Diff Stat**: `7 files changed, 1730 insertions(+), 363 deletions(-)`
- **Key Files**:
- ~ `bot.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `config/bill_config.json` (modified)
- ~ `config/giveaway_config.json` (modified)
- ~ `config/legit_config.json` (modified)
- ~ `core_services.py` (modified)
- ~ `web/dashboard.html` (modified)

## [v1.2.0] — 2026-12-06 11:54:28
- **Release**: `v1.2.0 — Them-he-thong-tich-luy-donate-10p (2026-12-06)`
- **Level / Type**: `MINOR` / `feat` (from `v1.1.0`)
- **Summary**: Them he thong tich luy Donate 10p QR + Panel + Menu + Role + Web setup va tat Custom RPC tren host
- **Diff Stat**: `6 files changed, 1265 insertions(+), 936 deletions(-)`
- **Key Files**:
- + `config/donate_ui_config.json` (added)
- ~ `bot.py` (modified)
- ~ `cogs/server_fund.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `core_services.py` (modified)
- ~ `make_zip.ps1` (modified)
- ~ `web/dashboard.html` (modified)

## [v1.1.0] — 2026-12-06 11:24:58
- **Release**: `v1.1.0 — Sua-tu-dong-dm-dashboard-cho-owner (2026-12-06)`
- **Level / Type**: `MINOR` / `feat` (from `v1.0.0`)
- **Summary**: Sua tu dong DM Dashboard cho Owner, nang cap Gemini Multi-Key Pool + Proxy bypass vung EU va them tab AI Gemini Keys tren Web
- **Diff Stat**: `4 files changed, 357 insertions(+), 75 deletions(-)`
- **Key Files**:
- + `cloudflare_gemini_proxy.js` (added)
- ~ `cogs/ai_chatbot.py` (modified)
- ~ `cogs/web_dashboard.py` (modified)
- ~ `make_zip.ps1` (modified)
- ~ `web/dashboard.html` (modified)

## [v1.0.0] — 2026-12-06 10:42:03
- **Release**: `v1.0.0 — Initial Release`
- **Level / Type**: `INITIAL` / `feat` (Initial Baseline)
- **Summary**: Setup lai multi-host, giao dien lowkey toi gian, web quan ly moi, SePay webhook chuan va auto-backup chong mat data
- **Diff Stat**: `41 files changed, 87881 insertions(+), 4483 deletions(-)`
- **Key Files**:
- + `DEPLOY_GUIDE.md` (added)
- + `Dockerfile` (added)
- + `app.py` (added)
- + `cogs/ai_chatbot.py` (added)
- + `cogs/anti_alt.py` (added)
- + `cogs/autoboost.py` (added)
- + `cogs/custom_rpc.py` (added)
- + `cogs/mk_extras.py` (added)
- + `cogs/product_panel.py` (added)
- + `cogs/security_ticket_secret.py` (added)
- + `cogs/server_fund.py` (added)
- + `cogs/web_dashboard.py` (added)
- + `cogs/word_guard.py` (added)
- + `config/backup_config.json` (added)
- + `config/banggia_config.json` (added)
- + `config/bill_config.json` (added)
- + `config/bot_config.example.json` (added)
- + `config/config.json` (added)
- + `config/giveaway_config.json` (added)
- + `config/image_cache.json` (added)
- ... and 21 additional file(s)