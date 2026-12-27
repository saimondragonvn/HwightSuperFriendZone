'use strict';

const {
  ActionRowBuilder,
  ButtonBuilder,
  ButtonStyle,
  ContainerBuilder,
  MediaGalleryBuilder,
  MediaGalleryItemBuilder,
  MessageFlags,
  ModalBuilder,
  SectionBuilder,
  SeparatorBuilder,
  SeparatorSpacingSize,
  StringSelectMenuBuilder,
  StringSelectMenuOptionBuilder,
  TextDisplayBuilder,
  TextInputBuilder,
  TextInputStyle,
  ThumbnailBuilder,
} = require('discord.js');

const {
  parseHexColor,
  validateHttpUrl,
  redactSecrets,
  formatVnTimestamp,
  computeDaysUntilExpiry,
  formatExpiryVn,
} = require('../utils/security');

const MAX_V2_TEXT_BUDGET = 3600;

const STATUS_META = {
  RUNNING: { emoji: '🟢', label: 'Đang chạy', color: 0x22c55e },
  TOKEN_DIE: { emoji: '🔴', label: 'Token Die', color: 0xef4444 },
  ERROR: { emoji: '🟡', label: 'Đang lỗi', color: 0xf59e0b },
  STOPPED: { emoji: '⚪', label: 'Đã tạm dừng', color: 0x71717a },
  OFFLINE: { emoji: '⚫', label: 'Mất kết nối (Offline)', color: 0x52525b },
};

function getStatusMeta(status) {
  return STATUS_META[String(status || '').toUpperCase()] || STATUS_META.OFFLINE;
}

function parseButtonEmoji(raw) {
  const val = String(raw || '').trim();
  if (!val) return undefined;

  const customMatch = val.match(/^<(a)?:([a-zA-Z0-9_]{1,32}):(\d{17,21})>$/);
  if (customMatch) {
    return {
      animated: Boolean(customMatch[1]),
      name: customMatch[2],
      id: customMatch[3],
    };
  }

  if (/^\d{17,21}$/.test(val)) {
    return { id: val };
  }

  // Unicode emoji ngắn gọn (tránh text quá dài gây lỗi Discord API 50035)
  if (val.length <= 16 && !/[a-zA-Z0-9<>:]/.test(val)) {
    return val;
  }

  return undefined;
}

function safeTruncate(text, maxLen = MAX_V2_TEXT_BUDGET) {
  const str = String(text || '');
  if (str.length <= maxLen) return str;
  return `${str.slice(0, Math.max(0, maxLen - 16))}\n... (đã cắt bớt)`;
}

