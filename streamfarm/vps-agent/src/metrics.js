'use strict';

const os = require('os');

class MetricsCollector {
  constructor() {
    this.prevCpu = this._readCpuTotals();
  }

  _readCpuTotals() {
    const cpus = os.cpus() || [];
    let idle = 0;
    let total = 0;
    for (const cpu of cpus) {
      const t = cpu.times;
      idle += t.idle;
      total += t.user + t.nice + t.sys + t.idle + t.irq;
    }
    return { idle, total };
  }

  collect(toolStartedAtMs = 0) {
    const currCpu = this._readCpuTotals();
    const idleDelta = currCpu.idle - this.prevCpu.idle;
    const totalDelta = currCpu.total - this.prevCpu.total;
    this.prevCpu = currCpu;

    const cpuPercent =
      totalDelta > 0
        ? Math.max(0, Math.min(100, Number((((totalDelta - idleDelta) / totalDelta) * 100).toFixed(1))))
        : 0;

    const totalMemMb = Math.round(os.totalmem() / (1024 * 1024));
    const freeMemMb = Math.round(os.freemem() / (1024 * 1024));
    const usedMemMb = Math.max(0, totalMemMb - freeMemMb);
    const agentRamMb = Number((process.memoryUsage().rss / (1024 * 1024)).toFixed(1));
    const uptimeSec =
      toolStartedAtMs > 0 ? Math.max(0, Math.floor((Date.now() - toolStartedAtMs) / 1000)) : 0;

    return {
      cpuPercent,
      ramUsedMb: usedMemMb,
      ramTotalMb: totalMemMb,
      agentRamMb,
      uptimeSec,
    };
  }
}

module.exports = { MetricsCollector };
