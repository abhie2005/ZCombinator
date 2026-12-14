import { useId } from 'react'

export interface AgentJoinFormProps {
  phone: string
  onPhoneChange: (phone: string) => void
  onJoin: () => void
  pending: boolean
  error: string
}

export function AgentJoinForm({ phone, onPhoneChange, onJoin, pending, error }: AgentJoinFormProps) {
  const id = useId()

  return (
    <form
      className="join-form grid w-full gap-3 rounded-[26px] bg-white p-5"
      onSubmit={(event) => {
        event.preventDefault()
        onJoin()
      }}
    >
      <label htmlFor={id} className="text-sm font-medium text-ink">
        Your phone number
      </label>
      <input
        id={id}
        type="tel"
        autoComplete="tel"
        placeholder="+1 415 555 0123"
        required
        value={phone}
        onChange={(event) => onPhoneChange(event.target.value)}
        aria-describedby={error ? id + '-error' : undefined}
        disabled={pending}
        className="rounded-lg border border-hairline px-3 py-2.5 text-base text-ink"
      />
      <button
        type="submit"
        disabled={pending}
        className="cursor-pointer rounded-lg bg-btn px-3 py-2.5 text-sm text-white disabled:cursor-wait disabled:opacity-70"
      >
        {pending ? 'Getting your agent number…' : 'Get my agent number'}
      </button>
      {error && (
        <p id={id + '-error'} role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
    </form>
  )
}