function formatDuration(sec) {
  const total = Math.max(0, Math.floor(Number(sec) || 0));
  const d = Math.floor(total / 86400);
  const h = Math.floor((total % 86400) / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (d > 0) return `${d}d ${h}h ${m}m`;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function makeButton({ customId, label, emoji, style, url, disabled = false }) {
  const btn = new ButtonBuilder()
    .setLabel(String(label || 'Action').slice(0, 80))
    .setStyle(style)
    .setDisabled(Boolean(disabled));

  if (style === ButtonStyle.Link && url) {
    btn.setURL(url);
  } else {
    btn.setCustomId(customId);
  }

  const parsedEmoji = parseButtonEmoji(emoji);
  if (parsedEmoji) {
    btn.setEmoji(parsedEmoji);
  }
  return btn;
}

function applyOptionalAccent(container, colorValue) {
  if (typeof colorValue === 'number' && !Number.isNaN(colorValue)) {
    container.setAccentColor(colorValue);
  }
  return container;
}

function buildMainPanelPayload(panelConfig) {
  const accentColor = parseHexColor(panelConfig.accent_color, null);
  const title = safeTruncate(panelConfig.title || 'StreamFarming VPS Control', 120);
  const description = safeTruncate(
    panelConfig.description || 'Quản lý VPS StreamFarming cô lập của bạn bằng các nút bên dưới.',
    600
  );
  const footerText = safeTruncate(panelConfig.footer_text || '', 160);

  const bannerCheck = validateHttpUrl(panelConfig.banner_url, true);
  const thumbCheck = validateHttpUrl(panelConfig.thumbnail_url, true);

  const container = applyOptionalAccent(new ContainerBuilder(), accentColor);

  if (bannerCheck.ok && bannerCheck.value) {
    container.addMediaGalleryComponents(
      new MediaGalleryBuilder().addItems(
        new MediaGalleryItemBuilder().setURL(bannerCheck.value)
      )
    );
  }

  const headerMarkdown = `### ${title}\n${description}`;
  if (thumbCheck.ok && thumbCheck.value) {
    container.addSectionComponents(
      new SectionBuilder()
        .addTextDisplayComponents(new TextDisplayBuilder().setContent(headerMarkdown))
        .setThumbnailAccessory(new ThumbnailBuilder().setURL(thumbCheck.value))
    );
  } else {
    container.addTextDisplayComponents(new TextDisplayBuilder().setContent(headerMarkdown));
  }

  container.addSeparatorComponents(
    new SeparatorBuilder().setSpacing(SeparatorSpacingSize.Small).setDivider(true)
  );

  // Full trong suốt tối giản: 4 nút gọn đẹp trên 1 hàng (Đăng Nhập Web | Thay Token | Xem Hạn VPS | Restart)
  const row = new ActionRowBuilder().addComponents(
    makeButton({
      customId: 'sf_btn_weblogin',
      label: panelConfig.btn_weblogin_label || 'Đăng Nhập Web',
      emoji: panelConfig.btn_weblogin_emoji || '🌐',
      style: ButtonStyle.Secondary,
    }),
    makeButton({
      customId: 'sf_btn_token',
      label: panelConfig.btn_token_label || 'Thay Token',
      emoji: panelConfig.btn_token_emoji || '🔑',
      style: ButtonStyle.Secondary,
    }),
    makeButton({
      customId: 'sf_btn_expiry',
      label: panelConfig.btn_renew_label || 'Xem Hạn VPS',
      emoji: panelConfig.btn_renew_emoji || '⏳',
      style: ButtonStyle.Secondary,
    }),
    makeButton({
      customId: 'sf_btn_restart',
      label: panelConfig.btn_restart_label || 'Restart',
      emoji: panelConfig.btn_restart_emoji || '🔄',
      style: ButtonStyle.Secondary,
    })
  );

  container.addActionRowComponents(row);

  if (footerText) {
    container.addTextDisplayComponents(new TextDisplayBuilder().setContent(`-# ${footerText}`));
  }

  return {
    flags: MessageFlags.IsComponentsV2,
    components: [container],
  };
}

function buildEphemeralNoticeV2({
  title,
  body,
  footer = '',
  actionRows = [],
  ephemeral = true,
}) {
  const container = new ContainerBuilder();
  const content = safeTruncate(`### ${title}\n${body}`, MAX_V2_TEXT_BUDGET);
  container.addTextDisplayComponents(new TextDisplayBuilder().setContent(content));

  if (Array.isArray(actionRows) && actionRows.length > 0) {
    container.addSeparatorComponents(
      new SeparatorBuilder().setSpacing(SeparatorSpacingSize.Small).setDivider(true)
    );
    for (const row of actionRows) {
      container.addActionRowComponents(row);
    }
  }

  if (footer) {
    container.addTextDisplayComponents(
      new TextDisplayBuilder().setContent(`-# ${safeTruncate(footer, 160)}`)
    );
  }

  const flags = ephemeral
    ? MessageFlags.IsComponentsV2 | MessageFlags.Ephemeral
    : MessageFlags.IsComponentsV2;

  return {
    flags,
    components: [container],
  };
}

function buildTokenDieDmPayload({ vpsTag, detectedAt = new Date(), reason = '' }) {
  const safeReason = redactSecrets(reason || 'Token không hợp lệ hoặc đã hết hạn (HTTP 401 / 4004).').slice(
    0,
    240
  );
  const timeStr = formatVnTimestamp(detectedAt);

  const container = new ContainerBuilder();
  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent(
      safeTruncate(
        [
          `### ⚠️ Cảnh Báo Token Die — \`${vpsTag}\``,
          `Hệ thống phát hiện Token Discord trên VPS **\`${vpsTag}\`** đã bị lỗi hoặc hết hạn.`,
          `- **Thời điểm phát hiện:** \`${timeStr}\``,
          `- **Chi tiết:** ${safeReason}`,
        ].join('\n'),
        1500
      )
    )
  );

  container.addSeparatorComponents(
    new SeparatorBuilder().setSpacing(SeparatorSpacingSize.Small).setDivider(true)
  );

  container.addActionRowComponents(
    new ActionRowBuilder().addComponents(
      makeButton({
        customId: `sf_dm_weblogin:${vpsTag}`,
        label: 'Đăng Nhập Web (Mail/Pass)',
        emoji: '🌐',
        style: ButtonStyle.Secondary,
      }),
      makeButton({
        customId: `sf_dm_token:${vpsTag}`,
        label: 'Thay Token Ngay',
        emoji: '🔑',
        style: ButtonStyle.Secondary,
      }),
      makeButton({
        customId: `sf_refresh_logs:${vpsTag}`,
        label: 'Xem Log VPS',
        emoji: '📜',
        style: ButtonStyle.Secondary,
      })
    )
  );

  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent(
      '-# Tool đã tạm dừng tự động để bảo vệ tài khoản. Bấm nút trên để cập nhật Token mới ngay.'
    )
  );

  return {
    flags: MessageFlags.IsComponentsV2,
    components: [container],
  };
}

