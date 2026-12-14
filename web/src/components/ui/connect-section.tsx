import { useState } from 'react'
import { ArrowUpRight, Check, Copy, ShieldCheck } from 'lucide-react'
import { QrPlaceholder } from '@/components/ui/qr-placeholder'
import { ContinuumMark } from '@/components/ui/channel-icons'
import { CHANNELS, type Channel } from '@/lib/channels'
import { cn } from '@/lib/utils'

const STEPS = [
  {
    n: '01',
    title: 'Scan, or tap the button',
    body: 'A thread opens with Continuum. Nothing to install, no account to make.',
  },
  {
    n: '02',
    title: 'Send the chore in plain words',
    body: '“Renew parking permit P-1002 for 6 months.” It explores the site and asks only when something is genuinely ambiguous.',
  },
  {
    n: '03',
    title: 'Read the receipt',
    body: 'It pauses at the one irreversible step to check your rules, then re-reads the page to prove the result — confirmation number plus the exact text it saw.',
  },
]

const PROOF = [
  { k: 'First run', v: '193.2s', note: '26 model calls' },
  { k: 'Compiled replay', v: '23.7s', note: '0 model calls' },
  { k: 'Cost after learning', v: '$0.000', note: 'per run' },
]

function ChannelChip({
  channel,
  active,
  onSelect,
}: {
  channel: Channel
  active: boolean
  onSelect: () => void
}) {
  const Icon = channel.icon
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={active}
      className={cn(
        'group flex min-w-0 flex-1 cursor-pointer flex-col items-center gap-2 rounded-2xl border px-0.5 py-3 transition-all duration-200 sm:px-1',
        'focus-visible:ring-olive-deep/50 focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-paper focus-visible:outline-none',
        active
          ? 'border-ink/12 bg-white shadow-[0_8px_24px_-16px_rgba(30,50,70,0.45)]'
          : 'border-transparent bg-transparent hover:bg-white/70',
      )}
    >
      <span
        className="grid size-9 shrink-0 place-items-center rounded-xl transition-colors duration-200"
        style={{
          background: active ? channel.accent : 'color-mix(in srgb, var(--color-ink) 5%, transparent)',
          color: active ? '#fff' : 'var(--color-ink-3)',
        }}
      >
        <Icon className="size-[18px]" />
      </span>
      <span
        className={cn(
          'w-full truncate text-center text-[10px] leading-none transition-colors duration-200 sm:text-[11px]',
          active ? 'text-ink' : 'text-ink-3 group-hover:text-ink-2',
        )}
      >
        {channel.name}
      </span>
    </button>
  )
}

