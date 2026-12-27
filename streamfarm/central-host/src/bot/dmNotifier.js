'use strict';

const {
  buildTokenDieDmPayload,
  buildRenewLinkDmPayload,
  buildPortalLoginCardPayload,
  buildEphemeralNoticeV2,
  buildOwnerBootDmPayload,
} = require('./panelV2');
const { redactSecrets, formatVnTimestamp, validateHttpUrl } = require('../utils/security');

class DmNotifier {
  constructor({ client, db, hub, config }) {
    this.client = client;
    this.db = db;
    this.hub = hub;
    this.config = config;
    // Khóa in-memory chống race condition khi nhiều dòng log Token Die nổ ra cùng mili-giây
    this.inFlightLocks = new Set();
  }

  async sendOwnerAlert({ title, body, accentColor = 0xf59e0b }) {
    if (!this.client || !this.client.isReady()) return false;

    const payload = buildEphemeralNoticeV2({
      title,
      body,
      accentColor,
      ephemeral: false,
    });

    // Ưu tiên gửi vào kênh Log Owner nếu đã cấu hình
    if (this.config.ownerLogChannelId) {
      try {
        const ch = await this.client.channels.fetch(this.config.ownerLogChannelId);
        if (ch && ch.isTextBased()) {
          await ch.send(payload);
          return true;
        }
      } catch (err) {
        console.warn('[DmNotifier] Không thể gửi log vào OWNER_LOG_CHANNEL_ID:', err.message);
      }
    }

    // Dự phòng: gửi DM trực tiếp tới Owner ID cố định
    try {
      const owner = await this.client.users.fetch(this.config.ownerDiscordId);
      if (owner) {
        await owner.send(payload);
        return true;
      }
    } catch (err) {
      console.warn('[DmNotifier] Không thể gửi DM tới Owner:', err.message);
    }

    return false;
  }

  async sendOwnerStartupCredentials() {
    if (!this.client || !this.client.isReady()) return false;
    try {
      const owner = await this.client.users.fetch(this.config.ownerDiscordId);
      if (!owner) return false;
      const payload = buildOwnerBootDmPayload({
        hubUrl: this.config.publicHubUrl,
        dashboardPath: this.config.dashboardPath || '',
        adminKey: this.config.adminKey,
        generated: this.config.adminKeyGenerated,
      });
      await owner.send(payload);
      console.log(`[DmNotifier] Đã gửi DM link Web Admin & Key cho Owner (${this.config.ownerDiscordId}).`);
      return true;
    } catch (err) {
      console.warn(
        `[DmNotifier] Không thể gửi DM khởi động cho Owner (${this.config.ownerDiscordId}): ${err.message}`
      );
      return false;
    }
  }

  async notifyTokenDie(node, reason = '') {
    if (!node || !node.vps_tag) return { ok: false, skipped: true };
    const tag = node.vps_tag;

    // Kiểm tra lại DB mới nhất + khóa chống spam DM
    const fresh = this.db.getVpsByTag(tag);
    if (!fresh || fresh.token_die_notified || this.inFlightLocks.has(tag)) {
      return { ok: true, skipped: true, reason: 'already_notified' };
    }

    this.inFlightLocks.add(tag);
    const safeReason = redactSecrets(reason || 'Token không hợp lệ / HTTP 401');

    try {
      // Đánh dấu ngay để không bao giờ gửi trùng 2 DM cho cùng 1 đợt Token Die
      this.db.markTokenDieNotified(tag, '');

      if (!this.client || !this.client.isReady()) {
        const failReason = 'Discord Bot chưa sẵn sàng để gửi DM.';
        this.db.markTokenDieNotified(tag, failReason);
        const inc = this.db.addIncident({
          vps_tag: tag,
          customer_discord_id: fresh.customer_discord_id,
          level: 'WARN',
          category: 'DM_FAILED',
          message: `Không thể gửi DM báo Token Die cho ${fresh.customer_discord_id}: ${failReason}`,
        });
        this.hub.broadcastIncident(inc);
        this.hub.broadcastNodeUpdate(tag);
        return { ok: false, error: failReason };
      }

      const user = await this.client.users.fetch(fresh.customer_discord_id);
      if (user && user.username) {
        this.db.updateCustomerUsername(fresh.customer_discord_id, user.tag || user.username);
      }

      const dmPayload = buildTokenDieDmPayload({
        vpsTag: tag,
        detectedAt: new Date(),
        reason: safeReason,
      });

      await user.send(dmPayload);

      const okInc = this.db.addIncident({
        vps_tag: tag,
        customer_discord_id: fresh.customer_discord_id,
        level: 'WARN',
        category: 'DM_SENT',
        message: `Đã tự động gửi DM báo Token Die kèm nút Thay Token Ngay tới khách ${fresh.customer_discord_id}.`,
      });
      this.hub.broadcastIncident(okInc);
      this.hub.broadcastNodeUpdate(tag);
      return { ok: true };
    } catch (err) {
      const isDmClosed = err && (err.code === 50007 || /Cannot send messages/i.test(err.message));
      const failText = isDmClosed
        ? 'Khách đang khóa DM (Error 50007)'
        : `Lỗi gửi DM: ${err instanceof Error ? err.message : String(err)}`;

      this.db.markTokenDieNotified(tag, failText);

      const failInc = this.db.addIncident({
        vps_tag: tag,
        customer_discord_id: fresh.customer_discord_id,
        level: 'ERROR',
        category: 'DM_LOCKED',
        message: `[${tag}] Token Die nhưng KHÔNG GỬI ĐƯỢC DM cho khách <@${fresh.customer_discord_id}>: ${failText}`,
      });
      this.hub.broadcastIncident(failInc);
      this.hub.broadcastNodeUpdate(tag);

      await this.sendOwnerAlert({
        title: `🚨 Không Thể DM Khách — ${tag}`,
        body: [
          `VPS **\`${tag}\`** vừa bị **TOKEN DIE**, nhưng Bot không gửi được DM cho khách.`,
          `- **Khách hàng:** <@${fresh.customer_discord_id}> (\`${fresh.customer_discord_id}\`)`,
          `- **Nguyên nhân DM lỗi:** ${failText}`,
          `- **Chi tiết Token Die:** ${safeReason.slice(0, 220)}`,
          `- **Thời gian:** \`${formatVnTimestamp(new Date())}\``,
        ].join('\n'),
        accentColor: 0xef4444,
      });

      return { ok: false, error: failText };
    } finally {
      this.inFlightLocks.delete(tag);
    }
  }

