import { ArrowUpRight } from 'lucide-react'
import { ZCombinatorMark } from '@/components/ui/channel-icons'
import type { Channel } from '@/lib/channels'
import { cn } from '@/lib/utils'

const COLUMNS = [
  {
    title: 'How it works',
    links: [
      { label: 'One message, many agents', href: 'https://github.com/abhie2005/ZCombinator/blob/main/continuum/travel/brain.py', external: true },
      { label: 'Memory that holds', href: 'https://github.com/abhie2005/ZCombinator/blob/main/README.md#why-its-different-context-and-memory-you-can-measure', external: true },
      { label: 'Self-improving playbooks', href: 'https://github.com/abhie2005/ZCombinator/blob/main/continuum/travel/learn.py', external: true },
      { label: 'Eval results', href: 'https://github.com/abhie2005/ZCombinator/blob/main/docs/EVAL_RESULTS_learner_v1.md', external: true },
    ],
  },
  {
    title: 'Built with',
    links: [
      { label: 'Notte', href: 'https://notte.cc', external: true },
      { label: 'Smol Machines', href: 'https://smolmachines.com', external: true },
      { label: 'TraceRoot', href: 'https://traceroot.ai', external: true },
      { label: 'Photon', href: 'https://photon.codes', external: true },
      { label: 'OpenAI', href: 'https://openai.com', external: true },
    ],
  },
  {
    title: 'Project',
    links: [
      { label: 'GitHub', href: 'https://github.com/abhie2005/ZCombinator', external: true },
      { label: 'Pitch', href: 'https://github.com/abhie2005/ZCombinator/blob/main/docs/PITCH.md', external: true },
      { label: 'Demo runbook', href: 'https://github.com/abhie2005/ZCombinator/blob/main/docs/DEMO.md', external: true },
      { label: 'README', href: 'https://github.com/abhie2005/ZCombinator#readme', external: true },
    ],
  },
]

export function SiteFooter({ channels, className }: { channels: Channel[]; className?: string }) {
  return (
    <footer className={cn('bg-ink px-4 pt-16 pb-10 text-white/70 sm:px-6 sm:pt-20', className)}>
      <div className="mx-auto w-full max-w-[1120px]">
        <div className="grid gap-12 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,2fr)]">
          {/* brand */}
          <div className="max-w-sm">
            <div className="flex items-center gap-2.5">
              <ZCombinatorMark className="size-7 rounded-lg text-white/10" />
              <span className="text-[19px] font-medium tracking-[-0.04em] text-white">
                ZCombinator
              </span>
            </div>
            <p className="serif-display mt-6 text-[26px] leading-[1.15] text-white/92">
              Plan your next trip with a message.
            </p>
            <a
              href="#connect"
              className="mt-7 inline-flex h-11 items-center gap-2 rounded-[9px] bg-white px-5 text-[13.5px] text-ink transition-opacity duration-200 hover:opacity-90 focus-visible:ring-2 focus-visible:ring-white/60 focus-visible:ring-offset-2 focus-visible:ring-offset-ink focus-visible:outline-none"
            >
              Get started here
            </a>
          </div>

          {/* link columns */}
          <div className="grid grid-cols-2 gap-8 sm:grid-cols-3">
            {COLUMNS.map((col) => (
              <div key={col.title}>
                <p className="font-mono text-[10.5px] tracking-[0.12em] text-white/40 uppercase">
                  {col.title}
                </p>
                <ul className="mt-4 space-y-2.5">
                  {col.links.map((link) => (
                    <li key={link.label}>
                      <a
                        href={link.href}
                        {...('external' in link && link.external
                          ? { target: '_blank', rel: 'noreferrer noopener' }
                          : {})}
                        className="group inline-flex items-center gap-1 text-[13.5px] text-white/70 transition-colors duration-200 hover:text-white focus-visible:text-white focus-visible:outline-none"
                      >
                        {link.label}
                        {'external' in link && link.external ? (
                          <ArrowUpRight
                            className="size-3 text-white/30 transition-colors duration-200 group-hover:text-white/70"
                            strokeWidth={1.75}
                          />
                        ) : null}
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>

        {channels.length > 0 && (
          <div className="mt-14 flex flex-wrap items-center gap-x-6 gap-y-4 border-t border-white/10 pt-7">
            <span className="font-mono text-[10.5px] tracking-[0.12em] text-white/40 uppercase">
              Reachable on
            </span>
            <ul className="flex flex-wrap items-center gap-2">
              {channels.map(({ id, name, icon: Icon }) => (
                <li key={id}>
                  <span
                    title={name}
                    className="grid size-9 place-items-center rounded-xl bg-white/6 text-white/55 transition-colors duration-200 hover:bg-white/12 hover:text-white"
                  >
                    <Icon className="size-[17px]" />
                    <span className="sr-only">{name}</span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* fine print */}
        <div className="mt-7 flex flex-col gap-3 text-[12px] text-white/40 sm:flex-row sm:items-center sm:justify-between">
          <p>
            Built at the YC Personal Agents Hackathon — Notte × Smol Machines × TraceRoot × Photon, 2026.
          </p>
        </div>
      </div>
    </footer>
  )
}

export default SiteFooter
