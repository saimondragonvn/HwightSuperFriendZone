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

## 4. Khôi phục DB cũ & Bật Auto-Backup chống quên renew host
- Nếu còn file `bot_data.db` trên máy: vào Web Dashboard → **Host & Backup** → **Khôi phục** → chọn `bot_data.db` (hoặc gõ `.restoredb` kèm file trong Discord).
- **Bật Auto-Backup**: vào **Host & Backup** → chọn **1 kênh Discord riêng tư** → đặt chu kỳ `24` giờ → **Lưu lịch Backup**. Mỗi ngày bot tự nén `.zip` (`bot_data.db` + toàn bộ `config/*.json` + `data/*.json`) gửi thẳng lên kênh đó để sau này có quên renew host cũng không mất dữ liệu!
