import { useEffect, useRef, useState } from 'react'
import { QrPlaceholder } from '@/components/ui/qr-placeholder'
import { ContinuumMark } from '@/components/ui/channel-icons'
import { CHANNELS } from '@/lib/channels'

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
export function HeroQrPanel() {
  const [picked, setPicked] = useState(CHANNELS[0].id)
  const [shown, setShown] = useState(CHANNELS[0].id)
  const [leaving, setLeaving] = useState(false)
  const timer = useRef<number | undefined>(undefined)

  useEffect(() => () => window.clearTimeout(timer.current), [])

  const choose = (id: string) => {
    if (id === picked) return
    setPicked(id) // the row reacts instantly…
    setLeaving(true) // …while the card blurs out and back in on the new code
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      setShown(id)
      setLeaving(false)
    }, SWAP_MS)
  }

  const channel = CHANNELS.find((c) => c.id === shown) ?? CHANNELS[0]
  const Icon = channel.icon

  return (
    <>
      <div className={leaving ? 'qrcard swap out' : 'qrcard swap'}>
        <div className="qrhead">
          <i style={{ background: channel.accent }}>
            <Icon />
          </i>
          <b>{channel.name}</b>
          <u>Placeholder</u>
        </div>
        <div className="qrbox">
          <QrPlaceholder
            key={channel.id}
            seed={`continuum:${channel.id}`}
            src={channel.qr}
            logo={ContinuumMark}
            accent="var(--color-ink)"
            alt={`${channel.name} QR code`}
          />
        </div>
        <div className="qrfoot">
          <b>{channel.handle}</b>
        </div>
      </div>

      <div className="qrchips" role="group" aria-label="Choose a channel">
        {CHANNELS.map((c) => {
          const ChipIcon = c.icon
          const on = c.id === picked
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
    </>
  )
}

export default HeroQrPanel
