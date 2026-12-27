'use strict';

const { MessageFlags } = require('discord.js');

const {
  buildEphemeralNoticeV2,
  buildVpsSelectorPayload,
  buildTokenSwapModal,
  buildVpsLinkModal,
  buildLogsCardPayload,
  buildVpsLinkCardPayload,
  buildVpsExpiryCardPayload,
  buildRenewLinkCardPayload,
  buildPortalLoginCardPayload,
} = require('./panelV2');

const {
  validateTokenCandidate,
  validateHttpUrl,
} = require('../utils/security');

class InteractionHandler {
  constructor({ bot, db, hub, notifier, config }) {
    this.bot = bot;
    this.db = db;
    this.hub = hub;
    this.notifier = notifier;
    this.config = config;
    // Map<`${userId}:${vpsTag}`, timestampMs> chống spam nút Restart
    this.restartCooldowns = new Map();
  }

  async handle(interaction) {
    try {
      if (interaction.isChatInputCommand()) {
        await this._handleSlashCommand(interaction);
        return;
      }
      if (interaction.isButton()) {
        await this._handleButton(interaction);
        return;
      }
      if (interaction.isStringSelectMenu()) {
        await this._handleSelectMenu(interaction);
        return;
      }
      if (interaction.isModalSubmit()) {
        await this._handleModalSubmit(interaction);
      }
    } catch (err) {
      console.error('[InteractionHandler] Lỗi xử lý tương tác:', err);
      const errPayload = buildEphemeralNoticeV2({
        title: '❌ Có lỗi xảy ra',
        body: 'Hệ thống gặp sự cố tạm thời khi xử lý yêu cầu của bạn. Vui lòng thử lại sau vài giây.',
        accentColor: 0xef4444,
      });
      try {
        if (interaction.deferred || interaction.replied) {
          await interaction.editReply(errPayload);
        } else {
          await interaction.reply(errPayload);
        }
      } catch {
        // ignore double reply errors
      }
    }
  }

  _requireOwner(interaction) {
    return interaction.user.id === this.config.ownerDiscordId;
  }

  _getCustomerNodesOrReject(interaction) {
    const userId = interaction.user.id;
    const nodes = this.db.listVpsByCustomer(userId);
    if (nodes.length > 0) {
      const displayName = interaction.user.tag || interaction.user.username || '';
      if (displayName) {
        this.db.updateCustomerUsername(userId, displayName);
      }
    }
    return nodes;
  }

  _buildAccessDeniedPayload() {
    return buildEphemeralNoticeV2({
      title: '🔒 Chưa Kích Hoạt Gói VPS',
      body: [
        'Tài khoản Discord của bạn hiện **chưa được gán VPS StreamFarming nào** trong hệ thống.',
        'Vui lòng liên hệ Admin để được cấp quyền kích hoạt VPS riêng của bạn.',
      ].join('\n'),
      accentColor: 0xef4444,
    });
  }

