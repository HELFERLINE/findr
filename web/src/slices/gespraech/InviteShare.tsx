import { Copy, MessageCircle, Smartphone } from 'lucide-react'
import QRCode from 'qrcode'
import { useEffect, useState } from 'react'

export default function InviteShare({ interviewId, message }: { interviewId: string; message: string }) {
  const [url, setUrl] = useState('')
  const [qr, setQr] = useState('')
  const [note, setNote] = useState('')

  useEffect(() => {
    let gone = false
    fetch(`/api/gespraech/link/${interviewId}`)
      .then(async (r) => {
        if (!r.ok) throw new Error('Could not build the invitation link.')
        return r.json() as Promise<{ url: string; base: string }>
      })
      .then(async (data) => {
        const absolute = data.url.startsWith('http') ? data.url : `${data.base || location.origin}${location.pathname}#/call/${interviewId}`
        if (gone) return
        setUrl(absolute)
        setQr(await QRCode.toDataURL(absolute, { margin: 4, width: 320 }))
      })
      .catch((e: Error) => { if (!gone) setNote(e.message) })
    return () => { gone = true }
  }, [interviewId])

  const text = message.includes(url) || !url ? message || url : `${message}\nInterview: ${url}`.trim()
  const encoded = encodeURIComponent(text)

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setNote('Copied.')
    } catch {
      setNote('Could not copy.')
    }
  }

  if (!url) return note ? <p className="hx-ink-2">{note}</p> : <p className="hx-row hx-ink-2"><span className="hx-spinner" />Preparing the invitation</p>

  return (
    <div className="invite-share">
      {qr && <img className="invite-share__qr" src={qr} alt="QR code for the interview link" width={320} height={320} />}
      <p className="hx-ink-2">Invitation link: <a className="hx-link" href={url}>{url}</a></p>
      <div className="invite-share__actions">
        <a className="hx-btn hx-btn--ghost" href={`https://wa.me/?text=${encoded}`} target="_blank" rel="noreferrer"><MessageCircle size={16} />Send via WhatsApp</a>
        <a className="hx-btn" href={`sms:?&body=${encoded}`}><Smartphone size={16} />Send via SMS</a>
        <button className="hx-btn" type="button" onClick={copy}><Copy size={16} />Copy</button>
      </div>
      {note && <p className="hx-ink-2">{note}</p>}
    </div>
  )
}
