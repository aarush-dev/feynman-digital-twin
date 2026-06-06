// Plays back queued Int16 PCM at 24 kHz (Gemini Live output rate). The
// AudioContext should be constructed with sampleRate: 24000 so the worklet's
// sampleRate matches and we don't have to resample.

class PlaybackWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.queue = []; // queue of Float32Array chunks ready to play
    this.port.onmessage = (e) => {
      if (e.data === "flush") {
        this.queue = [];
        return;
      }
      const ab = e.data;
      if (!ab) return;
      const int16 = new Int16Array(ab);
      const f32 = new Float32Array(int16.length);
      for (let i = 0; i < int16.length; i++) {
        f32[i] = int16[i] / 0x8000;
      }
      this.queue.push(f32);
    };
  }

  process(inputs, outputs) {
    const ch = outputs[0][0];
    let i = 0;
    while (i < ch.length) {
      if (this.queue.length === 0) {
        // fill silence
        ch.fill(0, i);
        break;
      }
      const head = this.queue[0];
      const need = ch.length - i;
      if (head.length <= need) {
        ch.set(head, i);
        i += head.length;
        this.queue.shift();
      } else {
        ch.set(head.subarray(0, need), i);
        this.queue[0] = head.subarray(need);
        i += need;
      }
    }
    return true;
  }
}

registerProcessor("playback-worklet", PlaybackWorklet);
