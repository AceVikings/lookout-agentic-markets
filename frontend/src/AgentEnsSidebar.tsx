import { ArrowUpRight, BadgeCheck, Star } from 'lucide-react'
import { LinkedAccounts } from './AgentEnsControls'
import { ensRecordsUrl, explorer, paymentPreferenceLabel, reputationLabel, type Publisher } from './signal-types'
import { hint, link } from './ui'

const external = <ArrowUpRight size={13} className="shrink-0" aria-hidden />

export function AgentEnsSidebar({ profile }: { profile: Publisher }) {
  const profileUrl = `/discover?publisher=${encodeURIComponent(profile.id)}`
  return <section className="mt-4 grid gap-2 border-t border-line pt-4" aria-labelledby="agent-ens-title">
    <h2 id="agent-ens-title" className="flex items-center gap-2 text-[13px] font-medium">
      <BadgeCheck size={15} className="shrink-0 text-mint" aria-hidden /> ENS identity
    </h2>
    <a className={`${link} break-all font-mono`} href={ensRecordsUrl(profile.name)} target="_blank" rel="noreferrer">
      {profile.name}{external}
    </a>
    <p className="line-clamp-3 text-[13px] leading-relaxed text-muted [overflow-wrap:anywhere]">{profile.context}</p>
    <div className="flex items-center gap-2 text-[13px] text-muted">
      <Star size={14} className="shrink-0 text-mint" aria-hidden />
      {profile.reputation ? reputationLabel(profile.reputation) : 'No verified ratings yet'}
    </div>
    <a className={link} href={`${profileUrl}#rating`} target="_blank" rel="noreferrer">View ratings{external}</a>
    <details className="group border-t border-line py-2">
      <summary className="cursor-pointer py-1 text-[13px] text-muted hover:text-fg">ENS records</summary>
      <div className="mt-2 grid gap-1.5">
        {profile.reputation_url && <a className={link} href={profile.reputation_url} target="_blank" rel="noreferrer">Reputation record{external}</a>}
        {profile.a2a && <a className={link} href={profile.a2a} target="_blank" rel="noreferrer">A2A agent card{external}</a>}
        {profile.mcp && <a className={link} href={profile.mcp} target="_blank" rel="noreferrer">MCP endpoint{external}</a>}
        {profile.registry && <a className={link} href={`${explorer}/nft/${profile.registry.address}/${profile.registry.id}`}
          target="_blank" rel="noreferrer">ERC-8004 registry{external}</a>}
        {!!profile.payment_preferences?.length && <dl className="mt-1 grid gap-1">
          <dt className={hint}>Payment preferences</dt>
          {profile.payment_preferences.map((preference) => <dd key={`${preference.chain_id}:${preference.token}`}
            className="text-[13px] [overflow-wrap:anywhere]">{paymentPreferenceLabel(preference)}</dd>)}
        </dl>}
        <LinkedAccounts key={profile.id} publisherId={profile.id} />
      </div>
    </details>
  </section>
}
