/**
 * In-person capture: microphone -> 16 kHz mono PCM -> WAV chunks of about 15 s, uploaded in order.
 * The browser shows its own microphone indicator; the page shows another one. Nothing is captured
 * while paused, and the microphone is released as soon as capture stops or the page is left.
 */
import { request } from '../../services/api'

export const TARGET_RATE = 16_000
const CHUNK_SECONDS = 15

function wav(samples: Int16Array): Blob {
  const header = new DataView(new ArrayBuffer(44))
  const bytes = samples.length * 2
  const text = (offset: number, s: string) => [...s].forEach((c, i) => header.setUint8(offset + i, c.charCodeAt(0)))
  text(0, 'RIFF')
  header.setUint32(4, 36 + bytes, true)
  text(8, 'WAVE')
  text(12, 'fmt ')
  header.setUint32(16, 16, true)
  header.setUint16(20, 1, true) // PCM
  header.setUint16(22, 1, true) // mono
  header.setUint32(24, TARGET_RATE, true)
  header.setUint32(28, TARGET_RATE * 2, true)
  header.setUint16(32, 2, true)
  header.setUint16(34, 16, true)
  text(36, 'data')
  header.setUint32(40, bytes, true)
  return new Blob([header, samples.buffer as ArrayBuffer], { type: 'audio/wav' })
}

/** Averaging resampler (acts as a simple low-pass filter when downsampling). */
class Resampler {
  private pos = 0
  private rest = new Float32Array(0)
  private readonly ratio: number
  constructor(ratio: number) {
    this.ratio = ratio
  }

  push(block: Float32Array): Int16Array {
    const input = new Float32Array(this.rest.length + block.length)
    input.set(this.rest)
    input.set(block, this.rest.length)
    const out: number[] = []
    let pos = this.pos
    while (pos + this.ratio <= input.length) {
      const start = Math.floor(pos)
      const end = Math.max(start + 1, Math.floor(pos + this.ratio))
      let sum = 0
      for (let i = start; i < end; i++) sum += input[i]
      const v = Math.max(-1, Math.min(1, sum / (end - start)))
      out.push(v < 0 ? v * 0x8000 : v * 0x7fff)
      pos += this.ratio
    }
    const used = Math.floor(pos) // keep the unread tail and the fractional position for the next block
    this.rest = input.slice(used)
    this.pos = pos - used
    return Int16Array.from(out)
  }
}

export interface RecorderEvents {
  onLevel: (level: number) => void
  onUploaded: (seq: number) => void
  onError: (message: string) => void
}

export class MeetingRecorder {
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private node: AudioWorkletNode | null = null
  private resampler: Resampler | null = null
  private pending: Int16Array[] = []
  private pendingSamples = 0
  private queue: Promise<void> = Promise.resolve()
  private failed = false

  private readonly meetingId: string
  private seq: number
  private readonly events: RecorderEvents

  constructor(meetingId: string, firstSeq: number, events: RecorderEvents) {
    this.meetingId = meetingId
    this.seq = firstSeq
    this.events = events
  }

  get nextSeq(): number {
    return this.seq
  }

  async start(): Promise<void> {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    })
    this.ctx = new AudioContext()
    await this.ctx.audioWorklet.addModule('/capture-worklet.js')
    this.resampler = new Resampler(this.ctx.sampleRate / TARGET_RATE)
    const source = this.ctx.createMediaStreamSource(this.stream)
    this.node = new AudioWorkletNode(this.ctx, 'corpus-capture')
    this.node.port.onmessage = (e: MessageEvent<Float32Array>) => this.receive(e.data)
    source.connect(this.node)
    this.failed = false
  }

  private receive(block: Float32Array) {
    let peak = 0
    for (const v of block) peak = Math.max(peak, Math.abs(v))
    this.events.onLevel(Math.min(1, peak * 1.6))
    const pcm = this.resampler!.push(block)
    this.pending.push(pcm)
    this.pendingSamples += pcm.length
    if (this.pendingSamples >= CHUNK_SECONDS * TARGET_RATE) this.flush()
  }

  /** Sends what has been captured so far as the next chunk (keeps order, retries a few times). */
  private flush() {
    if (this.pendingSamples < TARGET_RATE / 2) { // under half a second: nothing worth transcribing
      this.pending = []
      this.pendingSamples = 0
      return
    }
    const samples = new Int16Array(this.pendingSamples)
    let offset = 0
    for (const p of this.pending) {
      samples.set(p, offset)
      offset += p.length
    }
    this.pending = []
    this.pendingSamples = 0
    const seq = this.seq++
    const body = wav(samples)
    this.queue = this.queue.then(async () => {
      if (this.failed) return
      for (let attempt = 0; attempt < 4; attempt++) {
        try {
          const form = new FormData()
          form.append('seq', String(seq))
          form.append('file', body, `fragmento-${seq}.wav`)
          await request(`/api/meetings/${this.meetingId}/capture/chunks`, { method: 'POST', body: form })
          this.events.onUploaded(seq)
          return
        } catch (e) {
          const status = (e as { status?: number }).status ?? 0
          if (status && status < 500 && status !== 429) { // the server refused it: retrying will not help
            this.failed = true
            this.events.onError((e as Error).message)
            return
          }
          await new Promise((r) => setTimeout(r, 1000 * 2 ** attempt))
        }
      }
      this.failed = true
      this.events.onError('No se pudo enviar parte del audio. Revise la conexión.')
    })
  }

  /** Stops the microphone, sends the remaining audio and waits until every chunk was delivered. */
  async release(): Promise<void> {
    this.node?.port.close()
    this.node?.disconnect()
    this.stream?.getTracks().forEach((t) => t.stop())
    await this.ctx?.close().catch(() => undefined)
    this.node = null
    this.stream = null
    this.ctx = null
    this.flush()
    await this.queue
    this.events.onLevel(0)
  }

  /** Leaving the page: stop the microphone without waiting for anything. */
  abandon() {
    this.stream?.getTracks().forEach((t) => t.stop())
    void this.ctx?.close().catch(() => undefined)
  }
}
