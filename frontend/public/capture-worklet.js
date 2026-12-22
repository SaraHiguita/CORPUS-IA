// Audio worklet for in-person meeting capture. It only copies microphone samples to the page,
// in blocks of about 100 ms; resampling to 16 kHz and the WAV encoding happen in the page.
class CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super()
    this.block = new Float32Array(Math.round(sampleRate / 10))
    this.filled = 0
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0]
    if (channel) {
      let i = 0
      while (i < channel.length) {
        const n = Math.min(channel.length - i, this.block.length - this.filled)
        this.block.set(channel.subarray(i, i + n), this.filled)
        this.filled += n
        i += n
        if (this.filled === this.block.length) {
          this.port.postMessage(this.block.slice(0))
          this.filled = 0
        }
      }
    }
    return true
  }
}

registerProcessor('corpus-capture', CaptureProcessor)
