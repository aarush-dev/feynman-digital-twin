// Captures 16 kHz mono Int16 PCM from the mic and posts ArrayBuffers to the
// main thread (~20ms frames). Required by Gemini Live — MediaRecorder won't work
// because it produces compressed containers.

class CaptureWorklet extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opts = (options && options.processorOptions) || {};
    // Input sample rate is whatever AudioContext gives us (typically 48 kHz on
    // desktop). We need to downsample to 16 kHz for Gemini Live.
    this.targetRate = opts.targetRate || 16000;
    this.frameMs = opts.frameMs || 20;
    this.outBufSize = Math.round((this.targetRate * this.frameMs) / 1000); // samples per frame
    this.acc = new Float32Array(0);
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0]) return true;
    const ch = input[0];

    // Downsample by ratio
    const ratio = sampleRate / this.targetRate;
    const downLen = Math.floor(ch.length / ratio);
    const down = new Float32Array(downLen);
    for (let i = 0; i < downLen; i++) {
      // simple decimation; for higher quality a proper anti-alias filter would be needed
      down[i] = ch[Math.floor(i * ratio)];
    }

    // Append to accumulator
    const merged = new Float32Array(this.acc.length + down.length);
    merged.set(this.acc, 0);
    merged.set(down, this.acc.length);
    this.acc = merged;

    // Emit frames whenever we have enough samples
    while (this.acc.length >= this.outBufSize) {
      const frame = this.acc.subarray(0, this.outBufSize);
      const int16 = new Int16Array(this.outBufSize);
      for (let i = 0; i < this.outBufSize; i++) {
        const s = Math.max(-1, Math.min(1, frame[i]));
        int16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
      this.port.postMessage(int16.buffer, [int16.buffer]);
      this.acc = this.acc.slice(this.outBufSize);
    }
    return true;
  }
}

registerProcessor("capture-worklet", CaptureWorklet);
