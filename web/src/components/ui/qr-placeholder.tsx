import { useMemo, type ComponentType, type SVGProps } from 'react'
import { cn } from '@/lib/utils'

const MODULES = 29 // odd, so the logo knockout sits dead centre
const QUIET = 2
const SPAN = MODULES + QUIET * 2

/** Deterministic 32-bit hash → the same seed always paints the same code. */
function seedFrom(text: string) {
  let h = 2166136261
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return h >>> 0
}

function mulberry32(seed: number) {
  let a = seed
  return () => {
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

/** True for modules owned by QR's fixed structure, which must not be randomised. */
function isReserved(x: number, y: number) {
  const n = MODULES - 1
  const finderGap = (fx: number, fy: number) =>
    x >= fx - 1 && x <= fx + 7 && y >= fy - 1 && y <= fy + 7
  if (finderGap(0, 0) || finderGap(n - 6, 0) || finderGap(0, n - 6)) return true
  // alignment block, bottom-right
  if (x >= n - 8 && x <= n - 4 && y >= n - 8 && y <= n - 4) return true
  // timing tracks
  if (x === 6 || y === 6) return true
  // logo knockout
  const c = (MODULES - 1) / 2
  return Math.abs(x - c) <= 3 && Math.abs(y - c) <= 3
}

function Finder({ x, y }: { x: number; y: number }) {
  return (
    <g transform={`translate(${x} ${y})`}>
      <rect width="7" height="7" rx="1.8" fill="currentColor" />
      <rect x="1" y="1" width="5" height="5" rx="1.1" fill="var(--qr-bg,#fff)" />
      <rect x="2" y="2" width="3" height="3" rx="0.7" fill="currentColor" />
    </g>
  )
}

export interface QrPlaceholderProps {
  /** Stable seed — same channel, same pattern across renders. */
  seed: string
  /** Real QR image. Drop a PNG/SVG in `public/qr/` and pass its path to go live. */
  src?: string
  /** Mark shown in the centre knockout. */
  logo?: ComponentType<SVGProps<SVGSVGElement>>
  /** Tint for the centre mark and the "not a real code yet" label. */
  accent?: string
  alt?: string
  className?: string
}

/**
 * Stand-in for a real QR code: correct silhouette (finders, timing tracks,
 * alignment block, centre logo), deterministic noise in the data area.
 * Pass `src` once the real code exists and this renders that instead.
 */
export function QrPlaceholder({
  seed,
  src,
  logo: Logo,
  accent = 'var(--color-olive-deep)',
  alt = 'QR code',
  className,
}: QrPlaceholderProps) {
  const dots = useMemo(() => {
    const rand = mulberry32(seedFrom(seed))
    const out: { x: number; y: number }[] = []
    for (let y = 0; y < MODULES; y++) {
      for (let x = 0; x < MODULES; x++) {
        if (isReserved(x, y)) continue
        if (rand() > 0.52) out.push({ x, y })
      }
    }
    return out
  }, [seed])

  if (src) {
    return (
      <img
        src={src}
        alt={alt}
        className={cn('block aspect-square w-full rounded-[14px] object-contain', className)}
      />
    )
  }

  const n = MODULES - 1
  const c = (MODULES - 1) / 2

  return (
    <svg
      viewBox={`0 0 ${SPAN} ${SPAN}`}
      role="img"
      aria-label={`${alt} — placeholder`}
      className={cn('block aspect-square w-full text-ink', className)}
    >
      <rect width={SPAN} height={SPAN} rx="3" fill="var(--qr-bg,#fff)" />
      <g transform={`translate(${QUIET} ${QUIET})`}>
        {dots.map((d) => (
          <rect
            key={`${d.x}-${d.y}`}
            x={d.x + 0.1}
            y={d.y + 0.1}
            width="0.8"
            height="0.8"
            rx="0.26"
            fill="currentColor"
          />
        ))}
        {/* timing tracks */}
        {Array.from({ length: MODULES - 14 }, (_, i) => i + 7).map((i) =>
          i % 2 === 0 ? (
            <g key={`t-${i}`}>
              <rect x={i + 0.1} y={6.1} width="0.8" height="0.8" rx="0.26" fill="currentColor" />
              <rect x={6.1} y={i + 0.1} width="0.8" height="0.8" rx="0.26" fill="currentColor" />
            </g>
          ) : null,
        )}
        <Finder x={0} y={0} />
        <Finder x={n - 6} y={0} />
        <Finder x={0} y={n - 6} />
        {/* alignment block */}
        <g transform={`translate(${n - 8} ${n - 8})`}>
          <rect width="5" height="5" rx="1.2" fill="currentColor" />
          <rect x="1" y="1" width="3" height="3" rx="0.8" fill="var(--qr-bg,#fff)" />
          <rect x="2" y="2" width="1" height="1" rx="0.3" fill="currentColor" />
        </g>
        {/* centre knockout + mark */}
        <rect
          x={c - 3.2}
          y={c - 3.2}
          width="7.4"
          height="7.4"
          rx="2"
          fill="var(--qr-bg,#fff)"
        />
        {Logo ? (
          <g transform={`translate(${c - 2} ${c - 2}) scale(${5 / 24})`} style={{ color: accent }}>
            <Logo width={24} height={24} />
          </g>
        ) : (
          <rect
            x={c - 1.6}
            y={c - 1.6}
            width="4.2"
            height="4.2"
            rx="1.2"
            fill={accent}
          />
        )}
      </g>
    </svg>
  )
}

export default QrPlaceholder