  async _handleSlashCommand(interaction) {
    if (interaction.commandName === 'setup-panel') {
      if (!this._requireOwner(interaction)) {
        await interaction.reply(
          buildEphemeralNoticeV2({
            title: '🔒 Chỉ Dành Cho Owner',
            body: 'Lệnh `/setup-panel` chỉ dành cho quản trị viên hệ thống.',
            accentColor: 0xef4444,
          })
        );
        return;
      }

      await interaction.deferReply({ flags: MessageFlags.Ephemeral });
      const result = await this.bot.deployOrUpdatePanel(interaction.channelId, true);
      if (result.ok) {
        await interaction.editReply(
          buildEphemeralNoticeV2({
            title: '✅ Đã Triển Khai Panel Components V2',
            body: `Panel đã được gửi tại <#${result.channelId}> (Message ID: \`${result.messageId}\`).\nBạn có thể chỉnh sửa tiêu đề, ảnh, màu và Emoji trực tiếp trên Web Admin Tab 3.`,
            accentColor: 0x22c55e,
          })
        );
      } else {
        await interaction.editReply(
          buildEphemeralNoticeV2({
            title: '❌ Không Thể Gửi Panel',
            body: result.error || 'Kiểm tra lại quyền gửi tin nhắn của Bot trong kênh này.',
            accentColor: 0xef4444,
          })
        );
      }
      return;
    }

    if (interaction.commandName === 'vps-status') {
      if (!this._requireOwner(interaction)) {
        await interaction.reply(
          buildEphemeralNoticeV2({
            title: '🔒 Chỉ Dành Cho Owner',
            body: 'Lệnh `/vps-status` chỉ dành cho quản trị viên hệ thống.',
            accentColor: 0xef4444,
          })
        );
        return;
      }

      const stats = this.db.getSummaryStats();
      const errNodes = this.db.listVpsNodes({ onlyErrors: true }).slice(0, 10);
      const errSummary =
        errNodes.length > 0
          ? errNodes
              .map(
                (n) =>
                  `- \`${n.vps_tag}\` (**${n.status}**) — <@${n.customer_discord_id}>${n.dm_failed_reason ? ' _(DM Khóa)_' : ''}`
              )
              .join('\n')
          : '_Không có VPS nào đang lỗi._';

      await interaction.reply(
        buildEphemeralNoticeV2({
          title: '📊 Tổng Quan Hệ Thống StreamFarming',
          body: [
            `Tổng: **${stats.total}** • 🟢 Running: **${stats.running}** • 🔴 Token Die: **${stats.tokenDie}** • 🟡 Error: **${stats.error}** • ⚫ Offline: **${stats.offline}**`,
            '',
            '**VPS Cần Chú Ý:**',
            errSummary,
          ].join('\n'),
          accentColor: stats.tokenDie > 0 ? 0xef4444 : 0x22c55e,
        })
      );
    }
  }

  async _handleButton(interaction) {
    const id = interaction.customId;

    // 1. Nút bấm trực tiếp từ Panel chính (4 nút gọn: Đăng Nhập Web | Thay Token | Xem Hạn VPS | Restart)
    if (
      [
        'sf_btn_weblogin',
        'sf_btn_token',
        'sf_btn_expiry',
        'sf_btn_restart',
        'sf_btn_logs',
        'sf_btn_link',
        'sf_btn_renew',
      ].includes(id)
    ) {
      const nodes = this._getCustomerNodesOrReject(interaction);
      if (nodes.length === 0) {
        await interaction.reply(this._buildAccessDeniedPayload());
        return;
      }

      const action = id.replace('sf_btn_', '');
      if (nodes.length > 1) {
        await interaction.reply(buildVpsSelectorPayload({ action, nodes }));
        return;
      }

      await this._dispatchCustomerAction(interaction, action, nodes[0]);
      return;
    }

    // 2. Nút "Đăng Nhập Web (Mail/Pass)" trong DM báo Token Die
    if (id.startsWith('sf_dm_weblogin:')) {
      const vpsTag = id.slice('sf_dm_weblogin:'.length);
      const owned = this.db.getCustomerOwnedVps(vpsTag, interaction.user.id);
      if (!owned) {
        await interaction.reply(this._buildAccessDeniedPayload());
        return;
      }
      await this._executeSendPortalLink(interaction, owned);
      return;
    }

    // 2b. Nút "Thay Token Ngay" trong DM báo Token Die hoặc thẻ Xem Log
    if (id.startsWith('sf_dm_token:')) {
      const vpsTag = id.slice('sf_dm_token:'.length);
      const owned = this.db.getCustomerOwnedVps(vpsTag, interaction.user.id);
      if (!owned) {
        await interaction.reply(this._buildAccessDeniedPayload());
        return;
      }
      await interaction.showModal(buildTokenSwapModal(owned.vps_tag));
      return;
    }

    // 3. Nút tải lại log nhanh
    if (id.startsWith('sf_refresh_logs:')) {
      const vpsTag = id.slice('sf_refresh_logs:'.length);
      const owned = this.db.getCustomerOwnedVps(vpsTag, interaction.user.id);
      if (!owned) {
        await interaction.reply(this._buildAccessDeniedPayload());
        return;
      }
      await this._executeViewLogs(interaction, owned, false);
      return;
    }

    // 4. Nút mở Modal gửi/cập nhật Link quản lý VPS
    if (id.startsWith('sf_open_link_modal:')) {
      const vpsTag = id.slice('sf_open_link_modal:'.length);
      const owned = this.db.getCustomerOwnedVps(vpsTag, interaction.user.id);
      if (!owned) {
        await interaction.reply(this._buildAccessDeniedPayload());
        return;
      }
      await interaction.showModal(buildVpsLinkModal(owned.vps_tag, owned.vps_panel_link));
      return;
    }

    // 5. Nút gửi bản sao Link Tự Gia Hạn VPS về DM cá nhân của khách
    if (id.startsWith('sf_dm_send_renew:')) {
      const vpsTag = id.slice('sf_dm_send_renew:'.length);
      const owned = this.db.getCustomerOwnedVps(vpsTag, interaction.user.id);
      if (!owned) {
        await interaction.reply(this._buildAccessDeniedPayload());
        return;
      }
      await interaction.deferReply({ flags: MessageFlags.Ephemeral });
      const res = await this.notifier.sendRenewLinkDm(owned, { sentBy: 'customer' });
      if (res.ok) {
        await interaction.editReply(
          buildEphemeralNoticeV2({
            title: `📩 Đã Gửi Link Gia Hạn Về DM — ${owned.vps_tag}`,
            body: 'Kiểm tra hộp thư DM riêng từ Bot để mở lại link tự gia hạn VPS bất cứ lúc nào.',
            accentColor: 0x22c55e,
          })
        );
      } else {
        await interaction.editReply(
          buildEphemeralNoticeV2({
            title: `⚠️ Không Thể Gửi DM — ${owned.vps_tag}`,
            body: `${res.error}\nBạn vẫn có thể bấm nút **Mở Link Tự Gia Hạn VPS** ngay trên khung phía trên.`,
            accentColor: 0xf59e0b,
          })
        );
      }
      return;
    }

    // 6. Nút yêu cầu Admin cấp Link Gia Hạn khi VPS chưa được gắn sẵn link
    if (id.startsWith('sf_req_renew_link:')) {
      const vpsTag = id.slice('sf_req_renew_link:'.length);
      const owned = this.db.getCustomerOwnedVps(vpsTag, interaction.user.id);
      if (!owned) {
        await interaction.reply(this._buildAccessDeniedPayload());
        return;
      }
      await this.notifier.notifyOwnerRenewLinkRequest({
        node: owned,
        userTag: interaction.user.tag || interaction.user.username,
      });
      await interaction.reply(
        buildEphemeralNoticeV2({
          title: `🔔 Đã Gửi Yêu Cầu Tới Admin — ${owned.vps_tag}`,
          body: 'Admin đã nhận được thông báo và sẽ gửi link tự gia hạn riêng cho bạn qua DM sớm nhất.',
          accentColor: 0x3b82f6,
        })
      );
    }
  }