function buildVpsSelectorPayload({ action, nodes }) {
  const actionTitles = {
    weblogin: '🌐 Chọn VPS Cần Đăng Nhập Web',
    token: '🔑 Chọn VPS Cần Thay Token',
    expiry: '⏳ Chọn VPS Cần Xem Hạn',
    restart: '🔄 Chọn VPS Cần Khởi Động Lại',
  };

  const options = nodes.slice(0, 25).map((node) => {
    const meta = getStatusMeta(node.status);
    const descParts = [meta.label];
    if (node.account_tag) descParts.push(node.account_tag);
    if (node.notes) descParts.push(node.notes);
    return new StringSelectMenuOptionBuilder()
      .setLabel(node.vps_tag)
      .setValue(node.vps_tag)
      .setEmoji(meta.emoji)
      .setDescription(descParts.join(' • ').slice(0, 95));
  });

  const select = new StringSelectMenuBuilder()
    .setCustomId(`sf_sel_${action}`)
    .setPlaceholder('Chọn đúng mã VPS của bạn...')
    .addOptions(options);

  return buildEphemeralNoticeV2({
    title: actionTitles[action] || 'Chọn VPS của bạn',
    body: `Bạn đang được cấp quyền quản lý **${nodes.length} VPS**. Chọn 1 VPS bên dưới để tiếp tục:`,
    accentColor: 0x5865f2,
    actionRows: [new ActionRowBuilder().addComponents(select)],
  });
}

function buildTokenSwapModal(vpsTag) {
  const modal = new ModalBuilder()
    .setCustomId(`sf_modal_token:${vpsTag}`)
    .setTitle(`Thay Token — ${vpsTag}`.slice(0, 45));

  // Lưu ý giới hạn Discord Modal: setLabel tối đa 45 ký tự, setPlaceholder tối đa 100 ký tự
  const mainTokenInput = new TextInputBuilder()
    .setCustomId('main_token')
    .setLabel('Token Discord mới (MAIN_TOKEN)')
    .setPlaceholder('Dán MAIN_TOKEN mới vào đây (tự ẩn & ghi riêng vào VPS của bạn)...')
    .setStyle(TextInputStyle.Short)
    .setRequired(true)
    .setMinLength(30)
    .setMaxLength(200);

  const altTokenInput = new TextInputBuilder()
    .setCustomId('alt_token')
    .setLabel('ALT_TOKEN mới (bỏ trống nếu không đổi)')
    .setPlaceholder('Chỉ điền khi VPS bật chế độ Go Live có ALT_TOKEN')
    .setStyle(TextInputStyle.Short)
    .setRequired(false)
    .setMaxLength(200);

  modal.addComponents(
    new ActionRowBuilder().addComponents(mainTokenInput),
    new ActionRowBuilder().addComponents(altTokenInput)
  );
  return modal;
}

