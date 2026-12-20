# Hwight Unified Discord Bot & Web Menu (Chuẩn UI `mkbot 08.11.26`)

Hệ thống **Discord Bot thương mại & Quản trị đa cơ sở** hợp nhất 100% chuẩn giao diện Seamless Dark (`#2B2D31` / `#57F287` / `#ED4245` / `#5865F2`) từ `mkbot 08.11.26`, đi kèm **Web Menu công khai** tối ưu Mobile-First, **Hệ thống Ticket tinh gọn** (bảo toàn 100% danh sách chuyển 6 mục), **Hệ thống Bảo Hành**, **Hệ thống Nhắc Nhở Gia Hạn bền bỉ sau restart**, **Giveaway chuẩn Cơ sở 2**, và **Admin Dashboard (`/dash`)**.

---

## 1. Kiến trúc hệ thống & Cấu trúc thư mục

```text
HwightSuperFriendZone/
├── bot.py                        # Lõi Discord Bot, Ticket, Giveaway, SePay Webhook & aiohttp Web Server
├── core_services.py              # SePay auth/parser, Backup/Restore, UI Presets
├── main.py / app.py              # Watchdog launcher cho KataBump / Pterodactyl / PaaS
├── mcp_host_bridge.py            # Cầu nối MCP deploy trực tiếp lên KataBump / Pterodactyl
├── core/                         # Tầng nền tảng dùng chung
│   ├── ui_theme.py               # Bảng màu #2B2D31/#57F287/#ED4245, builder Embed & Emoji fallback đa server
│   ├── db_migrations.py          # Migration SQLite tự động & an toàn (0 mất dữ liệu cũ) + Indexes
│   └── branch_service.py         # Cơ chế 1 Bot chung / Liên kết 2+ Cơ sở với cờ đồng bộ có kiểm soát
├── cogs/
│   ├── mk_parity.py              # Toàn bộ tính năng mkbot (Voucher, /dl, /status, +qr, .paybill, mk me, điểm Staff, Leaderboard, .checklegit, .checktic, .form, .hdan, .genmail, mk help, Game, AI, /branch)
│   ├── warranty.py               # Hệ thống Bảo hành (Khách tra cứu/gửi lỗi + Admin xử lý/log/DM)
│   ├── renewal.py                # Hệ thống Nhắc gia hạn bền bỉ (DB 5p, mốc 3d/1d/0d, fallback khóa DM)
│   ├── web_menu.py               # Backend Web Menu công khai (/, /menu, /menu/{branch}, /api/public/menu)
│   ├── web_dashboard.py          # Admin Console (/dash) + REST APIs + Host Remote Deploy
│   ├── product_panel.py          # Bảng chọn sản phẩm đồng bộ SQLite products
│   ├── security_ticket_secret.py # HTML Transcript Dark Mode, Secret Channel, Anti-Bot
│   └── ...                       # anti_alt, anti_raid_scam, autoboost, host_renewal, info_lookup, mk_extras, server_fund, word_guard
├── web/
│   ├── menu.html                 # Trang Web Menu công khai (Mobile-First, đồng bộ palette mkbot)
│   ├── assets/menu.css           # Stylesheet Web Menu
│   ├── assets/menu.js            # Tìm kiếm, lọc danh mục, chuyển cơ sở, Modal đặt hàng & Copy Ticket
│   └── dashboard.html            # Trang Quản trị Admin (/dash)
├── config/                       # Cấu hình UI JSON (Giveaway, Ticket Panel, Menus)
├── data/                         # Dữ liệu mẫu sản phẩm (store_products.json)
├── make_zip.ps1                  # Script kiểm tra cú pháp & đóng gói ZIP bàn giao / deploy sạch
├── Dockerfile / .dockerignore    # Đóng gói Container sạch (Zero-Leak)
└── .env.example                  # Mẫu biến môi trường đầy đủ (không chứa secret)
```

---

## 2. Cài đặt & Chạy Local (Windows / Linux)

### Yêu cầu môi trường
- **Python 3.11+** (khuyến nghị Python 3.12)
- Các thư viện trong `requirements.txt` (`discord.py>=2.5.0`, `aiohttp`, `pillow`, `python-dotenv`, `aiofiles`, `requests`, `tls-client`).