  async notifyOwnerCustomerLink({ node, userTag, newLink }) {
    const inc = this.db.addIncident({
      vps_tag: node.vps_tag,
      customer_discord_id: node.customer_discord_id,
      level: 'INFO',
      category: 'VPS_LINK_UPDATED',
      message: `Khách ${userTag} (${node.customer_discord_id}) vừa cập nhật Link quản lý VPS ${node.vps_tag}: ${newLink}`,
    });
    this.hub.broadcastIncident(inc);
    this.hub.broadcastNodeUpdate(node.vps_tag);

    await this.sendOwnerAlert({
      title: `🔗 Khách Vừa Gửi Link Quản Lý VPS — ${node.vps_tag}`,
      body: [
        `- **VPS:** \`${node.vps_tag}\``,
        `- **Khách hàng:** <@${node.customer_discord_id}> (\`${userTag}\` • \`${node.customer_discord_id}\`)`,
        `- **Link mới:** ${newLink}`,
        `- **Thời gian:** \`${formatVnTimestamp(new Date())}\``,
      ].join('\n'),
      accentColor: 0x3b82f6,
    });
  }

  async sendRenewLinkDm(node, { note = '', sentBy = 'admin' } = {}) {
    if (!node || !node.vps_tag) {
      return { ok: false, error: 'Không tìm thấy bản ghi VPS.' };
    }

    const linkCheck = validateHttpUrl(node.vps_renew_link, false);
    if (!linkCheck.ok) {
      return {
        ok: false,
        error: `VPS [${node.vps_tag}] chưa có Link Gia Hạn VPS hợp lệ. Hãy thêm link gia hạn trước.`,
      };
    }

    if (!this.client || !this.client.isReady()) {
      return { ok: false, error: 'Discord Bot chưa online nên không thể gửi DM.' };
    }

    try {
      const user = await this.client.users.fetch(node.customer_discord_id);
      if (user && user.username) {
        this.db.updateCustomerUsername(node.customer_discord_id, user.tag || user.username);
      }

      const payload = buildRenewLinkDmPayload({
        node: { ...node, vps_renew_link: linkCheck.value },
        note,
        sentBy,
      });
      await user.send(payload);

      const inc = this.db.addIncident({
        vps_tag: node.vps_tag,
        customer_discord_id: node.customer_discord_id,
        level: 'INFO',
        category: 'RENEW_LINK_SENT',
        message: `Đã gửi DM Link Tự Gia Hạn VPS ${node.vps_tag} tới khách ${node.customer_discord_id} (${sentBy}).`,
      });
      this.hub.broadcastIncident(inc);
      this.hub.broadcastNodeUpdate(node.vps_tag);
      return { ok: true, message: `Đã gửi DM Link Gia Hạn VPS [${node.vps_tag}] cho khách thành công.` };
    } catch (err) {
      const isDmClosed = err && (err.code === 50007 || /Cannot send messages/i.test(err.message));
      const failText = isDmClosed
        ? 'Khách đang khóa DM (Error 50007)'
        : `Lỗi gửi DM: ${err instanceof Error ? err.message : String(err)}`;

      const inc = this.db.addIncident({
        vps_tag: node.vps_tag,
        customer_discord_id: node.customer_discord_id,
        level: 'WARN',
        category: 'RENEW_DM_FAILED',
        message: `[${node.vps_tag}] Không thể gửi DM Link Gia Hạn tới ${node.customer_discord_id}: ${failText}`,
      });
      this.hub.broadcastIncident(inc);
      return { ok: false, dmClosed: isDmClosed, error: failText };
    }
  }

