# Hướng Dẫn Up Lên Host Mới & Cài SePay Webhook

## 1. Up lên Host mới (Chọn 1 trong 3 cách)

### Cách A: Pterodactyl / KataBump / Sparked / Bisect
1. Upload file `deploy_new_host.zip` lên File Manager của host và giải nén (`Unarchive`).
2. Tạo file `.env` từ `.env.example` và điền:
   - `DISCORD_TOKEN`
   - `DASHBOARD_URL` (VD: `http://node1.yourhost.com:25577` hoặc domain HTTPS)
   - `BANK_CODE`, `ACCOUNT_NO`, `ACCOUNT_NAME`
   - `SEPAY_API_KEY` (khóa tự đặt để xác thực SePay)
3. Khởi động bằng `python bot.py` (hoặc `python main.py` / `python app.py`).

### Cách B: Railway / Render (Khuyên dùng — có HTTPS sẵn cho SePay)
1. Kết nối trực tiếp repo GitHub này (hoặc dùng `render.yaml` / `railway.json`).
2. **Gắn Persistent Volume tại `/data`** (rất quan trọng để không mất DB khi redeploy).
3. Thêm biến môi trường: `DISCORD_TOKEN`, `SEPAY_API_KEY`, `BANK_CODE`, `ACCOUNT_NO`, `ACCOUNT_NAME`, `DB_PATH=/data/bot_data.db`.
4. Railway/Render tự cấp domain HTTPS và tự phát hiện `DASHBOARD_URL`.

### Cách C: VPS / Docker
```bash
cp .env.example .env
# Điền DISCORD_TOKEN, SEPAY_API_KEY, BANK_CODE... vào .env
docker compose up -d --build
```

---

## 2. Mở Web Quản Lý Lowkey
- Khi bot online trên host, bot sẽ tự DM link đăng nhập cho Owner.
- Hoặc gõ `.dashboard` trên Discord để nhận link truy cập `/dash/`.
- Đổi URL host nhanh: `.dashboard url https://your-domain.com`.
- Đổi khóa đăng nhập nếu lộ: `.dashboard new`.

---

## 3. Cài Bank Webhook SePay (`my.sepay.vn`)
1. Vào Web Dashboard → tab **SePay & Bank**:
   - Điền **Ngân hàng**, **Số tài khoản**, **Chủ tài khoản** (có sẵn QR Preview).
   - Bấm **Tạo mới** để sinh `API Key` (hoặc nhập đúng key `SEPAY_API_KEY` trong `.env`).
   - Bấm **Copy** dòng **Webhook URL** (`https://<host>/webhook/sepay`).
2. Vào [my.sepay.vn](https://my.sepay.vn) → **WebHooks** → **Thêm WebHooks**:
   - **Sự kiện**: `Có tiền vào` (bot cũng tự lọc `transferType == "in"` chống cộng nhầm tiền ra).
   - **Gọi đến URL**: dán `https://<host>/webhook/sepay`.
   - **Kiểu chứng thực**: chọn **API Key** → dán đúng API Key ở bước 1 (SePay sẽ gửi header `Authorization: Apikey <KEY>`).
   - **Request Content Type**: `application/json`.
3. Test ngay trong tab **SePay & Bank** → khung **Giả lập Webhook SePay** (nhập số tiền & `TICKETxxxx`) để kiểm tra bot báo về Discord.

---

## 4. Khôi phục DB cũ, Nhắc gia hạn 4 ngày & Kết nối Host MCP
- Nếu còn file `bot_data.db` trên máy: vào Web Dashboard → **Host & Backup** → **Khôi phục** → chọn `bot_data.db` (hoặc gõ `.restoredb` kèm file trong Discord).
- **Bật Auto-Backup**: vào **Host & Backup** → chọn **1 kênh Discord riêng tư** → đặt chu kỳ `24` giờ → **Lưu lịch Backup**.
- **Nhắc gia hạn Host KataBump mỗi 4 ngày**: bot tự động DM nhắc Owner trước `24h`, `6h`, `1h` và khi đến hạn (có nút `✅ Đã Gia Hạn (+4 ngày)`). Xem nhanh bằng `.giahan` hoặc `/host-renewal`.
- **Kết nối Host MCP (`hwight-host-mcp`) để AI tự cập nhật & restart bot từ xa**:
  1. Upload `deploy_code_only.zip` lên KataBump **1 lần duy nhất** và Restart bot để bật API `/dash/api/host/*` & `/mcp`.
  2. Gõ `.dashboard` trên Discord lấy link (VD: `http://<ip>:<port>/dash/?key=<SECRET>`).
  3. Điền vào `.env` trên máy local:
     - Cách 1 (Qua Bot Dashboard): `HOST_DASHBOARD_URL=http://<ip>:<port>` và `HOST_DASHBOARD_KEY=<SECRET>`.
     - Cách 2 (Qua Pterodactyl / KataBump API — hoạt động cả khi bot tắt): `PTERO_PANEL_URL=https://dashboard.katabump.com`, `PTERO_API_KEY=<ptlc_...>`, `PTERO_SERVER_ID=<id>`.
  4. Khởi động lại MCP trong IDE là AI có thể gọi `host_deploy_code`, `host_reload_cog`, `host_restart`, `host_test_ai` trực tiếp!

---

## 5. Xử lý Google Gemini HTTP 403 trên Host EU (KataBump)
- Từ bản `v1.4.0-antifreeze`, bot tự động **ép IPv4**, nhận diện HTML `Error 403 (Forbidden)!!1` (không khóa nhầm Gemini API Key), và **tự động chuyển sang chuỗi dự phòng** (`Custom OpenAI` → `Groq` → `OpenRouter` → `Pollinations Free AI`) để AI Agent luôn tự chat bình thường.
- Nếu muốn dùng **chính chủ Google Gemini** trên host EU bị Google chặn địa lý:
  1. Dán `cloudflare_gemini_proxy.js` lên **Cloudflare Workers** (miễn phí, bật **Smart Placement**), lấy URL `https://<worker>.workers.dev` điền vào `GEMINI_BASE_URL` trong `.env` hoặc Web Dashboard → **AI & Gemini Keys**.
  2. Hoặc thêm `GROQ_API_KEY` / `OPENROUTER_API_KEY` vào `.env` hoặc Web Dashboard để dự phòng siêu tốc.
