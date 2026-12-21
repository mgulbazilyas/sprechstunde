/**
 * Live transcription (ported from STT-evaluation/web/src/lib/live.ts).
 *
 * - The mic streams 16 kHz samples into the current segment.
 * - While you speak, the whole segment is re-transcribed every `stepSeconds`: grey tentative text.
 * - A pause of `pauseSeconds` after speech commits the phrase (onCommit) and starts a new segment.
 * - Long segments are also cut at short gaps between sentences; pure silence is never sent
 *   (Whisper invents "Thank you." / "Untertitel..." on silence).
 * - pause()/resume() mute the mic while the tutor's voice is playing.
 */

const SR = 16000;
const FRAME = SR / 10; // 100 ms

export const DEFAULT_LIVE = { stepSeconds: 0.6, pauseSeconds: 0.8, softSegmentSeconds: 6, gapSeconds: 0.25, maxSegmentSeconds: 25 };

const rms = (a, from = 0, to = a.length) => {
  let s = 0;
  for (let i = from; i < to; i++) s += a[i] * a[i];
  return Math.sqrt(s / Math.max(1, to - from));
};

/** How loud speech must be. Taps are rejected by `isVoice`; murmuring is real voice, so only loudness can tell it apart. */
export const MIC_GATES = { low: 0.03, normal: 0.015, high: 0.006 };

const VF = SR / 20; // 50 ms voice frames
/** A voice repeats itself at its pitch (70-400 Hz); key taps, clicks and hiss do not. */
export function isVoice(a, p) {
  const W = VF - 230;
  let mean = 0;
  for (let i = 0; i < VF; i++) mean += a[p + i];
  mean /= VF;
  let dipped = false;
  for (let lag = 16; lag <= 230; lag++) {
    let xy = 0, xx = 0, yy = 0;
    for (let i = 0; i < W; i++) {
      const x = a[p + i] - mean, y = a[p + i + lag] - mean;
      xy += x * y; xx += x * x; yy += y * y;
    }
    const c = xy / Math.sqrt(xx * yy + 1e-12);
    if (c < 0.3) dipped = true;
    else if (dipped && lag >= 40 && c > 0.6) return true;
  }
  return false;
}

/** Whisper markers / silence hallucinations. */
const HALLUCINATIONS = /^(untertitel.*|\.+)$/i;
const cleanText = (t) => {
  t = t.replace(/\s*[\[(][^\])]*[\])]\s*/g, " ").replace(/\s+/g, " ").trim();
  return HALLUCINATIONS.test(t) ? "" : t;
};

export class LiveSession {
  constructor(transcribe, { onUpdate, onCommit }, opts = DEFAULT_LIVE) {
    this.transcribe = transcribe; // (Float32Array) => Promise<{text, seconds}>
    this.onUpdate = onUpdate; // ({tentative, level, speaking}) => void
    this.onCommit = onCommit; // (text) => void
    this.opts = opts;
    this.seg = new Float32Array(0);
    this.lastRunLen = 0;
    this.running = false;
    this.paused = false;
    this.floor = 0.003;
    this.gate = MIC_GATES.normal;
    this.tentative = "";
    this.level = 0;
    this.lastSpeechAt = 0;
  }

  get threshold() { return Math.max(this.gate, this.floor * 3); }

  /** At least `min` loud frames with a voice in them (3 = 150 ms, shorter than "Ja"). */
  isSpeech(a, from, to, min = 3, thr = this.threshold) {
    for (let p = Math.max(0, from); p + VF <= to; p += VF) {
      if (rms(a, p, p + VF) > thr && isVoice(a, p) && --min <= 0) return true;
    }
    return false;
  }

  emit() {
    this.onUpdate?.({ tentative: this.tentative, level: this.level, speaking: this.level > this.threshold && !this.paused });
  }

