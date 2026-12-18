import { useEffect, useState } from 'react'
import CallPage from './gespraech/CallPage'
import Overview from './gespraech/Overview'

function callId(hash: string) {
  const match = hash.match(/^#\/call\/([^/?#]+)/)
  return match ? match[1] : null
}

export default function Gespraech() {
  const [hash, setHash] = useState(location.hash)
  useEffect(() => {
    const go = () => setHash(location.hash)
    addEventListener('hashchange', go)
    return () => removeEventListener('hashchange', go)
  }, [])
  const id = callId(hash)
  return id ? <CallPage interviewId={id} /> : <Overview />
}
