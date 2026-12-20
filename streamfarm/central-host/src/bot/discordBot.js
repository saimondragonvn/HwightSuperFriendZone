'use strict';

const {
  ChannelType,
  Client,
  GatewayIntentBits,
  Partials,
  REST,
  Routes,
  SlashCommandBuilder,
} = require('discord.js');

const { buildMainPanelPayload } = require('./panelV2');
const { DmNotifier } = require('./dmNotifier');
const { InteractionHandler } = require('./interactionHandler');

class DiscordBotService {
  constructor({ db, hub, config }) {
    this.db = db;
    this.hub = hub;
    this.config = config;

    this.client = new Client({
      intents: [
        GatewayIntentBits.Guilds,
        GatewayIntentBits.GuildEmojisAndStickers,
      ],
      partials: [Partials.Channel],
    });

    this.notifier = new DmNotifier({
      client: this.client,
      db: this.db,
      hub: this.hub,
      config: this.config,
    });

    this.interactions = new InteractionHandler({
      bot: this,
      db: this.db,
      hub: this.hub,
      notifier: this.notifier,
      config: this.config,
    });

    this.hub.setTokenDieHandler((node, reason) => this.notifier.notifyTokenDie(node, reason));

    this.client.on('interactionCreate', (interaction) => {
      void this.interactions.handle(interaction);
    });

    this.client.on('error', (err) => {
      console.error('[DiscordBot] Client error:', err.message);
    });

    this.renewSweepStartupTimer = null;
    this.renewSweepInterval = null;
  }

  isReady() {
    return Boolean(this.client && this.client.isReady());
  }

  getBotInfo() {
    if (!this.isReady()) {
      return {
        ready: false,
        tag: '',
        id: '',
        guildCount: 0,
      };
    }
    return {
      ready: true,
      tag: this.client.user.tag,
      id: this.client.user.id,
      guildCount: this.client.guilds.cache.size,
    };
  }