  async start() {
    // no automatic gain: it turns quiet murmuring and taps up until they sound like speech
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: false },
    });
    this.ctx = new AudioContext({ sampleRate: SR });
    await this.ctx.audioWorklet.addModule("/live-capture-worklet.js");
    const src = this.ctx.createMediaStreamSource(this.stream);
    this.node = new AudioWorkletNode(this.ctx, "live-capture");
    this.node.port.onmessage = (e) => this.push(e.data);
    src.connect(this.node);
    const mute = this.ctx.createGain();
    mute.gain.value = 0;
    this.node.connect(mute).connect(this.ctx.destination);
    this.running = true;
    this.loopDone = this.loop();
  }

  pause() {
    this.paused = true;
    this.seg = new Float32Array(0);
    this.lastRunLen = 0;
    this.tentative = "";
    this.emit();
  }

  resume() { this.paused = false; }

  push(block) {
    const r = rms(block);
    this.level = r;
    if (this.paused) { this.emit(); return; }
    this.floor = r < this.floor ? r : Math.min(this.floor + 0.00002, r);
    if (r > this.threshold && this.isSpeech(block, 0, block.length, 1)) this.lastSpeechAt = performance.now();
    const next = new Float32Array(this.seg.length + block.length);
    next.set(this.seg);
    next.set(block, this.seg.length);
    this.seg = next;
    this.emit();
  }

  quietestCut(n) {
    let best = n, bestE = Infinity;
    for (let p = Math.max(SR, n - 4 * SR); p + FRAME <= n; p += FRAME) {
      const e = rms(this.seg, p, p + FRAME);
      if (e < bestE) { bestE = e; best = p + FRAME / 2; }
    }
    return best;
  }

  quietThreshold(n) {
    const r = [];
    for (let p = 0; p + FRAME <= n; p += FRAME) r.push(rms(this.seg, p, p + FRAME));
    r.sort((a, b) => a - b);
    const p80 = r[Math.floor(r.length * 0.8)] ?? 0;
    return Math.max(this.threshold, 0.2 * p80);
  }

  pausedAtEnd(n) {
    const pause = Math.floor(this.opts.pauseSeconds * SR);
    if (n <= pause) return false;
    return !this.isSpeech(this.seg, n - pause, n, 1, this.quietThreshold(n)); // typing does not keep a phrase open
  }

  lastGapCut(n) {
    const F = SR / 20;
    const minFrames = Math.round(this.opts.gapSeconds * 20);
    const thr = this.quietThreshold(n);
    let quiet = 0, seenSpeech = false;
    for (let p = n - F; p >= 0; p -= F) {
      if (rms(this.seg, p, p + F) <= thr) quiet++;
      else {
        if (seenSpeech && quiet >= minFrames) {
          const cut = p + F + Math.floor((quiet * F) / 2);
          return cut >= 2 * SR ? cut : -1;
        }
        quiet = 0;
        seenSpeech = true;
      }
    }
    return -1;
  }

  async run(audio) {
    const r = await this.transcribe(audio);
    return cleanText(r.text);
  }

  commit(text, cutAt) {
    this.tentative = "";
    this.seg = this.seg.slice(cutAt);
    this.lastRunLen = 0;
    if (text) this.onCommit?.(text);
  }

  async loop() {
    const { stepSeconds, softSegmentSeconds, maxSegmentSeconds } = this.opts;
    while (this.running) {
      const n = this.seg.length;
      if (this.paused || n < 0.5 * SR || n - this.lastRunLen < stepSeconds * SR) { await sleep(40); continue; }
      if (!this.isSpeech(this.seg, 0, n)) {
        if (n > 2 * SR) this.seg = this.seg.slice(n - SR / 2);
        this.lastRunLen = this.seg.length;
        await sleep(40);
        continue;
      }
      let cutAt = -1;
      if (this.pausedAtEnd(n)) cutAt = n;
      else if (n >= softSegmentSeconds * SR && (cutAt = this.lastGapCut(n)) > 0) { /* sentence break */ }
      else if (n >= maxSegmentSeconds * SR) cutAt = this.quietestCut(n);
      else cutAt = -1;
      this.lastRunLen = n;
      const segRef = this.seg;
      try {
        const text = await this.run(segRef.slice(0, cutAt > 0 ? cutAt : n));
        if (this.paused || this.seg !== segRef && this.seg.length < segRef.length) { this.tentative = ""; continue; }
        if (cutAt > 0) this.commit(text, cutAt);
        else this.tentative = text;
      } catch (e) {
        this.tentative = "(Spracherkennung: " + e.message + ")";
      }
      this.emit();
    }
  }

  /** Stop the mic; commit whatever is left. */
  async stop() {
    this.running = false;
    await this.loopDone;
    this.node?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    await this.ctx?.close();
    if (!this.paused && this.seg.length >= 0.3 * SR && this.isSpeech(this.seg, 0, this.seg.length)) {
      try { this.commit(await this.run(this.seg), this.seg.length); } catch { /* ignore */ }
    }
    this.tentative = "";
    this.level = 0;
    this.emit();
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
