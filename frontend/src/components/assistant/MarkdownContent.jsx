import { Children, isValidElement, memo, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'
import { Check, Copy } from 'lucide-react'
import { copyText } from '../../utils/clipboard'
import 'highlight.js/styles/github-dark.css'

// Plain text of a React subtree (the highlighted <code> is a tree of <span>s).
function extractText(node) {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(extractText).join('')
  if (isValidElement(node)) return extractText(node.props.children)
  return ''
}

function CodeBlock({ children }) {
  const [copied, setCopied] = useState(false)
  const codeEl = Children.toArray(children).find(isValidElement)
  const className = codeEl?.props?.className || ''
  const language = (className.match(/language-([\w+#-]+)/) || [])[1] || 'text'
  const text = extractText(codeEl?.props?.children).replace(/\n$/, '')

  async function onCopy() {
    if (await copyText(text)) {
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    }
  }

  return (
    <div className="my-3 overflow-hidden rounded-xl border border-white/10 bg-[#0d1117]">
      <div className="flex items-center justify-between bg-white/5 px-3 py-1.5 text-xs text-slate-400">
        <span>{language}</span>
        <button
          type="button"
          onClick={onCopy}
          className="inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 hover:bg-white/10 hover:text-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
          aria-label={copied ? 'Code copied' : `Copy ${language} code`}
        >
          {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
          <span aria-live="polite">{copied ? 'Copied' : 'Copy'}</span>
        </button>
      </div>
      <pre className="overflow-x-auto p-3 text-[13px] leading-relaxed"><code className={className || undefined}>{codeEl?.props?.children}</code></pre>
    </div>
  )
}

const components = {
  pre: CodeBlock,
  code({ className, children, ...rest }) {
    // Block code is rendered inside CodeBlock; this handles inline `code` and the <code> element itself.
    return (
      <code className={className || 'rounded bg-slate-500/20 px-1 py-0.5 text-[0.9em]'} {...rest}>
        {children}
      </code>
    )
  },
  a({ href, children }) {
    return (
      <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="text-cyan-400 underline underline-offset-2 hover:text-cyan-300">
        {children}
      </a>
    )
  },
  // Remote images in model output are blocked: a prompt-injected image URL could leak
  // conversation data to a third-party server. Show the alt text as a plain link instead.
  img({ src, alt }) {
    return (
      <span className="text-slate-400">
        [image blocked{alt ? `: ${alt}` : ''}
        {src ? (
          <>
            {' — '}
            <a href={src} target="_blank" rel="noopener noreferrer nofollow" className="underline">open link</a>
          </>
        ) : null}
        ]
      </span>
    )
  },
  table({ children }) {
    return (
      <div className="my-3 overflow-x-auto">
        <table className="min-w-full border-collapse text-sm">{children}</table>
      </div>
    )
  },
  th: ({ children }) => <th className="border border-white/15 bg-white/5 px-3 py-1.5 text-left font-semibold">{children}</th>,
  td: ({ children }) => <td className="border border-white/10 px-3 py-1.5 align-top">{children}</td>,
  ul: ({ children }) => <ul className="my-2 list-disc space-y-1 pl-6">{children}</ul>,
  ol: ({ children }) => <ol className="my-2 list-decimal space-y-1 pl-6">{children}</ol>,
  p: ({ children }) => <p className="my-2 leading-relaxed first:mt-0 last:mb-0">{children}</p>,
  // Every heading in a reply renders as <h2> (sized by its original level). The page owns the h1, and a
  // model can start a reply at any level, so mapping h1->h3, h2->h4... would skip levels in the outline.
  h1: ({ children }) => <h2 className="mb-2 mt-4 text-lg font-bold">{children}</h2>,
  h2: ({ children }) => <h2 className="mb-2 mt-4 text-base font-bold">{children}</h2>,
  h3: ({ children }) => <h2 className="mb-1 mt-3 text-sm font-bold">{children}</h2>,
  h4: ({ children }) => <h2 className="mb-1 mt-3 text-sm font-semibold">{children}</h2>,
  h5: ({ children }) => <h2 className="mb-1 mt-2 text-sm font-semibold">{children}</h2>,
  h6: ({ children }) => <h2 className="mb-1 mt-2 text-sm font-semibold">{children}</h2>,
  blockquote: ({ children }) => <blockquote className="my-2 border-l-4 border-cyan-500/40 pl-3 text-slate-400">{children}</blockquote>,
}

// Raw HTML is NOT enabled (no rehype-raw), so model/user output can never inject markup or scripts.
function MarkdownContent({ text }) {
  return (
    <div className="break-words text-[15px]">
      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[[rehypeHighlight, { detect: false, ignoreMissing: true }]]} components={components}>
        {text}
      </ReactMarkdown>
    </div>
  )
}

export default memo(MarkdownContent)