### Các bước chạy nhanh
```bash
# 1. Tạo môi trường ảo và cài thư viện
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt

# 2. Tạo file .env từ mẫu và điền token của bạn
copy .env.example .env

# 3. Khởi động Bot + Web Menu + Admin Dashboard
python bot.py
```

Sau khi chạy thành công:
- **Web Menu công khai (cho khách):** `http://localhost:8080/` hoặc `http://localhost:8080/menu`
- **Admin Dashboard (cho quản trị):** `http://localhost:8080/dash` (gõ `.dashboard` trên Discord để lấy link truy cập)
- **Health Check:** `http://localhost:8080/health`

---

## 3. Danh sách biến môi trường (`.env`)

| Biến | Bắt buộc | Mô tả |
| :--- | :---: | :--- |
| `DISCORD_TOKEN` | Có | Token của Discord Bot |
| `BOT_ID` | Khuyến nghị | Application / Client ID của Bot |
| `BOT_OWNER_ID` | Khuyến nghị | User ID chủ sở hữu chính của Bot |
| `CO_OWNER_ID` | Tùy chọn | User ID đồng sở hữu (cơ sở 2) |
| `PORT` | Tùy chọn | Cổng chạy Web Menu + Dashboard + Webhook (mặc định `8080`) |
| `DB_PATH` | Tùy chọn | Đường dẫn file SQLite (mặc định `bot_data.db`; PaaS dùng `/data/bot_data.db`) |
| `PUBLIC_WEB_URL` | Tùy chọn | Domain công khai của Web Menu (hiện nút `🌐 Xem Web Menu` trên Ticket Panel) |
| `DASHBOARD_SECRET` | Tùy chọn | Khóa đăng nhập Admin `/dash` (tự sinh nếu bỏ trống) |
| `BLOCK_NON_OWNER_BOT_INVITE` | Tùy chọn | Mặc định `0` (cho phép mời bot vào nhiều server/cơ sở dùng ngay); đặt `1` nếu muốn khóa |
| `ENABLE_STREAMFARM` | Tùy chọn | Mặc định `0` (tắt phụ trợ StreamFarm để chạy nhẹ, sạch khi bàn giao) |
| `WEBHOOK_SECRET` / `SEPAY_API_KEY` | Tùy chọn | Khóa xác thực webhook ngân hàng SePay / Casso |
| `GEMINI_API_KEY` / `OPENROUTER_API_KEY` | Tùy chọn | API Key cho tính năng AI Assistant có huấn luyện (`.day`/`.train`) |
| `HOST_DASHBOARD_URL` / `HOST_DASHBOARD_KEY` | Tùy chọn | Kết nối MCP Bridge deploy code tự động lên Host |
| `PTERO_PANEL_URL` / `PTERO_API_KEY` / `PTERO_SERVER_ID` | Tùy chọn | Kết nối trực tiếp Pterodactyl / KataBump Client API |

---

## 4. Hướng dẫn vận hành 1 Bot chung cho nhiều Server & Liên kết 2 Cơ sở

1. **Mời bot vào server mới:** Với `BLOCK_NON_OWNER_BOT_INVITE=0`, chỉ cần mời bot vào server mới và chạy thiết lập kênh cơ bản (`.setupticket`, `.setupqr`, `.ticketlog`) là hoạt động độc lập ngay lập tức — dữ liệu tách bạch theo `guild_id`.
2. **Liên kết 2 cơ sở dùng chung dữ liệu có kiểm soát:**
   - Tại **Server Cơ sở 1**, chạy:
     `/branch link group_id:mkshop branch_slug:coso-1 branch_name:Cơ Sở 1 invite_url:https://discord.gg/...`
   - Tại **Server Cơ sở 2**, chạy:
     `/branch link group_id:mkshop branch_slug:coso-2 branch_name:Cơ Sở 2 invite_url:https://discord.gg/...`
   - Bật/tắt từng nhóm dữ liệu muốn đồng bộ chung:
     `/branch sync domain:<catalog|vip_spending|warranties|renewals|vouchers|legit_counter> enabled:<true|false>`
   - **Mặc định an toàn:** Đồng bộ chung Danh mục sản phẩm/Web Menu, Bảo hành, Nhắc gia hạn, Tích lũy VIP & Voucher; **tách riêng độc lập** Kênh log, Role, Danh mục Ticket và Tài khoản Bank/SePay (webhook SePay chỉ định tuyến đúng server khớp `account_number`).