  async _handleSelectMenu(interaction) {
    const id = interaction.customId;
    if (!id.startsWith('sf_sel_')) return;

    const action = id.slice('sf_sel_'.length);
    const chosenTag = interaction.values && interaction.values[0];
    const owned = this.db.getCustomerOwnedVps(chosenTag, interaction.user.id);
    if (!owned) {
      await interaction.reply(this._buildAccessDeniedPayload());
      return;
    }

    await this._dispatchCustomerAction(interaction, action, owned);
  }

  async _dispatchCustomerAction(interaction, action, node) {
    if (action === 'weblogin') {
      await this._executeSendPortalLink(interaction, node);
      return;
    }

    if (action === 'token') {
      await interaction.showModal(buildTokenSwapModal(node.vps_tag));
      return;
    }

    if (action === 'logs') {
      await this._executeViewLogs(interaction, node, false);
      return;
    }

    if (action === 'link') {
      await interaction.reply(buildVpsLinkCardPayload(node));
      return;
    }

    if (action === 'expiry') {
      await interaction.reply(buildVpsExpiryCardPayload(node));
      return;
    }

    if (action === 'renew') {
      await interaction.reply(buildVpsExpiryCardPayload(node));
      return;
    }

    if (action === 'restart') {
      await this._executeRestart(interaction, node);
    }
  }

