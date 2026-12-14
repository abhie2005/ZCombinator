import { useEffect, useRef, useState } from 'react'
import { QRCodeSVG } from 'qrcode.react'
import { AgentJoinForm, type AgentJoinFormProps } from '@/components/ui/agent-join-form'
import type { Channel } from '@/lib/channels'

/** Length of the fade-out before the new code is painted. Matches `.swap` in the hero CSS. */
const SWAP_MS = 200

/**
 * The connect screen inside the hero's scroll story: one code, with the
 * channel row beneath it. Portaled into `#qrslot`, so the hero's fixed
 * 1440x1036 canvas does the positioning and this only owns the state.
 *
 * Styling lives in the hero's own CSS blob (`.qrcard`, `.qrchip`, …) rather
 * than Tailwind — the component's `.fld *` reset is injected after our
 * stylesheet and would win against utility classes.
 */
export function HeroQrPanel({
  channels,
  joinForm,
  message,
}: {
  channels: Channel[]
  joinForm?: AgentJoinFormProps
  message?: string
}) {
  const [picked, setPicked] = useState<string>()
  const [shown, setShown] = useState<string>()
  const [leaving, setLeaving] = useState(false)
  const timer = useRef<number | undefined>(undefined)

  useEffect(() => () => window.clearTimeout(timer.current), [])

  const channel = channels.find((c) => c.id === shown) ?? channels[0]
  const form = joinForm && <AgentJoinForm {...joinForm} />
  const status = message && <p className="qrmessage" role="status">{message}</p>
  if (!channel) return <>{form}{status}</>

  const selectedId = picked ?? channel.id
  const choose = (id: string) => {
    if (id === selectedId) return
    setPicked(id) // the row reacts instantly…
    setLeaving(true) // …while the card blurs out and back in on the new code
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      setShown(id)
      setLeaving(false)
    }, SWAP_MS)
  }

  const Icon = channel.icon

  return (
    <>
      {form}
      <div className={leaving ? 'qrcard swap out' : 'qrcard swap'}>
        <div className="qrhead">
          <i style={{ background: channel.accent }}>
            <Icon />
          </i>
          <b>{channel.name}</b>
        </div>
        <div className="qrbox">
          <QRCodeSVG
            value={channel.href}
            title={`${channel.name} QR code`}
            marginSize={4}
            size={352}
          />
        </div>
        <div className="qrfoot">
          <b>{channel.handle}</b>
          <a className="qraction" href={channel.href}>{channel.action}</a>
        </div>
      </div>

      <div className="qrchips" role="group" aria-label="Choose a channel">
        {channels.map((c) => {
          const ChipIcon = c.icon
          const on = c.id === selectedId
          return (
            <button
              key={c.id}
              type="button"
              className={on ? 'qrchip on' : 'qrchip'}
              aria-pressed={on}
              onClick={() => choose(c.id)}
            >
              <i style={on ? { background: c.accent } : undefined}>
                <ChipIcon />
              </i>
              <span>{c.name}</span>
            </button>
          )
        })}
      </div>
      {status}
    </>
  )
}

export default HeroQrPanel