function buildVpsLinkModal(vpsTag, currentLink = '') {
  const modal = new ModalBuilder()
    .setCustomId(`sf_modal_link:${vpsTag}`)
    .setTitle(`Link Quản Lý VPS — ${vpsTag}`.slice(0, 45));

  const linkInput = new TextInputBuilder()
    .setCustomId('vps_panel_link')
    .setLabel('Đường dẫn Link quản lý VPS (http/https)')
    .setPlaceholder('https://panel.nhacungcapvps.vn/...')
    .setStyle(TextInputStyle.Short)
    .setRequired(true)
    .setMaxLength(500);

  if (currentLink) {
    linkInput.setValue(String(currentLink).slice(0, 500));
  }

  modal.addComponents(new ActionRowBuilder().addComponents(linkInput));
  return modal;
}

function buildLogsCardPayload({ node, status, lines = [], telemetry = null, offline = false }) {
  const meta = getStatusMeta(status || node.status);
  const ramUsed = telemetry?.ramUsedMb ?? node.ram_used_mb ?? 0;
  const ramTotal = telemetry?.ramTotalMb ?? node.ram_total_mb ?? 0;
  const cpu = telemetry?.cpuPercent ?? node.cpu_percent ?? 0;
  const uptime = formatDuration(telemetry?.uptimeSec ?? node.uptime_sec ?? 0);

  const summary = [
    `**Trạng thái:** ${meta.emoji} ${meta.label}`,
    `**Tài nguyên:** RAM \`${Math.round(ramUsed)}/${Math.round(ramTotal)} MB\` • CPU \`${Number(cpu).toFixed(1)}%\` • Uptime \`${uptime}\``,
  ];

  if (node.account_tag) {
    summary.push(`**Tài khoản đang treo:** \`${node.account_tag}\``);
  }

  let logSection = '';
  if (offline) {
    const errAt = node.last_error_at ? formatVnTimestamp(node.last_error_at) : 'Chưa rõ';
    logSection = `\n> ⚠️ **VPS hiện đang mất kết nối (OFFLINE), vui lòng liên hệ Admin.**\n> Lỗi gần nhất (${errAt}): \`${redactSecrets(node.last_error || 'Không có dữ liệu').slice(0, 180)}\``;
  } else {
    const cleanLines = (lines || []).map((l) => redactSecrets(String(l)).replace(/```/g, "'''"));
    let joined = cleanLines.join('\n').trim();
    if (!joined) {
      joined = '(Chưa có dòng log nào mới từ tiến trình StreamFarming)';
    }
    // Chừa dư ngân sách an toàn dưới 4000 ký tự của Components V2
    const maxLogChars = 2700;
    if (joined.length > maxLogChars) {
      joined = `...(đã ẩn phần đầu)\n${joined.slice(-maxLogChars)}`;
    }
    logSection = `\n\`\`\`log\n${joined}\n\`\`\``;
  }

  const row = new ActionRowBuilder().addComponents(
    makeButton({
      customId: `sf_refresh_logs:${node.vps_tag}`,
      label: 'Tải Lại Log',
      emoji: '🔄',
      style: ButtonStyle.Secondary,
    }),
    makeButton({
      customId: `sf_dm_token:${node.vps_tag}`,
      label: 'Thay Token',
      emoji: '🔑',
      style: ButtonStyle.Secondary,
    })
  );

  return buildEphemeralNoticeV2({
    title: `📜 Nhật Ký Hoạt Động — ${node.vps_tag}`,
    body: `${summary.join('\n')}${logSection}`,
    accentColor: meta.color,
    footer: 'Mọi chuỗi Token nhạy cảm đều được che ẩn tự động trước khi hiển thị.',
    actionRows: [row],
  });
}

function buildVpsLinkCardPayload(node) {
  const linkCheck = validateHttpUrl(node.vps_panel_link, true);
  const hasValidLink = linkCheck.ok && Boolean(linkCheck.value);
  const buttons = [];

  if (hasValidLink) {
    buttons.push(
      makeButton({
        label: 'Mở Link Quản Lý VPS',
        emoji: '🌐',
        style: ButtonStyle.Link,
        url: linkCheck.value,
      })
    );
  }

  buttons.push(
    makeButton({
      customId: `sf_open_link_modal:${node.vps_tag}`,
      label: hasValidLink ? 'Cập Nhật Link VPS' : 'Gửi Link Quản Lý VPS',
      emoji: '📝',
      style: ButtonStyle.Secondary,
    })
  );

  const bodyLines = hasValidLink
    ? [
        `Hồ sơ VPS **\`${node.vps_tag}\`** đã có sẵn Link quản lý:`,
        `> ${linkCheck.value}`,
        '',
        'Bạn có thể bấm **Mở Link Quản Lý VPS** hoặc **Cập Nhật Link VPS** để gửi link mới cho Admin.',
      ]
    : [
        `VPS **\`${node.vps_tag}\`** hiện **chưa lưu Link quản lý VPS**.`,
        'Bấm nút **Gửi Link Quản Lý VPS** bên dưới để dán link quản lý — hệ thống sẽ lưu thẳng vào hồ sơ VPS và thông báo cho Owner.',
      ];

  return buildEphemeralNoticeV2({
    title: `🔗 Link Quản Lý VPS — ${node.vps_tag}`,
    body: bodyLines.join('\n'),
    accentColor: 0x3b82f6,
    actionRows: [new ActionRowBuilder().addComponents(...buttons)],
  });
}

function formatExpiryStatusText(expiresAt) {
  if (!expiresAt) return '';
  const vnDate = formatExpiryVn(expiresAt);
  const days = computeDaysUntilExpiry(expiresAt);
  if (days === null) return vnDate;
  if (days < 0) return `\`${vnDate}\` (**Đã quá hạn ${Math.abs(days)} ngày**)`;
  if (days === 0) return `\`${vnDate}\` (**Hết hạn hôm nay!**)`;
  if (days <= 3) return `\`${vnDate}\` (**Sắp hết hạn — còn ${days} ngày**)`;
  return `\`${vnDate}\` (Còn ${days} ngày)`;
}

function buildVpsExpiryCardPayload(node) {
  const meta = getStatusMeta(node.status);
  const expiryLine = formatExpiryStatusText(node.expires_at);
  const uptime = formatDuration(node.uptime_sec || 0);

  const lines = [
    `- **Trạng thái VPS:** ${meta.emoji} ${meta.label}`,
    expiryLine
      ? `- **Hạn sử dụng VPS:** ${expiryLine}`
      : '- **Hạn sử dụng VPS:** `Chưa cập nhật` _(liên hệ Admin để kiểm tra ngày hết hạn)_',
    node.account_tag ? `- **Tài khoản đang treo:** \`${node.account_tag}\`` : null,
    node.status === 'RUNNING' ? `- **Thời gian chạy liên tục:** \`${uptime}\`` : null,
    node.notes ? `- **Ghi chú gói:** ${node.notes}` : null,
  ].filter(Boolean);

  return buildEphemeralNoticeV2({
    title: `⏳ Thông Tin & Hạn VPS — ${node.vps_tag}`,
    body: lines.join('\n'),
    footer: 'Khi gần đến hạn gia hạn VPS, vui lòng nhắn trực tiếp cho Admin để gia hạn nhanh.',
  });
}

function buildRenewLinkCardPayload(node) {
  const linkCheck = validateHttpUrl(node.vps_renew_link, true);
  const hasValidLink = linkCheck.ok && Boolean(linkCheck.value);
  const expiryLine = formatExpiryStatusText(node.expires_at);
  const buttons = [];

  if (hasValidLink) {
    buttons.push(
      makeButton({
        label: 'Mở Link Tự Gia Hạn VPS',
        emoji: '💳',
        style: ButtonStyle.Link,
        url: linkCheck.value,
      }),
      makeButton({
        customId: `sf_dm_send_renew:${node.vps_tag}`,
        label: 'Gửi Link Này Về DM Của Tôi',
        emoji: '📩',
        style: ButtonStyle.Secondary,
      })
    );
  } else {
    buttons.push(
      makeButton({
        customId: `sf_req_renew_link:${node.vps_tag}`,
        label: 'Yêu Cầu Admin Gửi Link Gia Hạn',
        emoji: '🔔',
        style: ButtonStyle.Secondary,
      })
    );
  }

  const bodyLines = hasValidLink
    ? [
        `Link tự gia hạn riêng dành cho VPS **\`${node.vps_tag}\`** của bạn:`,
        `> ${linkCheck.value}`,
        expiryLine ? `- **Hạn VPS:** ${expiryLine}` : null,
        node.notes ? `- **Ghi chú gói:** ${node.notes}` : null,
        '',
        'Mở link trên rồi bấm **Gửi Yêu Cầu Gia Hạn** (nếu dùng trang `vps.info.vn`), hoặc bấm **Gửi Link Này Về DM** để lưu lại.',
      ].filter((x) => x !== null)
    : [
        `VPS **\`${node.vps_tag}\`** hiện **chưa được gắn Link tự gia hạn riêng**.`,
        expiryLine ? `- **Hạn VPS:** ${expiryLine}` : null,
        'Bấm nút **Yêu Cầu Admin Gửi Link Gia Hạn** bên dưới để hệ thống báo ngay cho Owner cấp link riêng cho bạn.',
      ].filter((x) => x !== null);

  return buildEphemeralNoticeV2({
    title: `💳 Tự Gia Hạn VPS — ${node.vps_tag}`,
    body: bodyLines.join('\n'),
    accentColor: hasValidLink ? 0x22c55e : 0xf59e0b,
    footer: 'Link riêng cho VPS của bạn — tuyệt đối không chia sẻ ra ngoài để tránh lộ quyền quản lý VPS.',
    actionRows: [new ActionRowBuilder().addComponents(...buttons)],
  });
}

function buildRenewLinkDmPayload({ node, note = '', sentBy = 'admin' }) {
  const linkCheck = validateHttpUrl(node.vps_renew_link, false);
  const safeNote = redactSecrets(note || node.notes || '').slice(0, 220);
  const expiryLine = formatExpiryStatusText(node.expires_at);

  const introLine =
    sentBy === 'customer'
      ? `Theo yêu cầu của bạn, đây là link tự gia hạn riêng cho VPS **\`${node.vps_tag}\`**:`
      : sentBy === 'auto_reminder'
      ? `⏰ **Nhắc gia hạn tự động:** VPS **\`${node.vps_tag}\`** của bạn sắp đến hạn! Hãy mở link riêng bên dưới để tự gia hạn tránh gián đoạn treo tool:`
      : `Admin gửi bạn link tự gia hạn riêng cho VPS **\`${node.vps_tag}\`** để tránh gián đoạn treo tool:`;

  const container = new ContainerBuilder();
  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent(
      safeTruncate(
        [
          `### 💳 Link Tự Gia Hạn VPS Riêng — \`${node.vps_tag}\``,
          introLine,
          `> ${linkCheck.ok ? linkCheck.value : node.vps_renew_link}`,
          expiryLine ? `- **Hạn VPS:** ${expiryLine}` : null,
          safeNote ? `- **Ghi chú:** ${safeNote}` : null,
          `- **Thời gian gửi:** \`${formatVnTimestamp(new Date())}\``,
        ]
          .filter(Boolean)
          .join('\n'),
        1500
      )
    )
  );

  if (linkCheck.ok) {
    container.addSeparatorComponents(
      new SeparatorBuilder().setSpacing(SeparatorSpacingSize.Small).setDivider(true)
    );
    container.addActionRowComponents(
      new ActionRowBuilder().addComponents(
        makeButton({
          label: 'Mở Link Tự Gia Hạn VPS Ngay',
          emoji: '💳',
          style: ButtonStyle.Link,
          url: linkCheck.value,
        })
      )
    );
  }

  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent(
      '-# Link riêng cho VPS của bạn (mở link → bấm Gửi Yêu Cầu Gia Hạn). Tuyệt đối không chia sẻ ra ngoài.'
    )
  );

  return {
    flags: MessageFlags.IsComponentsV2,
    components: [container],
  };
}

