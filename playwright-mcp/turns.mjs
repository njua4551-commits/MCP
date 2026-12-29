import { readFileSync } from "node:fs";

export function capacity(max = 4, kb = Number(readFileSync("/proc/meminfo", "utf8").match(/MemAvailable:\s+(\d+)/)?.[1] ?? 0)) {
  return kb >= 4 * 1048576 ? max : kb >= 2 * 1048576 ? 2 : 1;
}

// Reserve before asynchronous setup. Keep the slot until close finishes.
export class Turns {
  constructor(limit = capacity, idle = 300_000) {
    this.limit = limit;
    this.idle = idle;
    this.active = new Map();
    this.pending = new Map();
  }
  stats(owner) {
    const current = this.active.get(owner);
    const busy = [...this.active.values()];
    return {
      current: current?.kind ?? null,
      firefox: busy.some(s => s.kind === "firefox"),
      chromium: busy.filter(s => s.kind === "chromium").length,
      limit: this.limit(), waiting: this.pending.size,
    };
  }
  renew(owner, slot) {
    clearTimeout(slot.timer);
    if (!slot.busy && !slot.hold)
      slot.timer = setTimeout(() => this.release(owner).catch(console.error), this.idle).unref();
  }
  drain() {
    for (const [owner, waiter] of this.pending) {
      const stats = this.stats(owner);
      if (waiter.kind === "firefox" ? stats.firefox : stats.chromium >= stats.limit) continue;
      const slot = { kind: waiter.kind };
      this.active.set(owner, slot);
      this.renew(owner, slot);
      waiter.finish();
    }
  }
  async acquire(owner, kind, wait, signal) {
    if (this.pending.has(owner)) throw Error("Ya hay una solicitud en cola.");
    const current = this.active.get(owner);
    if (current) {
      if (current.closing || current.kind !== kind) throw Error("Liberá el turno anterior con release.");
      this.renew(owner, current);
      return;
    }
    signal?.throwIfAborted();
    await new Promise((resolve, reject) => {
      const finish = error => {
        clearTimeout(timer);
        signal?.removeEventListener("abort", cancel);
        this.pending.delete(owner);
        if (error) reject(error);
        else resolve();
      };
      const cancel = () => finish(Error("Turno cancelado."));
      const timer = setTimeout(() => finish(Error("Ocupado. Adelantá otra tarea y solicitá turno después.")), wait);
      signal?.addEventListener("abort", cancel, { once: true });
      this.pending.set(owner, { kind, finish, cancel });
      this.drain();
    });
  }
  async use(owner, run) {
    const slot = this.active.get(owner);
    if (!slot || slot.closing) throw Error("Pedí browser_turn: chromium para público o firefox para cuentas autorizadas.");
    if (slot.busy) throw Error("Esperá la operación anterior de esta sesión.");
    clearTimeout(slot.timer);
    slot.busy = Promise.resolve().then(() => run(slot));
    try {
      return await slot.busy;
    } finally {
      slot.busy = undefined;
      if (!slot.closing) this.renew(owner, slot);
    }
  }
  async release(owner) {
    this.pending.get(owner)?.cancel();
    const slot = this.active.get(owner);
    if (!slot) return;
    if (slot.closing) return slot.closing;
    clearTimeout(slot.timer);
    slot.closing = (async () => {
      await slot.busy?.catch(() => {});
      try { await slot.close?.(); }
      finally {
        this.active.delete(owner);
        this.drain();
      }
    })();
    return slot.closing;
  }
}
