export interface SSEEvent {
  type: string
  content?: string
  message?: string
  assistant_sk?: string
  prd_locked?: boolean
  tokens_used?: number
  total_cost_usd?: number
  num_turns?: number
  summary?: string
  [key: string]: unknown
}

export type SSEHandler = (event: SSEEvent) => void | 'stop'

export async function parseSSEStream(
  body: ReadableStream<Uint8Array>,
  onEvent: SSEHandler,
  _signal?: AbortSignal,
) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })

      while (buffer.includes('\n\n')) {
        const idx = buffer.indexOf('\n\n')
        const chunk = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 2)

        for (const line of chunk.split('\n')) {
          if (!line.startsWith('data: ')) continue
          let event: SSEEvent
          try { event = JSON.parse(line.slice(6)) } catch { continue }
          const result = onEvent(event)
          if (result === 'stop') return
        }
      }
    }
  } finally {
    reader.releaseLock()
  }
}
