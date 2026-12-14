import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { FlooLandingScroll } from '@/components/ui/floo-landing-scroll'
import { HeroQrPanel } from '@/components/ui/hero-qr-panel'
import { ConnectSection } from '@/components/ui/connect-section'
import { PhoneGate } from '@/components/ui/phone-gate'
import { SiteFooter } from '@/components/ui/site-footer'

/** Where in the hero's own scroll story the connect screen is fully assembled. */
const CONNECT_AT = 0.58
/** Below this width the hero's fixed canvas is too small to scan from. */
const HERO_USABLE_PX = 1024

/** Fills the hero's `#qrslot` once the component's markup is in the DOM. */
function HeroQrSlot() {
  const [slot, setSlot] = useState<HTMLElement | null>(null)
  // One-shot sync with an external DOM system: the hero writes its markup with
  // dangerouslySetInnerHTML, so #qrslot does not exist until after that commit.
  // eslint-disable-next-line react/set-state-in-effect
  useEffect(() => setSlot(document.getElementById('qrslot')), [])
  return slot ? createPortal(<HeroQrPanel />, slot) : null
}

export default function App() {
  const heroRef = useRef<HTMLDivElement>(null)
  const [admitted, setAdmitted] = useState(false)

  // Nothing scrolls until a number is registered — not the page, and not the
  // hero's own scroll box, which has its story on an inner scroller.
  useEffect(() => {
    const scroller = heroRef.current?.querySelector<HTMLElement>('.fld')
    const root = document.documentElement
    if (admitted) {
      root.style.overflow = ''
      if (scroller) scroller.style.overflow = ''
      return
    }
    root.style.overflow = 'hidden'
    window.scrollTo(0, 0)
    if (scroller) {
      scroller.style.overflow = 'hidden'
      scroller.scrollTop = 0
    }
    return () => {
      root.style.overflow = ''
      if (scroller) scroller.style.overflow = ''
    }
  }, [admitted])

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

  const admit = useCallback(() => setAdmitted(true), [])

  return (
    <>
      <PhoneGate onAdmit={admit} />
      <main>
        <div ref={heroRef}>
          <FlooLandingScroll />
          <HeroQrSlot />
        </div>
        {/* The hero carries the codes on wide screens; this is the usable version below that. */}
        <ConnectSection className="lg:hidden" />
      </main>
      <SiteFooter />
    </>
  )
}
