import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

export function MarkdownText({ content }: { content: string }) {
  return (
    <div className="space-y-2.5 text-[15px] leading-relaxed text-[hsl(var(--fg-primary))]">
      <Markdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => (
            <h1 className="pt-1 text-[20px] font-semibold tracking-tight text-[hsl(var(--fg-primary))]">
              {children}
            </h1>
          ),
          h2: ({ children }) => (
            <h2 className="pt-1 text-[18px] font-semibold tracking-tight text-[hsl(var(--fg-primary))]">
              {children}
            </h2>
          ),
          h3: ({ children }) => (
            <h3 className="pt-1 text-[16px] font-semibold text-[hsl(var(--fg-primary))]">
              {children}
            </h3>
          ),
          p: ({ children }) => <p className="leading-relaxed">{children}</p>,
          strong: ({ children }) => (
            <strong className="font-semibold text-[hsl(var(--fg-primary))]">{children}</strong>
          ),
          ul: ({ children }) => <ul className="list-disc space-y-1 pl-5">{children}</ul>,
          ol: ({ children }) => <ol className="list-decimal space-y-1.5 pl-5">{children}</ol>,
          li: ({ children }) => <li className="leading-relaxed">{children}</li>,
          blockquote: ({ children }) => (
            <blockquote className="border-l-2 rule-strong pl-3 text-[hsl(var(--fg-secondary))]">
              {children}
            </blockquote>
          ),
          code: ({ children, className }) => {
            const isBlock = Boolean(className)
            if (isBlock) {
              return (
                <code className="block overflow-x-auto rounded-lg border rule-hairline bg-[hsl(var(--surface-l1))] p-3 font-mono text-[13px] text-[hsl(var(--fg-primary))]">
                  {children}
                </code>
              )
            }
            return (
              <code className="rounded bg-[hsl(var(--surface-l2))] px-1.5 py-0.5 font-mono text-[13px] text-[hsl(var(--fg-primary))]">
                {children}
              </code>
            )
          },
          a: ({ href, children }) => {
            const safeHref =
              href && (href.startsWith('https://') || href.startsWith('http://')) ? href : undefined
            return (
              <a
                href={safeHref}
                target="_blank"
                rel="noopener noreferrer"
                className="font-medium text-[hsl(var(--fg-link))] hover:underline"
              >
                {children}
              </a>
            )
          },
        }}
      >
        {content}
      </Markdown>
    </div>
  )
}
