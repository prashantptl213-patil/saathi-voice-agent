// Gapless playback of binary int16 PCM frames + output level for the voice orb.
// Frame header (16 bytes, little-endian): u32 turn, u32 seq, u32 sampleRate, u8 kind, u8 flags, u16 reserved.
export const KIND = { REPLY: 0, FILLER: 1, REMINDER: 2, PREVIEW: 3 };

export function parseFrame(buf) {
  const dv = new DataView(buf);
  return {
    turn: dv.getUint32(0, true), seq: dv.getUint32(4, true), sr: dv.getUint32(8, true),
    kind: dv.getUint8(12), last: !!(dv.getUint8(13) & 1), pcm: new Int16Array(buf, 16),
  };
}

export class Player {
  constructor() {
    this.ctx = null;
    this.next = 0;
    this.sources = new Set();
    this.idleAt = 0;        // performance.now() when playback last ended (echo cooldown)
    this.onIdle = null;
    this.onStart = null;
  }

  ensure() {
    if (!this.ctx) {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)({ latencyHint: "interactive" });
      this.gain = this.ctx.createGain();
      this.gain.gain.value = this.volume ?? 1;
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 512;
      this.levelBuf = new Float32Array(this.analyser.fftSize);
      this.gain.connect(this.analyser);
      this.analyser.connect(this.ctx.destination);
    }
    if (this.ctx.state === "suspended") this.ctx.resume();
    return this.ctx;
  }

  /** Queue int16 PCM; returns the performance.now() time at which it will start playing. */
  play(pcm, sampleRate) {
    const ctx = this.ensure();
    if (!pcm.length) return performance.now();
    const f = new Float32Array(pcm.length);
    for (let i = 0; i < pcm.length; i++) f[i] = pcm[i] / 32768;
    const buffer = ctx.createBuffer(1, f.length, sampleRate);
    buffer.copyToChannel(f, 0);
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(this.gain);
    const start = Math.max(ctx.currentTime + 0.015, this.next);
    src.start(start);
    this.next = start + buffer.duration;
    const wasIdle = this.sources.size === 0;
    this.sources.add(src);
    src.onended = () => {
      this.sources.delete(src);
      if (!this.sources.size) { this.next = 0; this.idleAt = performance.now(); this.onIdle && this.onIdle(); }
    };
    if (wasIdle && this.onStart) this.onStart();
    return performance.now() + Math.max(0, start - ctx.currentTime) * 1000;
  }

  /** Stop playback (barge-in / Esc). `fadeMs` ramps the volume down first so it doesn't cut off with a click. */
  stop(fadeMs = 0) {
    const had = this.sources.size > 0;
    const sources = [...this.sources];
    this.sources.clear();
    this.next = 0;
    if (had) this.idleAt = performance.now();
    const end = () => {
      for (const s of sources) { try { s.onended = null; s.stop(); } catch { /* already stopped */ } }
      if (this.gain) this.gain.gain.setValueAtTime(this.volume ?? 1, this.ctx.currentTime);
    };
    if (fadeMs > 0 && had && this.gain) {
      const t = this.ctx.currentTime;
      this.gain.gain.cancelScheduledValues(t);
      this.gain.gain.setValueAtTime(this.gain.gain.value, t);
      this.gain.gain.linearRampToValueAtTime(0.0001, t + fadeMs / 1000);
      setTimeout(end, fadeMs + 10);
    } else {
      end();
    }
    if (had && this.onIdle) this.onIdle();
  }

  get playing() { return this.sources.size > 0; }

  /** Reply volume, 0.2 .. 2 (1 = normal). */
  setVolume(v) {
    this.volume = Math.min(2, Math.max(0.2, v));
    if (this.gain) this.gain.gain.value = this.volume;
    return this.volume;
  }

  level() {
    if (!this.analyser || !this.playing) return 0;
    this.analyser.getFloatTimeDomainData(this.levelBuf);
    let s = 0;
    for (const v of this.levelBuf) s += v * v;
    return Math.min(1, Math.sqrt(s / this.levelBuf.length) * 4);
  }
}

export const player = new Player();