function buildOwnerBootDmPayload({ hubUrl, dashboardPath = '', adminKey, generated }) {
  const cleanUrl = String(hubUrl || '').replace(/\/+$/, '');
  const webAdminUrl = `${cleanUrl}${dashboardPath || ''}`;
  const validLink = validateHttpUrl(webAdminUrl, false);

  const container = new ContainerBuilder();
  container.addTextDisplayComponents(
    new TextDisplayBuilder().setContent(
      [
        '### 🛡️ StreamFarming Central Host Đã Khởi Động',
        `- **Web Admin URL:** \`${webAdminUrl}\``,
        `- **VPS Hub URL:** \`${cleanUrl}\``,
        `- **Admin Key (${generated ? 'Tự sinh phiên này' : 'Từ .env'}):** ||\`${adminKey}\`||`,
        `- **Thời gian:** \`${formatVnTimestamp(new Date())}\``,
      ].join('\n')
    )
  );

  if (validLink.ok) {
    container.addSeparatorComponents(
      new SeparatorBuilder().setSpacing(SeparatorSpacingSize.Small).setDivider(true)
    );
    container.addActionRowComponents(
      new ActionRowBuilder().addComponents(
        makeButton({
          label: 'Mở Web Admin Dashboard',
          emoji: '🖥️',
          style: ButtonStyle.Link,
          url: validLink.value,
        })
      )
    );
  }

  return {
    flags: MessageFlags.IsComponentsV2,
    components: [container],
  };
}