  async _executeSendPortalLink(interaction, node) {
    const ttlMinutes = 30;
    const session = this.db.createPortalSession({
      vpsTag: node.vps_tag,
      customerDiscordId: node.customer_discord_id,
      ttlMinutes,
      createdBy: `customer:${node.customer_discord_id}`,
    });
    const base = String(this.config.publicHubUrl || '').trim().replace(/\/+$/, '');
    const portalUrl = `${base}/portal?t=${encodeURIComponent(session.token)}`;
    const isLocalHub = /localhost|127\.0\.0\.1/i.test(base);

    await interaction.reply(
      buildPortalLoginCardPayload({
        node,
        portalUrl,
        ttlMinutes,
        isLocalHub,
        ephemeral: true,
      })
    );
  }

  async _executeViewLogs(interaction, node, useUpdate = false) {
    if (useUpdate) {
      await interaction.deferUpdate();
    } else {
      await interaction.deferReply({ flags: MessageFlags.Ephemeral });
    }

    if (!this.hub.isAgentOnline(node.vps_tag)) {
      const payload = buildLogsCardPayload({
        node,
        status: 'OFFLINE',
        lines: [],
        offline: true,
      });
      await interaction.editReply(payload);
      return;
    }

    const res = await this.hub.fetchLogsFromVps(node.vps_tag, 35);
    if (!res.ok) {
      const payload = buildLogsCardPayload({
        node,
        status: res.offline ? 'OFFLINE' : node.status,
        lines: [],
        offline: Boolean(res.offline),
      });
      if (!res.offline) {
        await interaction.editReply(
          buildEphemeralNoticeV2({
            title: `⚠️ Không Thể Lấy Log — ${node.vps_tag}`,
            body: res.error || 'VPS không phản hồi yêu cầu xem log.',
            accentColor: 0xf59e0b,
          })
        );
        return;
      }
      await interaction.editReply(payload);
      return;
    }

    const freshNode = this.db.getVpsByTag(node.vps_tag) || node;
    await interaction.editReply(
      buildLogsCardPayload({
        node: freshNode,
        status: res.status,
        lines: res.lines,
        telemetry: res.telemetry,
        offline: false,
      })
    );
  }

  async _executeRestart(interaction, node) {
    const cooldownKey = `${interaction.user.id}:${node.vps_tag}`;
    const cooldownMs = this.config.restartCooldownSeconds * 1000;
    const now = Date.now();
    const lastUsed = this.restartCooldowns.get(cooldownKey) || 0;

    if (now - lastUsed < cooldownMs) {
      const remainSec = Math.ceil((cooldownMs - (now - lastUsed)) / 1000);
      await interaction.reply(
        buildEphemeralNoticeV2({
          title: '⏳ Vui Lòng Chờ Cooldown',
          body: `Bạn vừa khởi động lại VPS **\`${node.vps_tag}\`**. Vui lòng đợi thêm **${remainSec} giây** để tránh làm nặng VPS.`,
          accentColor: 0xf59e0b,
        })
      );
      return;
    }

    await interaction.deferReply({ ephemeral: true });

    if (!this.hub.isAgentOnline(node.vps_tag)) {
      await interaction.editReply(
        buildEphemeralNoticeV2({
          title: `⚫ VPS Mất Kết Nối — ${node.vps_tag}`,
          body: 'VPS hiện đang mất kết nối (OFFLINE), vui lòng liên hệ Admin để kiểm tra nguồn VPS.',
          accentColor: 0xef4444,
        })
      );
      return;
    }

    this.restartCooldowns.set(cooldownKey, now);
    const res = await this.hub.controlVpsProcess(
      node.vps_tag,
      'restart',
      `customer:${interaction.user.id}`
    );

    if (res.ok) {
      await interaction.editReply(
        buildEphemeralNoticeV2({
          title: `✅ Đã Khởi Động Lại — ${node.vps_tag}`,
          body: `${res.message}\nTool đang tự đăng nhập lại. Bạn có thể bấm **⏳ Xem Hạn VPS** sau vài giây để kiểm tra trạng thái.`,
        })
      );
    } else {
      await interaction.editReply(
        buildEphemeralNoticeV2({
          title: `❌ Restart Thất Bại — ${node.vps_tag}`,
          body: res.error || 'Không thể khởi động lại tool trên VPS.',
          accentColor: 0xef4444,
        })
      );
    }
  }

