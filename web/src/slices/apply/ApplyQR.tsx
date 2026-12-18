import { QrCode } from 'lucide-react'
import QRCode from 'qrcode'
import { useEffect, useState } from 'react'
import { useItems } from '../../api'
import './apply.css'

/** Big QR code to the public application page for the current job ("Test as applicant"). On localhost it points at the laptop's network address, so a phone in the same Wi-Fi can open it. */
export default function ApplyQR({ needId = '', size = 220 }: { needId?: string; size?: number }) {
  const needs = useItems('needs')
  const need = needId || [...needs].reverse().find((n) => n.required > n.available)?.id || needs.at(-1)?.id || ''
  const [url, setUrl] = useState('')
  const [qr, setQr] = useState('')

  useEffect(() => {
    let gone = false
    const local = ['localhost', '127.0.0.1', '::1'].includes(location.hostname)
    fetch('/api/suche/inbound/lan').then((r) => r.json()).catch(() => ({ ip: '', public: '' }))
      .then(async ({ ip, public: pub }: { ip: string; public: string }) => {
        const base = pub || (local && ip ? `${location.protocol}//${ip}${location.port ? `:${location.port}` : ''}${location.pathname}` : `${location.origin}${location.pathname}`)
        const link = `${base.replace(/\/$/, '')}/#/apply${need ? `/${need}` : ''}`
        const img = await QRCode.toDataURL(link, { margin: 2, width: size * 2 })
        if (!gone) { setUrl(link); setQr(img) }
      })
    return () => { gone = true }
  }, [need, size])

  if (!url) return <p className="hx-row hx-ink-2"><span className="hx-spinner" />Preparing the application link</p>
  return (
    <div className="apply-qr">
      <img src={qr} alt="QR code for the application page" width={size} height={size} />
      <div className="apply-qr__words">
        <span className="hx-row"><QrCode size={16} />Open the job page on a phone</span>
        <span className="hx-ink-2">Scan with a phone in the same Wi-Fi and apply like a real person. The application shows up here, the checker answers in seconds.</span>
        <a className="hx-link" href={url} target="_blank" rel="noreferrer">{url}</a>
      </div>
    </div>
  )
}
