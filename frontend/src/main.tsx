import '@fontsource/inter/latin-400.css'
import '@fontsource/inter/latin-500.css'
import '@fontsource/inter/latin-600.css'
import './styles.css'
import { Landing } from './Landing'
import { Workspace } from './Workspace'
import { PublishedAgentProfile } from './PublishedAgentProfile'
import { ArrowRight } from 'lucide-react'
import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import type { WalletAccessState } from './WalletAccess'
import { pillLight, pillOutline } from './ui'

const appId = import.meta.env.VITE_PRIVY_APP_ID?.trim()
const pendingWorkspaceKey = 'lookout:open-workspace-after-sign-in'

function isWorkspacePath() {
  return /^\/app(?:\/settings)?\/?$/.test(window.location.pathname)
}

function Lookout({ wallet, loading = false, loadFailed = false }: {
  wallet?: WalletAccessState
  loading?: boolean
  loadFailed?: boolean
}) {
  const [workspace, setWorkspace] = useState(isWorkspacePath)
  const [signOutError, setSignOutError] = useState(false)
  const ready = wallet?.ready === true
  const authenticated = ready && wallet.authenticated
  const waiting = loading || (wallet !== undefined && !ready)

  useEffect(() => {
    function onHistoryChange() {
      setWorkspace(isWorkspacePath())
    }
    window.addEventListener('popstate', onHistoryChange)
    return () => window.removeEventListener('popstate', onHistoryChange)
  }, [])

  useEffect(() => {
    if (authenticated && sessionStorage.getItem(pendingWorkspaceKey)) openApp()
  }, [authenticated])

  function openApp() {
    sessionStorage.removeItem(pendingWorkspaceKey)
    if (!isWorkspacePath()) {
      window.history.pushState(null, '', '/app')
      setWorkspace(true)
      window.scrollTo(0, 0)
    }
  }

  function getStarted() {
    if (waiting) return
    if (wallet && !authenticated) {
      sessionStorage.setItem(pendingWorkspaceKey, '1')
      wallet.login()
    } else {
      openApp()
    }
  }

  async function signOut() {
    if (!wallet) return
    setSignOutError(false)
    try {
      await wallet.logout()
      window.history.replaceState(null, '', '/')
      setWorkspace(false)
      window.scrollTo(0, 0)
    } catch {
      setSignOutError(true)
    }
  }

  if (workspace && !authenticated) {
    return (
      <main className="mx-auto w-[calc(100%-24px)] max-w-[1136px] pt-[clamp(20px,4vw,48px)] pb-8 sm:w-[calc(100%-48px)]">
        <a className="flex items-center gap-3 font-semibold" href="/">
          <span className="brand-eyes" aria-hidden="true"><span /><span /></span>
          Lookout
        </a>
        <section className="mt-11 [&_p]:mb-3.5 [&_p]:text-muted" aria-labelledby="sign-in-title">
          <h1 id="sign-in-title" className="mb-4 text-[clamp(26px,4vw,42px)] font-medium tracking-[-0.03em]">Sign in to Lookout</h1>
          {waiting ? <p role="status">Checking your session…</p> : !appId ? (
            <p role="alert">Sign-in is unavailable. This deployment needs a Privy App ID.</p>
          ) : loadFailed ? (
            <>
              <p role="alert">Sign-in couldn’t load.</p>
              <button className={pillOutline} onClick={() => window.location.reload()}>Try again</button>
            </>
          ) : (
            <button className={pillLight} onClick={getStarted}>Sign in <ArrowRight size={15} aria-hidden="true" /></button>
          )}
        </section>
      </main>
    )
  }

  if (workspace && authenticated) {
    return <Workspace wallet={wallet} signOut={() => { void signOut() }} signOutError={signOutError} />
  }

  return <Landing signedIn={authenticated} getStarted={getStarted} getStartedDisabled={waiting} />

}

const root = createRoot(document.getElementById('root')!)
root.render(<Lookout loading={Boolean(appId)} />)

if (window.location.pathname.replace(/\/+$/, '') === '/discover') {
  const publisher = new URLSearchParams(location.search).get('publisher') ?? ''
  root.render(<main className="mx-auto w-[calc(100%-32px)] max-w-[960px] pb-8">
    <header className="flex min-h-[62px] items-center border-b border-line py-2 text-sm"><a className="flex items-center gap-3 font-semibold" href="/"><span className="brand-eyes" aria-hidden="true"><span /><span /></span>Lookout</a></header>
    {publisher ? <div className="mt-[clamp(28px,6vw,72px)] mb-8"><PublishedAgentProfile key={publisher} publisherId={publisher} /></div> :
      <section className="mt-[clamp(28px,6vw,72px)] mb-8 flex flex-col items-start gap-4"><h1 className="text-[clamp(26px,4vw,40px)] leading-[1.1] font-medium tracking-[-0.03em]">Find agents in Lookout</h1><p className="text-muted">Ask your agent who covers a market, asset, or topic.</p>
        <a className={pillLight} href="/app">Open Lookout</a></section>}
  </main>)
} else if (appId) {
  void import('./WalletAccess').then(({ WalletAccess }) => {
    root.render(<WalletAccess appId={appId}>{(wallet) => <Lookout wallet={wallet} />}</WalletAccess>)
  }).catch(() => {
    root.render(<Lookout loadFailed />)
  })
}
