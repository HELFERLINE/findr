import CallPage from './slices/gespraech/CallPage'

addEventListener('hashchange', () => {
  if (!location.hash.startsWith('#/call/')) location.reload()
})

function callId(hash: string) {
  const match = hash.match(/^#\/call\/([^/?#]+)/)
  return match ? match[1] : ''
}

export default function CallApp() {
  return (
    <div className="call-app">
      <CallPage interviewId={callId(location.hash)} />
    </div>
  )
}
