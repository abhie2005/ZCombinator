import { useState } from 'react'
import { ArrowUpRight, Check, Copy } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { AgentJoinForm, type AgentJoinFormProps } from '@/components/ui/agent-join-form'
import { TRAVEL_PITCH, type Channel } from '@/lib/channels'
import { cn } from '@/lib/utils'

const STEPS = [
  {
    n: '01',
    title: 'Get your agent number',
    body: 'Enter your phone number, then scan the code or open your messaging app.',
  },
  {
    n: '02',
    title: 'Send your travel request',
    body: 'For example, ask when you and a friend are both free for a Yosemite hike and whether a rental car is available.',
  },
  {
    n: '03',
    title: 'Get the options in the same thread',
    body: 'ZCombinator brings the dates and live travel options back to the conversation.',
  },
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

export function ConnectSection({
  channels,
  joinForm,
  message,
  className,
}: {
  channels: Channel[]
  joinForm?: AgentJoinFormProps
  message?: string
  className?: string
}) {
  const [activeId, setActiveId] = useState<string>()
  const [copied, setCopied] = useState(false)
  const channel = channels.find((c) => c.id === activeId) ?? channels[0]
  const Icon = channel?.icon

  const copyHandle = async () => {
    if (!channel) return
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
            Get your agent number.
            <br />
            Then just text it.
          </h2>
          <p className="mt-6 max-w-xl text-[15px] leading-relaxed text-ink-2">
            {TRAVEL_PITCH}
          </p>
        </div>

        <div className="mt-10 overflow-hidden rounded-[32px] border border-hairline bg-paper-3 sm:mt-12 sm:rounded-[38px]">
          <div className="grid gap-px bg-hairline lg:grid-cols-[minmax(0,440px)_minmax(0,1fr)]">
            {/* QR panel */}
            <div className="min-w-0 bg-paper-3 p-6 sm:p-8">
              <div className="mx-auto grid w-full max-w-[380px] gap-5">
                {joinForm && <AgentJoinForm {...joinForm} />}
                {message && <p role="status" className="text-sm text-ink-2">{message}</p>}
                {channel && Icon && (
                  <>                  <div className="rounded-[26px] bg-white p-5 shadow-[0_24px_60px_-40px_rgba(30,50,70,0.5)] sm:p-6">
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
                  </div>

                  <div className="mt-4">
                    <QRCodeSVG
                      value={channel.href}
                      title={`${channel.name} QR code`}
                      marginSize={4}
                      className="h-auto w-full"
                    />
                  </div>

                  <p className="mt-4 font-mono text-[12px] tracking-[-0.01em] text-ink-2">
                    {channel.handle}
                  </p>
                  <p className="mt-2 text-[11.5px] leading-[1.5] text-ink-3">{channel.scanHint}</p>
                </div>

                {/* channel switcher — WhatsApp first, the rest right under it */}
                <div
                  className="flex items-stretch gap-0.5 rounded-[20px] bg-paper-2 p-1.5 sm:gap-1"
                  role="group"
                  aria-label="Choose a channel"
                >
                  {channels.map((c) => (
                    <ChannelChip
                      key={c.id}
                      channel={c}
                      active={c.id === channel.id}
                      onSelect={() => {
                        setActiveId(c.id)
                        setCopied(false)
                      }}
                    />
                  ))}
                </div>
                  </>
                )}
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

              {channel && (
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
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}

export default ConnectSection
