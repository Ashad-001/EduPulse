import React from 'react'

class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props)
    this.state = { hasError: false, error: null }
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error }
  }

  componentDidCatch(error, info) {
    // Log to console for developer visibility
    // eslint-disable-next-line no-console
    console.error('ErrorBoundary caught', error, info)
    // store component stack for rendering in details
    try {
      this.setState({ error, info: info.componentStack })
    } catch (e) {
      // ignore
    }
  }

  render() {
    if (this.state.hasError) {
      const err = this.state.error
      const compStack = this.state.info
      const detailsText = `${err && err.toString() || 'Error'}\n\n${err && err.stack ? err.stack : ''}\n\n${compStack || ''}`

      return (
        <div className="p-6 glass-card rounded-2xl">
          <h2 className="text-xl font-semibold">Something went wrong</h2>
          <p className="text-sm text-slate-400 mt-2">An unexpected error occurred while rendering this view.</p>
          <details className="mt-4 text-xs text-slate-300" open>
            <summary className="cursor-pointer">Details</summary>
            <pre className="whitespace-pre-wrap mt-2 text-[11px]">{detailsText}</pre>
          </details>
          <div className="mt-4 flex items-center gap-3">
            <button onClick={() => window.location.reload()} className="px-4 py-2 rounded bg-primary-600">
              Reload page
            </button>
            <button
              onClick={() => {
                try {
                  navigator.clipboard?.writeText(detailsText)
                } catch (e) {
                  // ignore
                }
              }}
              className="px-3 py-2 rounded border"
            >
              Copy details
            </button>
          </div>
        </div>
      )
    }

    return this.props.children
  }
}

export default ErrorBoundary
