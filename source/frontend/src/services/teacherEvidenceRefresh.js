const event = 'edupulse:academic-evidence'

export function signalAcademicEvidenceChanged(institution) {
  const scope = String(institution)
  window.dispatchEvent(new CustomEvent(event, { detail: scope }))
  if (typeof BroadcastChannel !== 'undefined') {
    const channel = new BroadcastChannel(event)
    channel.postMessage(scope)
    channel.close()
  }
}

export function observeAcademicEvidence(institution, refresh) {
  const scope = String(institution)
  const local = message => { if (message.detail === scope) refresh() }
  const channel = typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel(event) : null
  if (channel) channel.onmessage = message => { if (message.data === scope) refresh() }
  window.addEventListener(event, local)
  return () => {
    channel?.close()
    window.removeEventListener(event, local)
  }
}
