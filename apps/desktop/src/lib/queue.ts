import { useQuery } from '@tanstack/react-query'
import { useEngine } from './engine-context'
import type { QueueStats } from './types'

/** Polls fast while work is in flight, slowly otherwise. */
export function useQueueStats() {
  const engine = useEngine()
  return useQuery({
    queryKey: ['queue'],
    queryFn: engine.queue,
    refetchInterval: (q) => (busy(q.state.data) ? 1500 : 10000),
  })
}

export function busy(q: QueueStats | undefined): boolean {
  return !!q && !q.paused && ((q.jobs.pending ?? 0) > 0 || (q.jobs.running ?? 0) > 0)
}