  async start() {
    if (
      !this.config.discordBotToken ||
      this.config.discordBotToken === 'your_discord_bot_token_here'
    ) {
      console.warn(
        '[DiscordBot] Chưa cấu hình DISCORD_BOT_TOKEN trong .env — Web Admin & WebSocket Hub vẫn chạy bình thường.'
      );
      return false;
    }

    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        reject(new Error('Hết thời gian chờ kết nối Discord Bot Gateway (30s).'));
      }, 30000);

      this.client.once('clientReady', async () => {
        clearTimeout(timeout);
        console.log(
          `[DiscordBot] Đã đăng nhập: ${this.client.user.tag} (ID: ${this.client.user.id})`
        );
        await this._registerSlashCommands();
        await this.notifier.sendOwnerStartupCredentials();
        void this._syncMissingCustomerUsernames();
        this._startRenewReminderScheduler();
        const savedPanel = this.db.getPanelConfig();
        if (savedPanel.channel_id && savedPanel.message_id) {
          this.deployOrUpdatePanel(savedPanel.channel_id, false)
            .then((r) => {
              if (r.ok) {
                console.log(
                  `[DiscordBot] Đã tự động đồng bộ nóng Panel Components V2 (Channel=${r.channelId}, Msg=${r.messageId}).`
                );
              }
            })
            .catch(() => {});
        }
        resolve();
      });

      this.client.login(this.config.discordBotToken).catch((err) => {
        clearTimeout(timeout);
        reject(err);
      });
    });

    return true;
  }

  _startRenewReminderScheduler() {
    this._stopRenewReminderScheduler();
    const daysBefore = this.config.renewRemindDaysBefore || 3;
    const runSweep = () => {
      this.notifier.runRenewReminderSweep(daysBefore).catch((err) => {
        console.warn('[DiscordBot] Lỗi quét nhắc gia hạn tự động:', err.message);
      });
    };
    this.renewSweepStartupTimer = setTimeout(runSweep, 20000);
    if (typeof this.renewSweepStartupTimer.unref === 'function') {
      this.renewSweepStartupTimer.unref();
    }
    this.renewSweepInterval = setInterval(runSweep, 6 * 60 * 60 * 1000);
    if (typeof this.renewSweepInterval.unref === 'function') {
      this.renewSweepInterval.unref();
    }
  }

  _stopRenewReminderScheduler() {
    if (this.renewSweepStartupTimer) {
      clearTimeout(this.renewSweepStartupTimer);
      this.renewSweepStartupTimer = null;
    }
    if (this.renewSweepInterval) {
      clearInterval(this.renewSweepInterval);
      this.renewSweepInterval = null;
    }
  }

  async stop() {
    this._stopRenewReminderScheduler();
    try {
      await this.client.destroy();
    } catch {
      // ignore
    }
  }

  async _registerSlashCommands() {
    const commands = [
      new SlashCommandBuilder()
        .setName('setup-panel')
        .setDescription('[Owner] Gửi hoặc cập nhật Panel Components V2 quản lý VPS tại kênh này')
        .toJSON(),
      new SlashCommandBuilder()
        .setName('vps-status')
        .setDescription('[Owner] Xem nhanh tổng quan trạng thái toàn bộ VPS StreamFarming')
        .toJSON(),
    ];

    const rest = new REST({ version: '10' }).setToken(this.config.discordBotToken);
    try {
      if (this.config.discordGuildId) {
        await rest.put(
          Routes.applicationGuildCommands(this.client.user.id, this.config.discordGuildId),
          { body: commands }
        );
        console.log(
          `[DiscordBot] Đã đồng bộ Slash Commands cho Guild ${this.config.discordGuildId}.`
        );
      } else {
        await rest.put(Routes.applicationCommands(this.client.user.id), { body: commands });
        console.log('[DiscordBot] Đã đồng bộ Global Slash Commands.');
      }
    } catch (err) {
      console.error('[DiscordBot] Lỗi đăng ký Slash Commands:', err.message);
    }
  }

  async resolveCustomerUsername(discordId) {
    if (!this.isReady() || !discordId) return '';
    try {
      const user = await this.client.users.fetch(discordId);
      const name = user ? user.tag || user.username : '';
      if (name) {
        this.db.updateCustomerUsername(discordId, name);
      }
      return name;
    } catch {
      return '';
    }
  }

  async _syncMissingCustomerUsernames() {
    const nodes = this.db.listVpsNodes();
    const uniqueIds = new Set();
    for (const n of nodes) {
      if (!n.customer_username && n.customer_discord_id) {
        uniqueIds.add(n.customer_discord_id);
      }
    }
    for (const uid of uniqueIds) {
      await this.resolveCustomerUsername(uid);
    }
  }

  _resolveTargetGuild() {
    if (!this.isReady()) return null;
    const panelCfg = this.db.getPanelConfig();
    const guildId = this.config.discordGuildId || panelCfg.guild_id;
    if (guildId && this.client.guilds.cache.has(guildId)) {
      return this.client.guilds.cache.get(guildId);
    }
    return this.client.guilds.cache.first() || null;
  }

  async listGuildEmojis() {
    const guild = this._resolveTargetGuild();
    if (!guild) return [];
    try {
      await guild.emojis.fetch();
    } catch {
      // fallback to cache
    }
    return guild.emojis.cache.map((e) => ({
      id: e.id,
      name: e.name,
      animated: Boolean(e.animated),
      formatted: e.animated ? `<a:${e.name}:${e.id}>` : `<:${e.name}:${e.id}>`,
      url: e.imageURL({ size: 64 }),
    }));
  }

  async listGuildTextChannels() {
    const guild = this._resolveTargetGuild();
    if (!guild) return [];
    try {
      await guild.channels.fetch();
    } catch {
      // fallback to cache
    }
    return guild.channels.cache
      .filter((ch) => ch && (ch.type === ChannelType.GuildText || ch.type === ChannelType.GuildAnnouncement))
      .sort((a, b) => (a.rawPosition || 0) - (b.rawPosition || 0))
      .map((ch) => ({
        id: ch.id,
        name: ch.name,
        guildId: guild.id,
        guildName: guild.name,
      }));
  }

  async deployOrUpdatePanel(overrideChannelId = '', forceNew = false) {
    if (!this.isReady()) {
      return {
        ok: false,
        error: 'Discord Bot chưa online. Đã lưu cấu hình vào SQLite, hãy bật Bot rồi bấm cập nhật lại.',
      };
    }

    const panelCfg = this.db.getPanelConfig();
    const targetChannelId = String(overrideChannelId || panelCfg.channel_id || '').trim();
    if (!targetChannelId) {
      return {
        ok: false,
        error: 'Chưa chọn kênh Discord đích (chọn kênh trên Web hoặc dùng lệnh /setup-panel trong Discord).',
      };
    }

    let channel;
    try {
      channel = await this.client.channels.fetch(targetChannelId);
    } catch (err) {
      return { ok: false, error: `Không tìm thấy kênh ${targetChannelId}: ${err.message}` };
    }

    if (!channel || !channel.isTextBased()) {
      return { ok: false, error: 'Kênh đích không phải kênh văn bản hợp lệ.' };
    }

    const payload = buildMainPanelPayload(panelCfg);
    const sameChannel = panelCfg.channel_id === targetChannelId;

    // Nếu đã có tin nhắn Panel cũ trong đúng kênh đó và không ép tạo mới -> edit nóng!
    if (!forceNew && sameChannel && panelCfg.message_id) {
      try {
        const existingMsg = await channel.messages.fetch(panelCfg.message_id);
        if (existingMsg) {
          await existingMsg.edit(payload);
          this.db.updatePanelConfig({
            guild_id: channel.guildId || panelCfg.guild_id,
            channel_id: channel.id,
            message_id: existingMsg.id,
          });
          return {
            ok: true,
            updated: true,
            channelId: channel.id,
            messageId: existingMsg.id,
          };
        }
      } catch {
        // Tin nhắn cũ có thể đã bị xóa -> tự động gửi tin nhắn Panel mới bên dưới
      }
    }

    try {
      const sent = await channel.send(payload);
      const updatedCfg = this.db.updatePanelConfig({
        guild_id: channel.guildId || panelCfg.guild_id,
        channel_id: channel.id,
        message_id: sent.id,
      });
      this.hub.broadcastPanelUpdated(updatedCfg);
      return {
        ok: true,
        updated: false,
        channelId: channel.id,
        messageId: sent.id,
      };
    } catch (err) {
      return {
        ok: false,
        error: `Discord API từ chối gửi Panel V2: ${err.message}`,
      };
    }
  }
}

module.exports = { DiscordBotService };