---

## 5. Kịch bản chạy thử nhanh các tính năng cốt lõi

1. **Ticket tinh gọn & Danh sách chuyển mục:**
   - Chạy `.setupticket` → bấm `🛒 Mua Hàng` → bên trong kênh Ticket kiểm tra **Row 0 có đúng 3 nút** (`✅ Nhận Ticket`, `💳 Thanh Toán / QR`, `🔒 Đóng Ticket`), **Row 1 có Select `🛠️ Tiện ích Ticket`**, và **Row 2 giữ nguyên dropdown `📂 Phân loại / Chuyển danh mục Ticket...` với đủ 6 mục**.
2. **Giveaway chuẩn Cơ sở 2:**
   - Chạy `.ga 1m 1 150k OWO` hoặc `.ga 2 5m 1 Acc Netflix` → kiểm tra Header, Embed `#2B2D31`, Reaction tự thả → kết thúc tự động sau đúng 5s → test `.rlga <message_id>`.
3. **Hệ thống Bảo hành:**
   - Admin tạo phiếu: `/baohanh-admin tao user:@khach san_pham:"Nitro Boost 1T" thoi_han:30d` (hoặc `.w 30d @khach Nitro Boost`).
   - Khách tra cứu & gửi yêu cầu: `/baohanh tracuu` → bấm `🛡️ Gửi Yêu Cầu Bảo Hành` → điền Modal lỗi → kiểm tra chặn gửi trùng nếu bấm lần 2 → Staff bấm `✅ Đã Bảo Hành Xong` hoặc `❌ Từ Chối` để xác nhận DM + log.
4. **Hệ thống Nhắc nhở gia hạn:**
   - Admin tạo gói: `/giahan-goi them user:@khach ten_goi:"Gemini Pro" thoi_han:3d gia:45k moc_nhac:3,1,0`.
   - Cài kênh fallback (khi khách khóa DM): `/giahan-goi setkenh channel:#nhac-gia-han`.
   - Chạy kiểm thử tức thì: `/giahan-goi testrun` (chạy lần 2 sẽ không gửi trùng!) → Gia hạn chu kỳ mới: `/giahan-goi giahan ma_goi:<GH-...> them_thoi_han:30d` (tự reset cờ nhắc).
5. **Voucher, Giao hàng & Tiện ích `mkbot`:**
   - `/voucher`, `/dl`, `/status`, `.staffqr`, `.paybill`, `mk me`, `+mon`, `+diem`, `.leaderboard money`, `.checklegit`, `.checktic`, `.form login`, `.genmail`, `mk help`.
6. **Web Menu công khai:**
   - Truy cập `/` hoặc `/menu` trên điện thoại & máy tính: thử ô tìm kiếm, lọc danh mục, bật `Chỉ hiện Còn hàng`, nhấn xem chi tiết sản phẩm & copy mẫu đặt hàng Ticket.

---

## 6. Đóng gói sạch để bàn giao & Deploy lên KataBump

- Chạy lệnh sau trên Windows PowerShell để kiểm tra cú pháp toàn bộ và tạo gói ZIP sạch (tự loại bỏ `.env`, `bot_data.db`, secret JSON):
  ```powershell
  .\make_zip.ps1
  ```
  - `deploy_new_host.zip` / `deploy.zip`: Gói đầy đủ sạch sẵn sàng gửi bàn giao cho người khác chạy độc lập.
  - `deploy_code_only.zip`: Gói mã nguồn gọn nhẹ để cập nhật trực tiếp lên host KataBump / Pterodactyl (giữ nguyên DB & `.env` đang chạy trên host).
- Khi deploy lên **KataBump**: upload `deploy_code_only.zip` (hoặc dùng MCP `ptero_deploy_zip` / `host_deploy_code` khi đã điền `HOST_DASHBOARD_KEY` hoặc `PTERO_API_KEY` trong `.env`), giải nén và restart container.
