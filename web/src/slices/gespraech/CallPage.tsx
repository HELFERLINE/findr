import { LiveKitRoom, RoomAudioRenderer, StartAudio, VideoTrack, useRoomContext, useTracks, useTranscriptions } from '@livekit/components-react'
import { Track } from 'livekit-client'
import { useEffect, useRef, useState } from 'react'
import { update, useItems, type Interview } from '../../api'
import FindrLogo from '../../brand/FindrLogo'
import './call.css'

type Job = {
  interview_id: string
  candidate_name: string
  interviewer_name: string
  questions: number
  role?: string
  company?: string
  place?: string
  wage?: string
  shifts?: string
  about?: string
  benefits?: string[]
}

function denied(error: { name?: string; message?: string }) {
  return error.name === 'NotAllowedError' || error.name === 'PermissionDeniedError' || /not allowed by the user agent/i.test(error.message || '')
}

function shownError(message: string) {
  if (!message || denied({ message })) return ''
  if (message.includes('not set up')) return 'Video is not set up on this server yet. The camera works once the keys are in .env.local.'
  if (message.includes('does not exist')) return 'This interview does not exist.'
  return message
}

function interviewerName(interview?: { interviewer_name?: string } | null, job?: Job | null) {
  return interview?.interviewer_name || job?.interviewer_name || 'Tom'
}

function roleLine(job?: Job | null) {
  if (!job?.role) return 'Interview'
  return job.place ? `Interview for ${job.role}, ${job.place}` : `Interview for ${job.role}`
}

/** The interviewer picture; without one the first letter of the name. */
function InterviewerAvatar({ name, large }: { name: string; large?: boolean }) {
  return <span className={large ? 'hx-avatar hx-avatar--lg' : 'hx-avatar'} data-slot="interviewer-avatar">{name.slice(0, 1)}</span>
}

export default function CallPage({ interviewId }: { interviewId: string }) {
  const interviews = useItems('interviews')
  const interview = interviews.find((i) => i.id === interviewId)
  const [job, setJob] = useState<Job | null>(null)
  const interviewer = interviewerName(interview, job)
  const total = job?.questions || 6
  const [session, setSession] = useState<{ token: string; url: string } | null>(null)
  const [error, setError] = useState('')
  const [deviceHelp, setDeviceHelp] = useState(false)
  const [ended, setEnded] = useState(false)
  const [busy, setBusy] = useState(false)
  const done = ended || interview?.status === 'done'

  useEffect(() => {
    setSession(null)
    setError('')
    setDeviceHelp(false)
    setEnded(false)
    setBusy(false)
    setJob(null)
    let stale = false
    fetch(`/api/gespraech/job/${interviewId}`).then(async (r) => {
      if (!r.ok) {
        const body = await r.json().catch(() => null) as { detail?: string } | null
        throw new Error(typeof body?.detail === 'string' ? body.detail : 'This interview does not exist.')
      }
      return r.json() as Promise<Job>
    }).then((next) => { if (!stale) setJob(next) }).catch((e) => {
      if (!stale) setError(e instanceof Error ? e.message : 'This interview does not exist.')
    })
    return () => { stale = true }
  }, [interviewId])

  const start = async () => {
    setBusy(true)
    setError('')
    try {
      const audio = new AudioContext()
      await audio.resume()
      const r = await fetch(`/api/gespraech/token/${interviewId}`, { method: 'POST' })
      if (!r.ok) {
        const body = await r.json().catch(() => null) as { detail?: string } | null
        throw new Error(typeof body?.detail === 'string' ? body.detail : 'Could not connect.')
      }
      setSession(await r.json() as { token: string; url: string })
    } catch (e) {
      if (e instanceof Error && denied(e)) setDeviceHelp(true)
      else setError(e instanceof Error ? e.message || 'Could not connect.' : 'Could not connect.')
    } finally {
      setBusy(false)
    }
  }

  const thanks = job?.candidate_name ? `Thanks, ${job.candidate_name.replace(/\.$/, '')}.` : 'Thanks.'
  const note = shownError(error)

  return (
    <main className="page call-page">
      {session && !done && (
        <header className="call-page__brand">
          <FindrLogo height={28} />
        </header>
      )}
      {note && <p className="call-page__note">{note}</p>}
      {done && (
        <section className="call-page__done">
          <FindrLogo height={36} />
          <h1>{thanks}</h1>
          <p className="hx-ink-2">We will get back to you soon.</p>
        </section>
      )}
      {!session && !done && (
        <Gate
          job={job}
          interviewer={interviewer}
          busy={busy}
          onStart={start}
        />
      )}
      {session && !done && (
        <LiveKitRoom
          className="talk"
          token={session.token}
          serverUrl={session.url}
          connect
          video={{ facingMode: 'user' }}
          audio
          onDisconnected={() => {
            setEnded(true)
            // The agent sets done only after the questions. Leaving before that must not keep the interview "on the call".
            // Read the interview again: the list on this page can still say running after finish.
            fetch('/api/interviews').then(async (r) => {
              if (!r.ok) return
              const list = await r.json() as Interview[]
              const current = list.find((row) => row.id === interviewId)
              if (current && current.status !== 'done' && current.score == null) {
                await update('interviews', interviewId, { status: 'scheduled', started_at: '' })
              }
            }).catch(() => undefined)
          }}
          onError={(e) => {
            if (denied(e)) {
              setDeviceHelp(true)
              setError('')
              return
            }
            setError(e.message)
          }}
          onMediaDeviceFailure={() => {
            setDeviceHelp(true)
            setError('')
          }}
        >
          <CallStage interview={interview} interviewer={interviewer} total={total} deviceHelp={deviceHelp} onDevice={() => { setDeviceHelp(true); setError('') }} onDeviceClear={() => setDeviceHelp(false)} />
          <RoomAudioRenderer />
        </LiveKitRoom>
      )}
    </main>
  )
}