  async sendPortalLinkDm(node, { portalUrl, ttlMinutes = 30 } = {}) {
    if (!node || !node.vps_tag) {
      return { ok: false, error: 'Không tìm thấy bản ghi VPS.' };
    }
    if (!this.client || !this.client.isReady()) {
      return { ok: false, error: 'Discord Bot chưa online nên không thể gửi DM.' };
    }
    try {
      const user = await this.client.users.fetch(node.customer_discord_id);
      if (user && user.username) {
        this.db.updateCustomerUsername(node.customer_discord_id, user.tag || user.username);
      }
      const isLocalHub = /localhost|127\.0\.0\.1/i.test(String(portalUrl || ''));
      const payload = buildPortalLoginCardPayload({
        node,
        portalUrl,
        ttlMinutes,
        isLocalHub,
        ephemeral: false,
      });
      await user.send(payload);
      const inc = this.db.addIncident({
        vps_tag: node.vps_tag,
        customer_discord_id: node.customer_discord_id,
        level: 'INFO',
        category: 'PORTAL_LINK_SENT',
        message: `Đã gửi DM link đăng nhập Web Mail/Pass tạm thời (${ttlMinutes}p) cho khách ${node.customer_discord_id}.`,
      });
      this.hub.broadcastIncident(inc);
      return { ok: true, message: `Đã gửi DM link đăng nhập Web cho khách VPS [${node.vps_tag}]!` };
    } catch (err) {
      const isDmClosed = err && (err.code === 50007 || /Cannot send messages/i.test(err.message));
      const failText = isDmClosed
        ? 'Khách đang khóa DM (Error 50007)'
        : `Lỗi gửi DM: ${err instanceof Error ? err.message : String(err)}`;
      return { ok: false, dmClosed: isDmClosed, error: failText };
    }
  }

  async notifyOwnerRenewLinkRequest({ node, userTag }) {
    const inc = this.db.addIncident({
      vps_tag: node.vps_tag,
      customer_discord_id: node.customer_discord_id,
      level: 'WARN',
      category: 'RENEW_LINK_REQUESTED',
      message: `Khách ${userTag} (${node.customer_discord_id}) vừa bấm yêu cầu cấp Link Tự Gia Hạn cho VPS ${node.vps_tag}.`,
    });
    this.hub.broadcastIncident(inc);

    await this.sendOwnerAlert({
      title: `💳 Khách Yêu Cầu Link Tự Gia Hạn — ${node.vps_tag}`,
      body: [
        `Khách hàng vừa bấm nút **Gia Hạn VPS**, nhưng VPS **\`${node.vps_tag}\`** chưa có sẵn link gia hạn.`,
        `- **Khách hàng:** <@${node.customer_discord_id}> (\`${userTag}\` • \`${node.customer_discord_id}\`)`,
        `- **Xử lý nhanh:** Mở Web Admin Tab 1 → bấm **Gửi Gia Hạn** ở dòng \`${node.vps_tag}\` để dán link (ví dụ \`vps.info.vn/vps/...\`) và gửi ngay cho khách.`,
        `- **Thời gian:** \`${formatVnTimestamp(new Date())}\``,
      ].join('\n'),
      accentColor: 0xf59e0b,
    });
  }

  async runRenewReminderSweep(daysBefore = 3) {
    if (!this.client || !this.client.isReady()) return { checked: 0, sent: 0 };
    const dueNodes = this.db.listExpiringNodesForReminder(daysBefore);
    let sent = 0;

    for (const node of dueNodes) {
      const res = await this.sendRenewLinkDm(node, {
        sentBy: 'auto_reminder',
      });
      // Đánh dấu đã nhắc cho chu kỳ expires_at này kể cả khi DM lỗi để chống spam 6h/lần
      this.db.markRenewReminderSent(node.vps_tag, node.expires_at);
      this.hub.broadcastNodeUpdate(node.vps_tag);

      if (res.ok) {
        sent += 1;
      } else {
        await this.sendOwnerAlert({
          title: `⏰ Không Thể Nhắc Gia Hạn Tự Động — ${node.vps_tag}`,
          body: [
            `VPS **\`${node.vps_tag}\`** sắp hết hạn (\`${node.expires_at}\`), nhưng Bot không gửi được DM nhắc gia hạn.`,
            `- **Khách hàng:** <@${node.customer_discord_id}> (\`${node.customer_discord_id}\`)`,
            `- **Lỗi:** ${res.error}`,
          ].join('\n'),
          accentColor: 0xf59e0b,
        });
      }
    }

    return { checked: dueNodes.length, sent };
  }
}

module.exports = { DmNotifier };
