import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { FlooLandingScroll } from '@/components/ui/floo-landing-scroll'
import { HeroQrPanel } from '@/components/ui/hero-qr-panel'
import { ConnectSection } from '@/components/ui/connect-section'
import { SiteFooter } from '@/components/ui/site-footer'
import { fetchChannels, joinAgent, type Channel, type JoinResult } from '@/lib/channels'
import type { AgentJoinFormProps } from '@/components/ui/agent-join-form'

/** Where in the hero's own scroll story the connect screen is fully assembled. */
const CONNECT_AT = 0.58
/** Below this width the hero's fixed canvas is too small to scan from. */
const HERO_USABLE_PX = 1024

/** Fills the hero's `#qrslot` once the component's markup is in the DOM. */
function HeroQrSlot(props: Parameters<typeof HeroQrPanel>[0]) {
  const [slot, setSlot] = useState<HTMLElement | null>(null)
  // One-shot sync with an external DOM system: the hero writes its markup with
  // dangerouslySetInnerHTML, so #qrslot does not exist until after that commit.
  // eslint-disable-next-line react/set-state-in-effect
  useEffect(() => setSlot(document.getElementById('qrslot')), [])
  return slot ? createPortal(<HeroQrPanel {...props} />, slot) : null
}

export default function App() {
  const heroRef = useRef<HTMLDivElement>(null)
  const [publicChannels, setPublicChannels] = useState<Channel[]>([])
  const [joined, setJoined] = useState<JoinResult>()
  const [phone, setPhone] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const channels = joined?.channels ?? publicChannels

  const join = async () => {
    if (pending) return
    const number = phone.trim()
    if (!number) {
      setError('Enter your phone number.')
      return
    }

    setPending(true)
    setError('')
    try {
      setJoined(await joinAgent(number))
      setPhone('')
    } catch (failure) {
      setError(failure instanceof Error && failure.message !== 'Failed to fetch'
        ? failure.message
        : 'Could not get your agent number. Try again.')
    } finally {
      setPending(false)
    }
  }

  const joinForm: AgentJoinFormProps | undefined = joined
    ? undefined
    : { phone, onPhoneChange: setPhone, onJoin: join, pending, error }

  useEffect(() => {
    const controller = new AbortController()
    fetchChannels(controller.signal).then(setPublicChannels).catch(() => {
      // Keep the empty state when the endpoint is unavailable.
    })
    return () => controller.abort()
  }, [])

  // The hero's calls to action lead to the codes. On a wide screen that means
  // its own second screen; on a narrow one, the responsive section below,
  // because the hero shrinks its 1440px canvas too far to be usable.
  useEffect(() => {
    const host = heroRef.current
    if (!host) return
    const scroller = host.querySelector<HTMLElement>('.fld')
    if (!scroller) return

    const jump = (event: Event) => {
      event.preventDefault()
      if (window.innerWidth < HERO_USABLE_PX) {
        document.getElementById('connect')?.scrollIntoView({ behavior: 'smooth' })
        return
      }
      const max = Math.max(1, scroller.scrollHeight - scroller.clientHeight)
      scroller.scrollTo({ top: CONNECT_AT * max, behavior: 'smooth' })
    }

    const ctas = [...host.querySelectorAll<HTMLAnchorElement>('#cta, .wl, #gocta')]
    ctas.forEach((el) => el.addEventListener('click', jump))
    return () => ctas.forEach((el) => el.removeEventListener('click', jump))
  }, [])

  return (
    <>
      <main>
        <div ref={heroRef}>
          <FlooLandingScroll />
          <HeroQrSlot channels={channels} joinForm={joinForm} message={joined?.message} />
        </div>
        {/* The hero carries the codes on wide screens; this is the usable version below that. */}
        <ConnectSection channels={channels} joinForm={joinForm} message={joined?.message} className="lg:hidden" />
      </main>
      <SiteFooter channels={channels} />
    </>
  )
}
