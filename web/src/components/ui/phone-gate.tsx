import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Check, Loader2 } from 'lucide-react'
import { ContinuumMark } from '@/components/ui/channel-icons'
import { CHANNELS } from '@/lib/channels'

const STORE_KEY = 'continuum_phone'

/** Remembered number, so a reload does not gate someone who already signed up. */
function remembered(): string | null {
  try {
    return window.localStorage.getItem(STORE_KEY)
  } catch {
    return null
  }
}

export interface PhoneGateProps {
  /** Runs once the number is registered, to release the page. */
  onAdmit: () => void
}

/**
 * Stands over the landing page until a number is registered with the agent.
 * The page itself is frozen by `App` while this is up.
 */
export function PhoneGate({ onAdmit }: PhoneGateProps) {
  const [open, setOpen] = useState(() => remembered() === null)
  const [phone, setPhone] = useState('')
  const [channel, setChannel] = useState(CHANNELS[0].id)
  const [state, setState] = useState<'idle' | 'sending' | 'done'>('idle')
  const [error, setError] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)

  // already registered on a previous visit — let them straight through
  useEffect(() => {
    if (!open) onAdmit()
  }, [open, onAdmit])

  useEffect(() => {
    if (open) input.current?.focus()
  }, [open])

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (state !== 'idle') return
    if (phone.replace(/\D/g, '').length < 7) {
      setError('That does not look like a phone number.')
      return
    }
    setError(null)
    setState('sending')
    try {
      const res = await fetch('/api/signup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ phone, channel }),
      })
      if (!res.ok) throw new Error(String(res.status))
      const data = (await res.json()) as { phone?: string }
      try {
        window.localStorage.setItem(STORE_KEY, data.phone ?? phone)
      } catch {
        /* private window — the gate just reappears next visit */
      }
      setState('done')
      window.setTimeout(() => {
        setOpen(false)
        onAdmit()
      }, 620)
    } catch {
      setState('idle')
      setError('Could not reach the agent. Try again.')
    }
  }

  if (!open) return null

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-paper/55 px-4 backdrop-blur-xl"
      role="dialog"
      aria-modal="true"
      aria-labelledby="gate-title"
    >
      <div className="w-full max-w-[420px] rounded-[26px] border border-hairline bg-white p-7 shadow-[0_40px_90px_-50px_rgba(20,40,60,0.6)] sm:p-8">
        <div className="flex items-center gap-2.5">
          <ContinuumMark className="size-7 rounded-lg text-ink" />
          <span className="text-[17px] font-medium tracking-[-0.03em] text-ink">Continuum</span>
        </div>

        <h2 id="gate-title" className="serif-display mt-6 text-[34px] leading-[1.05] text-ink">
          What&rsquo;s your number?
        </h2>
        <p className="mt-3 text-[13.5px] leading-[1.5] text-ink-2">
          This is the thread your agent replies on. We register it, then you&rsquo;re in.
        </p>

        <form onSubmit={submit} className="mt-6">
          <label className="sr-only" htmlFor="gate-phone">
            Phone number
          </label>
          <input
            ref={input}
            id="gate-phone"
            type="tel"
            inputMode="tel"
            autoComplete="tel"
            placeholder="+1 555 014 2200"
            value={phone}
            disabled={state !== 'idle'}
            onChange={(e) => {
              setPhone(e.target.value)
              setError(null)
            }}
            className="focus:border-olive-deep h-[54px] w-full rounded-[11px] border border-ink/14 bg-paper-3 px-4 font-mono text-[15px] text-ink transition-colors outline-none placeholder:text-ink-4 disabled:opacity-60"
          />

          <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="Reply on">
            {CHANNELS.map((c) => {
              const Icon = c.icon
              const on = c.id === channel
              return (
                <button
                  key={c.id}
                  type="button"
                  aria-pressed={on}
                  onClick={() => setChannel(c.id)}
                  className={`flex cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1.5 text-[11.5px] transition-colors duration-200 ${
                    on
                      ? 'border-ink/14 bg-paper-2 text-ink'
                      : 'border-transparent text-ink-3 hover:bg-paper-2'
                  }`}
                >
                  <Icon
                    className="size-3.5"
                    style={on ? { color: c.accent } : undefined}
                  />
                  {c.name}
                </button>
              )
            })}
          </div>

          {error ? (
            <p role="alert" className="mt-3 text-[12.5px] text-[#9b4a4a]">
              {error}
            </p>
          ) : null}

          <button
            type="submit"
            disabled={state !== 'idle'}
            className="mt-5 inline-flex h-[54px] w-full cursor-pointer items-center justify-center gap-2 rounded-[11px] bg-btn text-[14px] text-white transition-opacity duration-200 hover:opacity-90 disabled:cursor-default disabled:opacity-100"
          >
            {state === 'sending' ? (
              <>
                <Loader2 className="size-4 animate-spin" strokeWidth={2} />
                Registering&hellip;
              </>
            ) : state === 'done' ? (
              <>
                <Check className="size-4" strokeWidth={2.4} />
                You&rsquo;re in
              </>
            ) : (
              <>
                Get started
                <ArrowRight className="size-4" strokeWidth={1.9} />
              </>
            )}
          </button>
        </form>

        <p className="mt-4 text-[11.5px] leading-[1.5] text-ink-3">
          Your number is stored only to route the agent&rsquo;s replies back to you.
        </p>
      </div>
    </div>
  )
}

export default PhoneGate