function Gate({ job, interviewer, busy, onStart }: { job: Job | null; interviewer: string; busy: boolean; onStart: () => void }) {
  const facts = job ? ([
    job.role && ['Role', job.role],
    job.company && ['Company', job.company],
    job.place && ['Place', job.place],
    job.wage && ['Pay', job.wage],
    job.shifts && ['Shifts', job.shifts],
    job.about && ['About', job.about],
    job.benefits?.length && ['Benefits', job.benefits.join(', ')],
  ].filter(Boolean) as [string, string][]) : []
  return (
    <div className="call-page__gate">
      <div className="call-split">
        <div className="call-copy">
          <header className="call-page__brand">
            <FindrLogo height={28} />
          </header>
          <h1>{roleLine(job)}</h1>
          {facts.length > 0 && (
            <section className="hx-panel call-job">
              <dl className="hx-kv">
                {facts.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
              </dl>
            </section>
          )}
          <p className="call-page__who">
            <InterviewerAvatar name={interviewer} large />
            <span>{interviewer}</span>
          </p>
          <p className="hx-ink-2 call-page__hint">You are talking to an AI interviewer, about 5 minutes, English.</p>
        </div>
        <div className="call-side">
          <CameraPreview />
          <button className="hx-btn hx-btn--primary hx-btn--lg" disabled={busy} onClick={onStart}>
            {busy ? <><span className="hx-spinner" /> Connecting…</> : 'Start interview'}
          </button>
          <p className="call-page__privacy hx-ink-2">Camera and microphone are used only for this interview.</p>
        </div>
      </div>
    </div>
  )
}

function CameraPreview() {
  const video = useRef<HTMLVideoElement>(null)
  const [ready, setReady] = useState(false)
  useEffect(() => {
    let stream: MediaStream | null = null
    let stop = false
    navigator.mediaDevices?.getUserMedia({ video: { facingMode: 'user' }, audio: false }).then((next) => {
      if (stop) {
        next.getTracks().forEach((track) => track.stop())
        return
      }
      stream = next
      if (video.current) {
        video.current.srcObject = next
        video.current.play().catch(() => undefined)
      }
      setReady(true)
    }).catch(() => setReady(false))
    return () => {
      stop = true
      stream?.getTracks().forEach((track) => track.stop())
    }
  }, [])
  return (
    <div className="call-preview">
      <video ref={video} className="cam" muted playsInline autoPlay />
      {!ready && <div className="cam cam--wait"><span className="hx-spinner" /></div>}
    </div>
  )
}

function CallStage({ interview, interviewer, total, deviceHelp, onDevice, onDeviceClear }: { interview?: Interview; interviewer: string; total: number; deviceHelp: boolean; onDevice: () => void; onDeviceClear: () => void }) {
  const room = useRoomContext()
  const tracks = useTracks([Track.Source.Camera], { onlySubscribed: false })
  const local = tracks.find((t) => t.participant.isLocal && t.publication)
  const remotes = [...room.remoteParticipants.values()].filter((p) => p.isAgent)
  // The LemonSlice avatar joins as a second agent participant and publishes audio and video on behalf of the agent.
  const main = remotes.find((p) => !p.attributes['lk.publish_on_behalf'])
  const worker = remotes.find((p) => p.attributes['lk.publish_on_behalf'] && (!main || p.attributes['lk.publish_on_behalf'] === main.identity))
  const agent = worker || main
  const face = tracks.find((t) => worker && t.participant.identity === worker.identity && t.publication)
  const [speaking, setSpeaking] = useState(false)
  const transcriptions = useTranscriptions()
  useEffect(() => {
    if (!agent) {
      setSpeaking(false)
      return
    }
    const tick = () => setSpeaking(agent.isSpeaking || agent.audioLevel > 0.04)
    tick()
    const id = window.setInterval(tick, 160)
    agent.on('isSpeakingChanged', tick)
    return () => {
      window.clearInterval(id)
      agent.off('isSpeakingChanged', tick)
    }
  }, [agent])
  const last = [...transcriptions].reverse().find((line) => !agent || line.participantInfo.identity === main?.identity || line.participantInfo.identity === worker?.identity)
  const answered = interview?.answers.length ?? 0
  const current = Math.min(answered + 1, total)
  useEffect(() => {
    room.startAudio().catch(() => undefined)
  }, [room])
  const retryDevices = async () => {
    onDeviceClear()
    try {
      await room.localParticipant.setCameraEnabled(true)
      await room.localParticipant.setMicrophoneEnabled(true)
    } catch {
      onDevice()
    }
  }
  return (
    <div className="call-stage">
      <div className={face ? 'call-preview call-preview--live' : 'call-preview call-preview--live call-preview--voice'}>
        {face ? (
          <>
            <VideoTrack className="cam call-face" trackRef={face} />
            {local && <VideoTrack className="call-self" trackRef={local} />}
          </>
        ) : local ? <VideoTrack className="cam" trackRef={local} /> : <div className="cam cam--wait"><span className="hx-spinner" /></div>}
        <div className="call-agent hx-panel">
          <InterviewerAvatar name={interviewer} />
          <span>{interviewer}</span>
          <span className="call-agent__speak" data-on={speaking || undefined} aria-label={speaking ? `${interviewer} is speaking` : `${interviewer} is listening`} />
        </div>
      </div>
      <div className="call-stage__aside">
        {deviceHelp && (
          <div className="hx-panel call-help">
            <p>Safari blocked the camera and microphone. Click the camera icon in the address bar, choose Allow, then try again.</p>
            <button className="hx-btn" type="button" onClick={retryDevices}>Try again</button>
          </div>
        )}
        <p className="call-caption">{last?.text || (agent ? `${interviewer} is here. Answer when asked.` : `${interviewer} is joining.`)}</p>
        <p className="hx-ink-2">Question {current} of {total}</p>
        <div className="call-stage__bar">
          <StartAudio className="hx-btn hx-btn--lg" label="Tap to enable sound" />
          <button className="hx-btn hx-btn--danger hx-btn--lg" onClick={() => room.disconnect()}>End</button>
        </div>
      </div>
    </div>
  )
}
