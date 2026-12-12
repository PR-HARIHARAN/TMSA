import { Component, type ErrorInfo, type ReactNode } from 'react'

interface Props {
  children: ReactNode
}

interface State {
  error: Error | null
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('UI render boundary caught:', error, info)
  }

  render() {
    if (this.state.error) {
      return (
        <div
          role="alert"
          className="m-6 rounded-xl border rule-strong bg-[hsl(var(--surface-elevated))] p-5 text-[14px]"
        >
          <p className="font-semibold text-[hsl(var(--fg-danger))]">Something went wrong rendering this view.</p>
          <p className="mt-1 font-mono text-[12px] text-[hsl(var(--fg-secondary))]">
            {this.state.error.message}
          </p>
          <button
            type="button"
            onClick={() => this.setState({ error: null })}
            className="mt-3 rounded-lg bg-[hsl(var(--surface-invert))] px-3.5 py-1.5 text-[13px] font-medium text-[hsl(var(--fg-invert))]"
          >
            Recover view
          </button>
        </div>
      )
    }
    return this.props.children
  }
}
