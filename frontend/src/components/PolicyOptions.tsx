import type { Policy, Service } from '../api/types'
import { useData } from '../api/useData'

export function usePolicyOptions() {
  const policies = useData<Policy[]>('/policies')
  const systems = useData<Service[]>('/services')
  const names = new Map(systems.data?.map(s => [s.id, s.name]))
  const options = (policies.data ?? []).map(p => ({
    id: p.id,
    label: (names.get(p.service_id) ?? '시스템 #' + p.service_id) + ' / ' + p.name + (p.active ? '' : ' (비활성)'),
  }))
  return {options, error: policies.error || systems.error, loading: !policies.data || !systems.data}
}
