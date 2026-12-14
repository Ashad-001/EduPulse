import { useEffect, useState } from 'react'
import api from '../../services/api'

export default function AwardHistoryPolicy({ institution }) {
  const path = '/institutions/' + institution + '/award-history-policy/'
  const [enabled, setEnabled] = useState(null)
  const [proposal, setProposal] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    api.get(path, { signal: controller.signal }).then(({ data }) => setEnabled(data.enabled)).catch(() => {
      if (!controller.signal.aborted) setError('History sharing could not load.')
    })
    return () => controller.abort()
  }, [path, retry])

  async function confirm() {
    setBusy(true)
    setError('')
    try {
      const { data } = await api.put(path, proposal, { timeout: 15000 })
      setEnabled(data.enabled)
      setProposal(null)
    } catch (failure) {
      if (failure.response?.status === 409) {
        setProposal(null)
        setEnabled(null)
        setRetry(value => value + 1)
        setError('The setting changed. Review its current state before confirming.')
      } else {
        setError('The change could not be confirmed. You can retry the same request.')
      }
    } finally {
      setBusy(false)
    }
  }

  return <section className="at-panel" aria-labelledby="history-policy-title">
    <h2 id="history-policy-title">Prior-course history sharing</h2>
    <p>Assigned teachers can see limited related-course averages when sharing is enabled.</p>
    {error && <p role="alert">{error}</p>}
    {enabled === null ? (error
      ? <button className="ed-button" onClick={() => { setError(''); setRetry(value => value + 1) }}>Retry</button>
      : <p role="status">Loading history sharing…</p>)
      : <><p>Sharing is <strong>{enabled ? 'enabled' : 'disabled'}</strong>.</p>
        {proposal ? <div className="aa-actions" role="group" aria-label="Confirm history sharing change">
          <button className="ed-button" disabled={busy} onClick={confirm}>
            Confirm {proposal.enabled ? 'enable' : 'disable'}
          </button>
          <button className="ed-button" disabled={busy} onClick={() => { setProposal(null); setError('') }}>Cancel</button>
        </div> : <button className="ed-button" onClick={() => setProposal({
          expected: enabled, enabled: !enabled, request_id: crypto.randomUUID(),
        })}>Review {enabled ? 'disabling' : 'enabling'} history sharing</button>}</>}
  </section>
}