export function ConnectSection({ className }: { className?: string }) {
  const [activeId, setActiveId] = useState(CHANNELS[0].id)
  const [copied, setCopied] = useState(false)
  const channel = CHANNELS.find((c) => c.id === activeId) ?? CHANNELS[0]
  const Icon = channel.icon

  const copyHandle = async () => {
    try {
      await navigator.clipboard.writeText(channel.handle)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1600)
    } catch {
      /* clipboard blocked (http, or permission denied) — the handle is on screen anyway */
    }
  }

  return (
    <section
      id="connect"
      className={cn('bg-paper px-4 py-16 sm:px-6 sm:py-24', className)}
      aria-labelledby="connect-heading"
    >
      <div className="mx-auto w-full max-w-[1120px]">
        {/* ── heading ───────────────────────────────────────────────────── */}
        <div className="max-w-2xl">
          <p className="font-mono text-[11px] tracking-[0.14em] text-ink-3 uppercase">
            02 — Connect
          </p>
          <h2
            id="connect-heading"
            className="serif-display mt-4 text-[clamp(2.25rem,6vw,3.5rem)] leading-[1.02] text-ink"
          >
            Scan once.
            <br />
            Then just text it.
          </h2>
          <p className="mt-6 max-w-xl text-[15px] leading-relaxed text-ink-2">
            Continuum lives in the thread you already use. Pick a channel, scan the code, and send
            the chore — it runs in a live cloud browser and reports back with proof.
          </p>
        </div>

        {/* ── the card ──────────────────────────────────────────────────── */}
        <div className="mt-10 overflow-hidden rounded-[32px] border border-hairline bg-paper-3 sm:mt-12 sm:rounded-[38px]">
          <div className="grid gap-px bg-hairline lg:grid-cols-[minmax(0,440px)_minmax(0,1fr)]">
            {/* QR panel */}
            <div className="min-w-0 bg-paper-3 p-6 sm:p-8">
              <div className="mx-auto w-full max-w-[380px]">
                <div className="rounded-[26px] bg-white p-5 shadow-[0_24px_60px_-40px_rgba(30,50,70,0.5)] sm:p-6">
                  <div className="flex items-center gap-2.5">
                    <span
                      className="grid size-7 shrink-0 place-items-center rounded-lg text-white"
                      style={{ background: channel.accent }}
                    >
                      <Icon className="size-[15px]" />
                    </span>
                    <span className="text-[13px] font-medium tracking-[-0.02em] text-ink">
                      {channel.name}
                    </span>
                    <span className="ml-auto rounded-md bg-paper-2 px-2 py-1 font-mono text-[9.5px] tracking-[0.08em] text-ink-3 uppercase">
                      Placeholder
                    </span>
                  </div>

                  <div className="mt-4">
                    <QrPlaceholder
                      key={channel.id}
                      seed={`continuum:${channel.id}`}
                      src={channel.qr}
                      logo={ContinuumMark}
                      accent="var(--color-ink)"
                      alt={`${channel.name} QR code`}
                    />
                  </div>

                  <p className="mt-4 font-mono text-[12px] tracking-[-0.01em] text-ink-2">
                    {channel.handle}
                  </p>
                  <p className="mt-2 text-[11.5px] leading-[1.5] text-ink-3">{channel.scanHint}</p>
                </div>

                {/* channel switcher — WhatsApp first, the rest right under it */}
                <div
                  className="mt-5 flex items-stretch gap-0.5 rounded-[20px] bg-paper-2 p-1.5 sm:gap-1"
                  role="group"
                  aria-label="Choose a channel"
                >
                  {CHANNELS.map((c) => (
                    <ChannelChip
                      key={c.id}
                      channel={c}
                      active={c.id === activeId}
                      onSelect={() => {
                        setActiveId(c.id)
                        setCopied(false)
                      }}
                    />
                  ))}
                </div>
              </div>
            </div>

            {/* steps + actions */}
            <div className="flex min-w-0 flex-col bg-paper-3 p-6 sm:p-8 lg:p-10">
              <ol className="space-y-7">
                {STEPS.map((s) => (
                  <li key={s.n} className="flex gap-4">
                    <span className="mt-[3px] font-mono text-[11px] text-ink-4">{s.n}</span>
                    <div className="min-w-0">
                      <h3 className="text-[15px] font-medium tracking-[-0.02em] text-ink">
                        {s.title}
                      </h3>
                      <p className="mt-1.5 text-[13.5px] leading-[1.55] text-ink-2">{s.body}</p>
                    </div>
                  </li>
                ))}
              </ol>

              <div className="mt-8 flex flex-wrap items-center gap-2.5">
                <a
                  href={channel.href}
                  className="focus-visible:ring-olive-deep/50 focus-visible:ring-offset-paper inline-flex h-[52px] items-center gap-2 rounded-[9px] bg-btn px-6 text-[14px] text-white transition-opacity duration-200 hover:opacity-90 focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none"
                >
                  {channel.action}
                  <ArrowUpRight className="size-4" strokeWidth={1.75} />
                </a>
                <button
                  type="button"
                  onClick={copyHandle}
                  className="focus-visible:ring-olive-deep/50 focus-visible:ring-offset-paper inline-flex h-[52px] cursor-pointer items-center gap-2 rounded-[9px] border border-ink/12 bg-white px-5 text-[14px] text-ink transition-colors duration-200 hover:bg-paper-2 focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none"
                >
                  {copied ? (
                    <Check className="size-4 text-olive-deep" strokeWidth={2} />
                  ) : (
                    <Copy className="size-4 text-ink-3" strokeWidth={1.75} />
                  )}
                  {copied ? 'Copied' : 'Copy handle'}
                </button>
              </div>

              <p className="mt-5 flex items-start gap-2 text-[12px] leading-[1.5] text-ink-3">
                <ShieldCheck className="mt-px size-4 shrink-0 text-olive-deep" strokeWidth={1.75} />
                <span>
                  It never passes the one irreversible step without checking your rules first. Every
                  result is re-read from the page and stored as a receipt.
                </span>
              </p>

              {/* measured numbers, straight from the runs table */}
              <div className="mt-auto grid grid-cols-3 gap-px overflow-hidden rounded-2xl border border-hairline bg-hairline pt-0 sm:mt-10">
                {PROOF.map((p) => (
                  <div key={p.k} className="min-w-0 bg-white px-3 py-4 sm:px-4">
                    <p className="text-[10.5px] leading-tight text-ink-3">{p.k}</p>
                    <p className="serif-display mt-1.5 text-[22px] leading-none text-ink sm:text-[26px]">
                      {p.v}
                    </p>
                    <p className="mt-1.5 font-mono text-[9.5px] text-ink-4">{p.note}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}

export default ConnectSection
