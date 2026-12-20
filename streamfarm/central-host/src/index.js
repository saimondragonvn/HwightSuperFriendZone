'use strict';

const config = require('./config');
const { ControlPlaneDatabase } = require('./db/database');
const { createWebServer } = require('./web/server');
const { AgentHub } = require('./hub/agentHub');
const { DiscordBotService } = require('./bot/discordBot');

async function startCentralHost(customConfig = config) {
  const db = new ControlPlaneDatabase(customConfig.dbPath);
  db.markAllOfflineOnBoot();

  const web = createWebServer({ config: customConfig, db });
  const hub = new AgentHub({ io: web.io, db, config: customConfig });
  const bot = new DiscordBotService({ db, hub, config: customConfig });

  web.attachServices({ hub, bot });

  const addr = await web.listen();
  const actualPort = typeof addr === 'object' && addr ? addr.port : customConfig.port;

  console.log('============================================================');
  console.log('  STREAMFARMING CENTRAL HOST — CONTROL PLANE ONLINE');
  console.log('============================================================');
  console.log(`[SQLite]   Driver: ${db.driver} | Path: ${customConfig.dbPath}`);
  console.log(`[Web/WS]   Listening on http://${customConfig.host}:${actualPort}`);
  console.log(`[Public]   Hub URL: ${customConfig.publicHubUrl}`);
  console.log(`[Owner]    Fixed Owner ID: ${customConfig.ownerDiscordId}`);
  console.log(
    `[Auth]     Admin Key: ${customConfig.adminKeyGenerated ? 'Auto-generated (sent via Owner DM when Bot ready)' : 'Loaded from .env'}`
  );

  try {
    await bot.start();
  } catch (err) {
    console.error('[DiscordBot] Khởi động Discord Bot thất bại:', err.message);
  }

  let shuttingDown = false;
  const shutdown = async (signal = 'SIGTERM') => {
    if (shuttingDown) return;
    shuttingDown = true;
    console.log(`[CentralHost] Nhận tín hiệu ${signal}, đang đóng kết nối an toàn...`);
    await bot.stop();
    await web.close();
    db.close();
  };

  return {
    config: customConfig,
    db,
    web,
    hub,
    bot,
    port: actualPort,
    shutdown,
  };
}

if (require.main === module) {
  startCentralHost()
    .then((ctx) => {
      const onSignal = (sig) => {
        ctx
          .shutdown(sig)
          .catch(() => {})
          .finally(() => process.exit(0));
      };
      process.on('SIGINT', () => onSignal('SIGINT'));
      process.on('SIGTERM', () => onSignal('SIGTERM'));
    })
    .catch((err) => {
      console.error('[CentralHost] Lỗi nghiêm trọng khi khởi động:', err);
      process.exit(1);
    });
}

module.exports = { startCentralHost };