function buildPortalLoginCardPayload({ node, portalUrl, ttlMinutes = 30, isLocalHub = false, ephemeral = true }) {
  const linkCheck = validateHttpUrl(portalUrl, false);
  const buttons = [];
  if (linkCheck.ok) {
    buttons.push(
      makeButton({
        label: 'Quét Mã QR Đăng Nhập',
        emoji: '📱',
        style: ButtonStyle.Link,
        url: linkCheck.value,
      })
    );
  }
  buttons.push(
    makeButton({
      customId: `sf_dm_token:${node.vps_tag}`,
      label: 'Dán Token Thủ Công',
      emoji: '🔑',
      style: ButtonStyle.Secondary,
    })
  );

  const lines = [
    `Bấm nút bên dưới để mở **cổng đăng nhập riêng** cho VPS **\`${node.vps_tag}\`** (hạn **${ttlMinutes} phút**):`,
    '- **Khuyên dùng: Quét mã QR bằng App Discord trên điện thoại** (giống đăng nhập Discord chính thức — **không cần nhập mật khẩu, không CAPTCHA, hạn chế Reset Pass**!).',
    '- Hỗ trợ dự phòng: **Dán Token thủ công** ngay trong trang (hoặc nút bên dưới).',
    '- Toàn bộ phiên QR chạy **thẳng trên IP VPS của bạn** và tự xóa khóa mã hóa ngay sau khi đăng nhập xong.',
    isLocalHub
      ? '\n> ⚠️ **Lưu ý Admin:** `PUBLIC_HUB_URL` đang là `localhost/127.0.0.1` nên khách ngoài Internet chưa mở được link này — hãy cấu hình domain/tunnel công khai.'
      : null,
  ].filter(Boolean);

  return buildEphemeralNoticeV2({
    title: `📱 Đăng Nhập QR Discord — ${node.vps_tag}`,
    body: lines.join('\n'),
    footer: 'Tuyệt đối không gửi link tạm này cho người khác. Quá 30 phút link tự vô hiệu.',
    actionRows: [new ActionRowBuilder().addComponents(...buttons)],
    ephemeral,
  });
}

module.exports = {
  getStatusMeta,
  parseButtonEmoji,
  formatDuration,
  buildMainPanelPayload,
  buildEphemeralNoticeV2,
  buildTokenDieDmPayload,
  buildVpsSelectorPayload,
  buildTokenSwapModal,
  buildVpsLinkModal,
  buildLogsCardPayload,
  buildVpsLinkCardPayload,
  buildVpsExpiryCardPayload,
  buildRenewLinkCardPayload,
  buildRenewLinkDmPayload,
  buildPortalLoginCardPayload,
  buildOwnerBootDmPayload,
};
