// Convertit le son du micro en PCM 16 bits, 16 kHz, mono, par paquets de 60 ms.
class NellyMic extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.target = (options.processorOptions && options.processorOptions.targetRate) || 16000;
    this.ratio = sampleRate / this.target;
    this.chunk = Math.round(this.target * 0.06); // 960 échantillons
    this.buffer = new Int16Array(this.chunk);
    this.filled = 0;
    this.pos = 0; // position fractionnaire dans l'entrée
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0]) return true;
    const data = input[0];
    // Rééchantillonnage simple par moyenne (suffisant pour la voix).
    while (this.pos < data.length) {
      const start = Math.floor(this.pos);
      const end = Math.min(data.length, Math.floor(this.pos + this.ratio));
      let sum = 0;
      let n = 0;
      for (let i = start; i < Math.max(end, start + 1); i++) { sum += data[i]; n++; }
      const s = Math.max(-1, Math.min(1, sum / n));
      this.buffer[this.filled++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      if (this.filled === this.chunk) {
        this.port.postMessage(this.buffer.buffer.slice(0));
        this.filled = 0;
      }
      this.pos += this.ratio;
    }
    this.pos -= data.length;
    return true;
  }
}

registerProcessor('nelly-mic', NellyMic);