  async _handleModalSubmit(interaction) {
    const id = interaction.customId;

    if (id.startsWith('sf_modal_token:')) {
      const vpsTag = id.slice('sf_modal_token:'.length);
      const owned = this.db.getCustomerOwnedVps(vpsTag, interaction.user.id);
      if (!owned) {
        await interaction.reply(this._buildAccessDeniedPayload());
        return;
      }

      const rawMain = interaction.fields.getTextInputValue('main_token');
      const rawAlt = interaction.fields.getTextInputValue('alt_token') || '';

      const mainCheck = validateTokenCandidate(rawMain);
      if (!mainCheck.ok) {
        await interaction.reply(
          buildEphemeralNoticeV2({
            title: '⚠️ Token Không Hợp Lệ',
            body: mainCheck.error,
            accentColor: 0xf59e0b,
          })
        );
        return;
      }

      let validAlt = '';
      if (rawAlt.trim()) {
        const altCheck = validateTokenCandidate(rawAlt);
        if (!altCheck.ok) {
          await interaction.reply(
            buildEphemeralNoticeV2({
              title: '⚠️ ALT_TOKEN Không Hợp Lệ',
              body: altCheck.error,
              accentColor: 0xf59e0b,
            })
          );
          return;
        }
        validAlt = altCheck.value;
      }

      await interaction.deferReply({ flags: MessageFlags.Ephemeral });

      if (!this.hub.isAgentOnline(owned.vps_tag)) {
        await interaction.editReply(
          buildEphemeralNoticeV2({
            title: `⚫ VPS Mất Kết Nối — ${owned.vps_tag}`,
            body: 'VPS hiện đang mất kết nối (OFFLINE), không thể ghi Token lúc này. Vui lòng liên hệ Admin.',
            accentColor: 0xef4444,
          })
        );
        return;
      }

      const res = await this.hub.updateTokenOnVps(owned.vps_tag, {
        mainToken: mainCheck.value,
        altToken: validAlt,
        actor: `customer:${interaction.user.id}`,
      });

      if (res.ok) {
        await interaction.editReply(
          buildEphemeralNoticeV2({
            title: `✅ Cập Nhật Token Thành Công — ${owned.vps_tag}`,
            body: [
              res.message,
              res.accountTag ? `- **Tài khoản:** \`${res.accountTag}\`` : null,
              '- Session cũ đã được dọn sạch và tool đã tự khởi động lại trên VPS riêng của bạn.',
            ]
              .filter(Boolean)
              .join('\n'),
            accentColor: 0x22c55e,
          })
        );
      } else {
        await interaction.editReply(
          buildEphemeralNoticeV2({
            title: `❌ Cập Nhật Token Thất Bại — ${owned.vps_tag}`,
            body: res.error || 'VPS báo lỗi khi áp dụng Token mới. Kiểm tra lại Token hoặc bấm Xem Log.',
            accentColor: 0xef4444,
          })
        );
      }
      return;
    }

    if (id.startsWith('sf_modal_link:')) {
      const vpsTag = id.slice('sf_modal_link:'.length);
      const owned = this.db.getCustomerOwnedVps(vpsTag, interaction.user.id);
      if (!owned) {
        await interaction.reply(this._buildAccessDeniedPayload());
        return;
      }

      const rawLink = interaction.fields.getTextInputValue('vps_panel_link');
      const linkCheck = validateHttpUrl(rawLink, false);
      if (!linkCheck.ok) {
        await interaction.reply(
          buildEphemeralNoticeV2({
            title: '⚠️ Link Quản Lý VPS Không Hợp Lệ',
            body: linkCheck.error,
            accentColor: 0xf59e0b,
          })
        );
        return;
      }

      const updated = this.db.updateCustomerVpsLink(
        owned.vps_tag,
        interaction.user.id,
        linkCheck.value
      );

      if (!updated) {
        await interaction.reply(this._buildAccessDeniedPayload());
        return;
      }

      await this.notifier.notifyOwnerCustomerLink({
        node: updated,
        userTag: interaction.user.tag || interaction.user.username,
        newLink: linkCheck.value,
      });

      await interaction.reply(
        buildEphemeralNoticeV2({
          title: `✅ Đã Lưu Link Quản Lý VPS — ${updated.vps_tag}`,
          body: `Link của bạn đã được lưu vào hồ sơ VPS và thông báo ngay tới Owner:\n> ${linkCheck.value}`,
          accentColor: 0x22c55e,
        })
      );
    }
  }
}

module.exports = { InteractionHandler };
