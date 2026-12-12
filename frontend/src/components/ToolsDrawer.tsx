import { GitBranch, Wrench, X } from 'lucide-react'
import type { NodeMetadata, ToolMetadata } from '../types/api'

interface ToolsDrawerProps {
  open: boolean
  tools: ToolMetadata[]
  nodes: NodeMetadata[]
  onClose: () => void
}

export function ToolsDrawer({ open, tools, nodes, onClose }: ToolsDrawerProps) {
  if (!open) {
    return null
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Tools and Pipeline Registry"
      className="fixed inset-0 z-50 flex justify-end bg-black/25 backdrop-blur-[1px]"
    >
      <div className="flex h-full w-full max-w-[540px] flex-col border-l rule-strong bg-[hsl(var(--surface-elevated))] shadow-xl">
        <div className="flex items-center justify-between border-b rule-subtle px-5 py-4">
          <h2 className="text-[17px] font-semibold text-[hsl(var(--fg-primary))]">
            Tools &amp; Agent Pipeline
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close registry"
            className="rounded-lg p-1.5 text-[hsl(var(--fg-secondary))] hover:bg-[hsl(var(--surface-l2))]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto p-5">
          <section>
            <div className="flex items-center gap-2 text-[12px] font-medium uppercase tracking-wider text-[hsl(var(--fg-tertiary))]">
              <Wrench className="h-3.5 w-3.5" />
              Registered Tools ({tools.length})
            </div>
            <div className="mt-3 space-y-3">
              {tools.map((tool) => (
                <div
                  key={tool.name}
                  className="rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] p-3.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-[14px] font-semibold text-[hsl(var(--fg-primary))]">
                      {tool.label}
                    </span>
                    <span className="rounded bg-[hsl(var(--surface-l2))] px-2 py-0.5 font-mono text-[11px] text-[hsl(var(--fg-secondary))]">
                      {tool.name}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[13px] text-[hsl(var(--fg-secondary))]">{tool.description}</p>
                  <pre className="mt-2.5 overflow-x-auto rounded bg-[hsl(var(--surface-elevated))] p-2.5 font-mono text-[11px] text-[hsl(var(--fg-secondary))]">
                    {JSON.stringify(tool.arg_schema, null, 2)}
                  </pre>
                </div>
              ))}
            </div>
          </section>

          <section>
            <div className="flex items-center gap-2 text-[12px] font-medium uppercase tracking-wider text-[hsl(var(--fg-tertiary))]">
              <GitBranch className="h-3.5 w-3.5" />
              LangGraph Nodes ({nodes.length})
            </div>
            <ol className="mt-3 space-y-1.5">
              {nodes.map((node) => (
                <li
                  key={node.node}
                  className="flex items-center justify-between rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] px-3 py-2 text-[13px]"
                >
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[11px] tabular-nums text-[hsl(var(--fg-tertiary))]">
                      {String(node.index).padStart(2, '0')}
                    </span>
                    <span className="font-medium text-[hsl(var(--fg-primary))]">{node.label}</span>
                    <span className="font-mono text-[11px] text-[hsl(var(--fg-tertiary))]">
                      ({node.node})
                    </span>
                  </div>
                  {node.user_visible && (
                    <span className="rounded bg-[hsl(var(--surface-elevated))] px-2 py-0.5 text-[11px] text-[hsl(var(--fg-positive))]">
                      User-visible
                    </span>
                  )}
                </li>
              ))}
            </ol>
          </section>
        </div>
      </div>
    </div>
  )
}
