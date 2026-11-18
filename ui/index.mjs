import { useState, useEffect, useRef } from 'react'
import { jsx as _jsx, jsxs as _jsxs, Fragment as _Fragment } from 'react/jsx-runtime'

const API = '/api/apps/presentation-forge'
const AUDIENCES = [
  { value: 'executive', label: 'Executives' },
  { value: 'engineers', label: 'Engineers' },
  { value: 'mixed', label: 'Mixed / general' },
  { value: 'customers', label: 'Customers' },
]
const STYLES = ['storytelling', 'descriptive', 'technical']
const THEMES = ['custom', 'dark', 'light', 'high-contrast']
// The three things the page does. Settings shared by all of them live in one card.
const TABS = [
  { id: 'demo', label: 'Explain a demo', action: 'Record and explain',
    hint: 'Show how a real application works. Playwright follows the journey; Heart explains and Michael asks questions. Source code can add context. Proof of concept.' },
  { id: 'episode', label: 'Create a podcast', action: 'Create podcast',
    hint: 'Turn a topic, documents, web pages or project folders into a podcast with one to four people: an interview with a host, or a discussion. Local voices: Heart, Michael and four more, or your own voice. Every sentence is checked with speech-to-text. Proof of concept.' },
  { id: 'deck', label: 'Presentation', action: 'Generate presentation',
    hint: 'Build a deck from a topic, documents, repos or web pages.' },
  { id: 'research', label: 'YouTube research', action: 'Research and build deck',
    hint: 'Give a subject. The agent reads what people say about it on YouTube and builds an analysis deck with the sources.' },
  { id: 'podcast', label: 'Podcast research', action: 'Research and build deck',
    hint: 'Give a Spotify show or episode link. The agent gets the transcripts and builds an analysis deck with narration. One episode = deep-dive with web enrichment; a whole show = survey across episodes.' },
  { id: 'revoice', label: 'Re-voice a video', action: 'Re-voice video',
    hint: 'Pick a screen recording where you talk. Your words are rewritten in simple English and read by a clear voice, in sync with the screen.' },
]
const KIND_LABEL = { demo: 'Explain a demo', episode: 'Podcast', deck: 'Presentation', research: 'YouTube research', podcast: 'Podcast research', revoice: 'Re-voice' }
function episodeDraft() { try { return JSON.parse(localStorage.getItem('presentation-forge-episode-draft') || '{}') } catch { return {} } }
const DEFAULT_SPEAKERS = [
  { voice: 'heart', name: 'Heart', specialty: '' },
  { voice: 'michael', name: 'Michael', specialty: '' },
]
const SPARE_VOICES = ['heart', 'michael', 'emma', 'george', 'bella', 'eric']
function demoDraft() { try { return JSON.parse(localStorage.getItem('presentation-forge-demo-draft') || '{}') } catch { return {} } }
const DEFAULT_VOICE = 'chatterbox:heart'

const card = { background: 'var(--card, #1a1b26)', border: '1px solid var(--border, #2d2f3d)', borderRadius: '6px', padding: '14px', marginBottom: '12px' }
const label = { fontSize: '11px', color: 'var(--muted, #6b7280)', display: 'block', marginBottom: '4px', fontWeight: 500 }
const input = { width: '100%', background: 'var(--bg, #111)', color: 'var(--text, #e2e8f0)', border: '1px solid var(--border, #2d2f3d)', borderRadius: '6px', padding: '6px 8px', fontSize: '12px', boxSizing: 'border-box' }
const btn = { background: 'var(--accent, #7c3aed)', color: 'var(--accent-fg, #fff)', border: 'none', padding: '7px 18px', borderRadius: '9999px', fontSize: '12px', fontWeight: 500, cursor: 'pointer' }
const badge = (bg, fg) => ({ background: bg, color: fg, padding: '2px 8px', borderRadius: '9999px', fontSize: '10px', fontWeight: 600 })

// Same key the dashboard chat composer stores the chosen microphone under, so
// dictation here records from the device the user already picked there.
const MIC_DEVICE_KEY = 'mc-mic-device-id'

function pickMimeType() {
  if (typeof MediaRecorder === 'undefined') return ''
  for (const mt of ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg']) {
    if (MediaRecorder.isTypeSupported(mt)) return mt
  }
  return ''
}

const voiceSupported = typeof navigator !== 'undefined' && !!navigator.mediaDevices
  && typeof navigator.mediaDevices.getUserMedia === 'function' && pickMimeType() !== ''

async function acquireMic() {
  let id = ''
  try { id = localStorage.getItem(MIC_DEVICE_KEY) || '' } catch {}
  if (!id) return navigator.mediaDevices.getUserMedia({ audio: true })
  try { return await navigator.mediaDevices.getUserMedia({ audio: { deviceId: { exact: id } } }) }
  catch { return navigator.mediaDevices.getUserMedia({ audio: true }) } // saved mic gone: use default
}

function micErrorText(e) {
  const n = e && e.name
  if (n === 'NotAllowedError' || n === 'SecurityError') return 'Microphone access was refused.'
  if (n === 'NotFoundError' || n === 'OverconstrainedError') return 'No microphone found.'
  if (n === 'NotReadableError') return 'The microphone is busy in another app.'
  return 'Could not start the microphone.'
}

function statusBadge(status) {
  const map = {
    queued: badge('var(--accent-subtle, #e8d5f5)', 'var(--accent, #7c3aed)'), rendering: badge('var(--warn-subtle, #fef3c7)', 'var(--warn-text, #b45309)'),
    review: badge('var(--info-subtle, #dbeafe)', 'var(--info-text, #1d4ed8)'),
    done: badge('var(--ok-subtle, #d1fae5)', 'var(--ok-text, #047857)'), failed: badge('var(--danger-subtle, #fee2e2)', 'var(--danger-text, #b91c1c)'),
  }
  return _jsx('span', { style: map[status] || badge('var(--bg-hover, #e5e7eb)', 'var(--muted, #374151)'), children: status === 'review' ? 'waiting for you' : (status || '—') })
}

const sectionTitle = (text) => _jsx('div', { style: { fontSize: '13px', fontWeight: 600, color: 'var(--accent, #7c3aed)', marginBottom: '10px' }, children: text })
const field = (labelText, control, extra) => _jsxs('div', { style: extra, children: [_jsx('label', { style: label, children: labelText }), control] })
const sizeText = (bytes) => bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + ' MB' : Math.round((bytes || 0) / 1024) + ' KB'

export default function PresentationForge() {
  const [tab, setTab] = useState('deck')
  const [voices, setVoices] = useState([])
  const [jobs, setJobs] = useState([])
  const [ffmpeg, setFfmpeg] = useState(true)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const [title, setTitle] = useState('')
  const [topic, setTopic] = useState('')
  const [documents, setDocuments] = useState('')
  const [repos, setRepos] = useState('')
  const [urls, setUrls] = useState('')
  const [count, setCount] = useState(12)
  const [audience, setAudience] = useState('mixed')
  const [voice, setVoice] = useState(DEFAULT_VOICE)
  useEffect(() => { if (tab === 'revoice' && voice.startsWith('chatterbox:')) setVoice('en-AU-WilliamMultilingualNeural') }, [tab, voice])
  const [style, setStyle] = useState('descriptive')
  const [theme, setTheme] = useState('light')
  const [wantHtml, setWantHtml] = useState(true)
  const [wantPptx, setWantPptx] = useState(true)
  const [wantVideo, setWantVideo] = useState(false)

  // YouTube research tab
  const [subject, setSubject] = useState('')
  const [queries, setQueries] = useState('')
  const [mustInclude, setMustInclude] = useState('')
  const [days, setDays] = useState(30)
  const [minViews, setMinViews] = useState(0)
  const [maxVideos, setMaxVideos] = useState(12)

  // Podcast research tab
  const [podUrl, setPodUrl] = useState('')
  const [podSubject, setPodSubject] = useState('')
  const [podMustInclude, setPodMustInclude] = useState('')
  const [podLatest, setPodLatest] = useState(0)
  const [podMaxEpisodes, setPodMaxEpisodes] = useState(6)
  const [podNoWhisper, setPodNoWhisper] = useState(false)

  // Re-voice tab
  const [recordings, setRecordings] = useState([])
  const [recPath, setRecPath] = useState('')
  const [recPrompt, setRecPrompt] = useState('')
  const [review, setReview] = useState(false)
  const [demoUrl, setDemoUrl] = useState(() => demoDraft().url || '')
  const [demoSource, setDemoSource] = useState(() => demoDraft().source || '')
  const [demoGoal, setDemoGoal] = useState(() => demoDraft().goal || '')
  const [demoExpression, setDemoExpression] = useState(0.8)
  const [demoDuration, setDemoDuration] = useState(120)
  const [demoRuntime, setDemoRuntime] = useState({})
  // Create a podcast tab
  const [epTopic, setEpTopic] = useState(() => episodeDraft().topic || '')
  const [epDocs, setEpDocs] = useState(() => episodeDraft().docs || '')
  const [epUrls, setEpUrls] = useState(() => episodeDraft().urls || '')
  const [epRepos, setEpRepos] = useState(() => episodeDraft().repos || '')
  const [epFormat, setEpFormat] = useState(() => episodeDraft().format || 'interview')
  const [epMinutes, setEpMinutes] = useState(() => episodeDraft().minutes || 5)
  const [epExpression, setEpExpression] = useState(0.8)
  const [epSpeakers, setEpSpeakers] = useState(() => episodeDraft().speakers || DEFAULT_SPEAKERS)
  const [podVoices, setPodVoices] = useState([])
  const [readingText, setReadingText] = useState('')
  const [newVoiceName, setNewVoiceName] = useState('')
  const [voiceConsent, setVoiceConsent] = useState(false)
  const [voiceRec, setVoiceRec] = useState('idle') // idle | recording
  const [voiceSeconds, setVoiceSeconds] = useState(0)
  const [voiceBlob, setVoiceBlob] = useState(null)
  const [voiceFile, setVoiceFile] = useState(null)
  const [savingVoice, setSavingVoice] = useState(false)
  const [voiceNote, setVoiceNote] = useState('')
  const [recordedUrl, setRecordedUrl] = useState('')
  const [dictKey, setDictKey] = useState('') // which field a dictation is for
  useEffect(() => {
    if (!voiceBlob) { setRecordedUrl(''); return }
    const url = URL.createObjectURL(voiceBlob)
    setRecordedUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [voiceBlob])
  const voiceRecRef = useRef(null)
  const voiceTimerRef = useRef(null)
  const sampleRef = useRef(null)
  useEffect(() => {
    try { localStorage.setItem('presentation-forge-episode-draft', JSON.stringify({ topic: epTopic, docs: epDocs, urls: epUrls, repos: epRepos, format: epFormat, minutes: epMinutes, speakers: epSpeakers })) } catch {}
  }, [epTopic, epDocs, epUrls, epRepos, epFormat, epMinutes, epSpeakers])
  function loadPodVoices() {
    return fetch(API + '/podcast/voices').then(r => r.json()).then(d => { setPodVoices(d.voices || []); setReadingText(d.readingText || '') }).catch(() => {})
  }
  useEffect(() => { if (tab === 'episode') loadPodVoices() }, [tab])
  useEffect(() => () => {
    const mr = voiceRecRef.current
    if (mr) { mr.onstop = null; mr.stream.getTracks().forEach(t => t.stop()); if (mr.state === 'recording') mr.stop() }
    clearInterval(voiceTimerRef.current)
  }, [])
  const voiceById = (id) => podVoices.find(v => v.id === id)
  function setSpeaker(i, patch) { setEpSpeakers(list => list.map((s, j) => j === i ? { ...s, ...patch } : s)) }
  function pickVoice(i, id) {
    const old = voiceById(epSpeakers[i].voice)
    const nv = voiceById(id)
    const keepName = epSpeakers[i].name && (!old || epSpeakers[i].name !== old.name)
    setSpeaker(i, { voice: id, name: keepName ? epSpeakers[i].name : (nv ? nv.name : epSpeakers[i].name) })
  }
  function setSpeakerCount(n) {
    setEpSpeakers(list => {
      if (n <= list.length) return list.slice(0, n)
      const used = new Set(list.map(s => s.voice))
      const more = []
      for (const id of SPARE_VOICES) {
        if (list.length + more.length >= n) break
        if (!used.has(id)) { const v = voiceById(id); more.push({ voice: id, name: v ? v.name : id[0].toUpperCase() + id.slice(1), specialty: '' }); used.add(id) }
      }
      return list.concat(more)
    })
  }
  function playSample(id) {
    if (sampleRef.current) { sampleRef.current.pause(); sampleRef.current = null }
    const a = new Audio(API + '/podcast/voices/' + id + '/sample')
    sampleRef.current = a
    a.play().catch(() => setVoiceNote('The sample could not be played.'))
  }
  async function startVoiceRec() {
    if (voiceRec !== 'idle') return
    setVoiceNote(''); setVoiceBlob(null); setVoiceFile(null)
    window.dispatchEvent(new CustomEvent('voice-stop'))
    let stream
    try { stream = await acquireMic() } catch (e) { setVoiceNote(micErrorText(e)); return }
    const mimeType = pickMimeType()
    const mr = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
    const chunks = []
    mr.ondataavailable = e => { if (e.data.size) chunks.push(e.data) }
    mr.onstop = () => {
      stream.getTracks().forEach(t => t.stop())
      clearInterval(voiceTimerRef.current)
      voiceRecRef.current = null
      setVoiceRec('idle')
      const blob = new Blob(chunks, { type: mimeType || 'audio/webm' })
      if (blob.size > 1000) { setVoiceBlob(blob); setVoiceNote('Recording ready. Listen to it, then save the voice.') }
      else setVoiceNote('Nothing was recorded.')
    }
    mr.start()
    voiceRecRef.current = mr
    setVoiceRec('recording'); setVoiceSeconds(0)
    const t0 = Date.now()
    voiceTimerRef.current = setInterval(() => {
      const sec = Math.round((Date.now() - t0) / 1000)
      setVoiceSeconds(sec)
      if (sec >= 45 && voiceRecRef.current && voiceRecRef.current.state === 'recording') voiceRecRef.current.stop()
    }, 500)
  }
  function stopVoiceRec() { const mr = voiceRecRef.current; if (mr && mr.state === 'recording') mr.stop() }
  async function saveVoice() {
    const audio = voiceFile || voiceBlob
    if (!audio || !newVoiceName.trim() || !voiceConsent || savingVoice) return
    setSavingVoice(true); setVoiceNote('Preparing the voice…')
    const fd = new FormData()
    fd.append('name', newVoiceName.trim())
    fd.append('consent', 'true')
    fd.append('audio', audio, voiceFile ? voiceFile.name : 'voice.' + ((audio.type || '').includes('mp4') ? 'mp4' : (audio.type || '').includes('ogg') ? 'ogg' : 'webm'))
    try {
      const r = await fetch(API + '/podcast/voices', { method: 'POST', body: fd })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(d.error || 'The voice could not be saved.')
      await loadPodVoices()
      setVoiceNote('Saved "' + d.voice.name + '". ' + (d.voice.warning || 'You can now choose it for a person.'))
      setNewVoiceName(''); setVoiceConsent(false); setVoiceBlob(null); setVoiceFile(null)
    } catch (e) { setVoiceNote(String(e.message || e)) }
    finally { setSavingVoice(false) }
  }
  async function deleteVoice(v) {
    if (!window.confirm('Delete the voice "' + v.name + '" from this computer?')) return
    const r = await fetch(API + '/podcast/voices/' + v.id, { method: 'DELETE' }).catch(() => null)
    if (!r || !r.ok) { setVoiceNote('The voice could not be deleted.'); return }
    setEpSpeakers(list => list.map(s => s.voice === v.id ? { ...s, voice: '' } : s))
    loadPodVoices()
  }
  async function episodeRetry(id) {
    setErr('')
    const r = await fetch(API + '/episode/retry/' + id, { method: 'POST' }).catch(() => null)
    const d = r ? await r.json().catch(() => ({})) : {}
    if (!r || !r.ok) setErr(d.error || 'The retry failed.')
    else setNote('Podcast retry requested.')
  }
  const [demoAction, setDemoAction] = useState(false)
  useEffect(() => {
    try { localStorage.setItem('presentation-forge-demo-draft', JSON.stringify({url:demoUrl,source:demoSource,goal:demoGoal})) } catch {}
  }, [demoUrl,demoSource,demoGoal])
  useEffect(() => {
    if (tab !== 'demo' && tab !== 'episode' && !voice.startsWith('chatterbox:')) return
    const load = () => fetch(API + '/demo/runtime').then(r => r.json()).then(setDemoRuntime).catch(() => {})
    load(); const timer = setInterval(load, 5000); return () => clearInterval(timer)
  }, [tab, voice])
  async function demoCommand(command, body = {}) {
    setDemoAction(true); setErr('')
    try {
      const r = await fetch(API + '/demo/' + command, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      const d = await r.json()
      if (!r.ok) throw new Error(d.error || 'The demo action failed.')
      setNote(command === 'login' ? 'Sign in in the demo browser, then close its window before recording.' : command === 'setup' ? 'Preparing local voices…' : 'Demo retry requested.')
    } catch (e) { setErr(String(e.message || e)) }
    finally { setDemoAction(false) }
  }

  useEffect(() => {
    fetch(API + '/voices').then(r => r.ok ? r.json() : { voices: [] }).then(d => setVoices(d.voices || [])).catch(() => {})
    const load = () => fetch(API + '/state').then(r => r.ok ? r.json() : { jobs: [] }).then(d => setJobs(d.jobs || [])).catch(() => {})
    load()
    const t = setInterval(load, 5000)
    return () => clearInterval(t)
  }, [])

  // Refresh the recordings pick list each time the re-voice tab opens.
  useEffect(() => {
    if (tab !== 'revoice') return
    fetch(API + '/recordings').then(r => r.ok ? r.json() : { recordings: [] }).then(d => {
      const list = d.recordings || []
      setRecordings(list)
      setRecPath(prev => prev || (list[0] ? list[0].path : ''))
    }).catch(() => {})
  }, [tab])

  const [improving, setImproving] = useState(false)
  const [note, setNote] = useState('')
  // Dictation: 'idle' | 'recording' | 'transcribing'
  const [dictation, setDictation] = useState('idle')
  const recRef = useRef(null)
  const chunksRef = useRef([])
  const discardRef = useRef(false)
  const dictTargetRef = useRef(null) // a setter, when dictating into a field other than the main text

  // Never leave the microphone open when the page goes away.
  useEffect(() => () => {
    const mr = recRef.current
    if (mr) { discardRef.current = true; mr.stream.getTracks().forEach(t => t.stop()); if (mr.state === 'recording') mr.stop() }
  }, [])

  /** Append dictated text to the topic box. */
  function appendTopic(text) {
    const t = (text || '').trim()
    if (!t) return
    const update = dictTargetRef.current || (tab === 'demo' ? setDemoGoal : tab === 'episode' ? setEpTopic : setTopic)
    update(prev => prev.trim() ? prev.replace(/\s+$/, '') + ' ' + t : t)
  }

  async function startDictation(target, key) {
    if (dictation !== 'idle' || improving || busy) return
    dictTargetRef.current = typeof target === 'function' ? target : null
    setDictKey(key || '')
    setNote('')
    setDictation('starting') // blocks a second click while the mic opens
    // Stop any spoken reply the dashboard is playing, so it is not recorded.
    window.dispatchEvent(new CustomEvent('voice-stop'))
    let stream
    try { stream = await acquireMic() } catch (e) { setNote(micErrorText(e)); setDictation('idle'); return }
    const mimeType = pickMimeType()
    const mr = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
    chunksRef.current = []
    discardRef.current = false
    mr.ondataavailable = e => { if (e.data.size) chunksRef.current.push(e.data) }
    mr.onstop = async () => {
      stream.getTracks().forEach(t => t.stop())
      recRef.current = null
      if (discardRef.current) { discardRef.current = false; chunksRef.current = []; setDictation('idle'); return }
      const blob = new Blob(chunksRef.current, { type: mimeType || 'audio/webm' })
      chunksRef.current = []
      if (blob.size < 100) { setDictation('idle'); return }
      setDictation('transcribing')
      const ext = mimeType.includes('mp4') ? 'mp4' : mimeType.includes('ogg') ? 'ogg' : 'webm'
      const fd = new FormData()
      fd.append('audio', blob, 'recording.' + ext)
      try {
        // Same speech-to-text endpoint the dashboard chat composer uses.
        const r = await fetch('/api/stt/transcribe', { method: 'POST', body: fd })
        const j = await r.json().catch(() => ({}))
        if (!r.ok || j.error) {
          setNote(r.status === 503
            ? 'Voice input is not available — check Settings → Voice (speech to text). ' + (j.error || '')
            : 'Transcription failed: ' + (j.error || 'HTTP ' + r.status))
        } else if (j.text && j.text.trim()) {
          let spoken = j.text
          if (tab === 'demo' || tab === 'episode') {
            try {
              // App-owned copy editor (wording-only), not the task-prompt optimizer.
              const tidy = await fetch(API + '/wording', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:spoken})})
              const result = await tidy.json().catch(() => ({}))
              if (tidy.ok && result.ok && result.changed && result.text) spoken = result.text
            } catch {}
          }
          appendTopic(spoken)
        }
        else setNote('Nothing was heard.')
      } catch {
        setNote('Transcription request failed. Your text is untouched.')
      } finally { setDictation('idle') }
    }
    mr.start()
    recRef.current = mr
    setDictation('recording')
  }

  /** Stop recording. discard=true drops the audio instead of transcribing it (Esc). */
  function stopDictation(discard) {
    const mr = recRef.current
    if (!mr || mr.state !== 'recording') return
    discardRef.current = !!discard
    mr.stop()
  }

  const lines = (s) => s.split('\n').map(x => x.trim()).filter(Boolean)

  /** Improve the wording of the active field with the app's own copy editor. */
  async function improve() {
    const p = (tab === 'demo' ? demoGoal : tab === 'episode' ? epTopic : topic).trim()
    if (!p || improving || busy || dictation !== 'idle') return
    const setField = tab === 'demo' ? setDemoGoal : tab === 'episode' ? setEpTopic : setTopic
    setImproving(true); setNote('')
    try {
      const r = await fetch(API + '/wording', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: p }),
      })
      const j = await r.json().catch(() => ({}))
      if (!r.ok || !j.ok) { setNote((j && j.error) || 'Improve wording unavailable — your text is untouched.'); return }
      if (j.changed && j.text) {
        // Only replace if the field still holds what we sent — never overwrite
        // newer typing that happened while the edit was in flight.
        setField(prev => prev.trim() === p ? j.text : prev)
        setNote('Rephrased — edit it before generating if you want.')
      } else setNote('Left as it is — nothing worth changing.')
    } catch {
      setNote('Improve wording failed — the request did not complete. Your text is untouched.')
    } finally { setImproving(false) }
  }

  function buildBrief() {
    if (tab === 'episode') return { kind: 'episode', title, episode: {
      format: epSpeakers.length === 1 ? 'solo' : epFormat, minutes: Number(epMinutes), expression: Number(epExpression), audience,
      speakers: epSpeakers.map(s => ({ voice: s.voice, name: s.name, specialty: s.specialty })),
      sources: { topic: epTopic, documents: lines(epDocs), urls: lines(epUrls), repos: lines(epRepos) } } }
    if (tab === 'demo') return {kind:'demo', title, demo:{url:demoUrl, goal:demoGoal, source:demoSource, expression:Number(demoExpression), duration:Number(demoDuration), audience}}
    const outputs = []
    if (wantHtml) outputs.push('html')
    if (wantPptx) outputs.push('pptx')
    const deckSettings = {
      slides: { count: Number(count), mode: 'exact' },
      audience, voice, narrationStyle: style, theme, outputs,
      video: { enabled: !!wantVideo, width: 1920, height: 1080, fps: 30 },
    }
    if (tab === 'research') {
      return { kind: 'research', title, sources: { topic: subject },
        research: { subject, queries: lines(queries), mustInclude: lines(mustInclude),
          days: Number(days), minViews: Number(minViews), maxVideos: Number(maxVideos) },
        ...deckSettings }
    }
    if (tab === 'podcast') {
      const u = podUrl.trim()
      const isShow = /\/show\//.test(u)
      return { kind: 'podcast', title, sources: { topic: podSubject || title },
        podcast: {
          url: isShow ? '' : u,
          show: isShow ? u : '',
          feed: '',
          subject: podSubject,
          mustInclude: lines(podMustInclude),
          latest: Number(podLatest),
          maxEpisodes: Number(podMaxEpisodes),
          noWhisper: !!podNoWhisper,
        },
        ...deckSettings }
    }
    if (tab === 'revoice') {
      return { kind: 'revoice', title, voice, recording: { path: recPath, prompt: recPrompt, review } }
    }
    return { kind: 'deck', title, sources: { documents: lines(documents), repos: lines(repos), urls: lines(urls), topic }, ...deckSettings }
  }

  async function generate() {
    setErr('')
    const brief = buildBrief()
    setBusy(true)
    try {
      const r = await fetch(API + '/brief', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(brief) })
      const d = await r.json()
      if (!r.ok) { setErr(d.error || 'brief rejected'); setBusy(false); return }
      // Launch the presentation-forge agent in its deterministic slot.
      if (!d.background) await fetch('/api/chat?ws=1', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: d.seedPrompt, slot: d.slotKey, agent: 'presentation-forge' }),
      }).catch(() => {})
    } catch (e) { setErr(String(e)) }
    setTimeout(() => setBusy(false), 3000)
  }

  const current = TABS.find(t => t.id === tab) || TABS[0]
  const isDeck = tab !== 'revoice' && tab !== 'demo' && tab !== 'episode' // deck + research both end in a deck
  const epHasSource = !!(epTopic.trim() || epDocs.trim() || epUrls.trim() || epRepos.trim())
  const sourceReady = tab === 'episode' ? epHasSource && !!demoRuntime.ready && epSpeakers.every(s => s.voice && s.name.trim()) && voiceRec === 'idle' : tab === 'demo' ? !!demoUrl.trim() && !!demoGoal.trim() && !!demoRuntime.ready && !demoRuntime.loginOpen : tab === 'research' ? !!subject.trim() : tab === 'podcast' ? !!podUrl.trim() : tab === 'revoice' ? !!recPath.trim() : true
  const ready = sourceReady && (!isDeck || !voice.startsWith('chatterbox:') || !!demoRuntime.ready)

  const tabBar = _jsx('div', { role: 'tablist', style: { display: 'flex', gap: '6px', marginBottom: '12px', flexWrap: 'wrap' }, children: TABS.map(t => _jsx('button', {
    role: 'tab', 'aria-selected': tab === t.id, onClick: () => { setTab(t.id); setErr('') },
    style: { background: tab === t.id ? 'var(--accent, #7c3aed)' : 'transparent', color: tab === t.id ? 'var(--accent-fg, #fff)' : 'var(--text, #e2e8f0)',
      border: '1px solid ' + (tab === t.id ? 'var(--accent, #7c3aed)' : 'var(--border, #2d2f3d)'), padding: '6px 14px', borderRadius: '9999px', fontSize: '12px', fontWeight: 500, cursor: 'pointer' },
    children: t.label,
  }, t.id)) })

  const researchCard = _jsxs('div', { style: card, children: [
    sectionTitle('What to research on YouTube'),
    field('Subject (required)', _jsx('input', { style: input, value: subject, onChange: e => setSubject(e.target.value), placeholder: 'e.g. Kiro AI IDE' }), { marginBottom: '8px' }),
    field('Other ways to search (one per line, optional)', _jsx('textarea', { style: { ...input, minHeight: '56px' }, value: queries, onChange: e => setQueries(e.target.value), placeholder: 'Kiro spec driven development\nKiro vs Cursor review' }), { marginBottom: '8px' }),
    _jsxs('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1fr 1fr 1fr', gap: '10px' }, children: [
      field('Title must contain (one per line)', _jsx('textarea', { style: { ...input, minHeight: '34px' }, value: mustInclude, onChange: e => setMustInclude(e.target.value), placeholder: 'kiro' })),
      field('Published in the last … days (0 = any)', _jsx('input', { style: input, type: 'number', min: 0, max: 3650, value: days, onChange: e => setDays(e.target.value) })),
      field('Minimum views', _jsx('input', { style: input, type: 'number', min: 0, value: minViews, onChange: e => setMinViews(e.target.value) })),
      field('Videos to analyse', _jsx('input', { style: input, type: 'number', min: 1, max: 30, value: maxVideos, onChange: e => setMaxVideos(e.target.value) })),
    ] }),
    _jsx('div', { style: { fontSize: '11px', color: 'var(--muted, #6b7280)', marginTop: '8px' }, children: 'Only captions are read (no download). The deck cites every video it uses.' }),
  ] })

  const podcastCard = _jsxs('div', { style: card, children: [
    sectionTitle('Podcast to research'),
    field('Spotify show or episode link (required)', _jsx('input', { style: input, value: podUrl, onChange: e => setPodUrl(e.target.value), placeholder: 'https://open.spotify.com/episode/…  or  /show/…' }), { marginBottom: '8px' }),
    field('What it is about (optional, used in the deck)', _jsx('input', { style: input, value: podSubject, onChange: e => setPodSubject(e.target.value), placeholder: 'e.g. AI travel agents and booking services' }), { marginBottom: '8px' }),
    _jsxs('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '10px' }, children: [
      field('Title must contain (one per line, show only)', _jsx('textarea', { style: { ...input, minHeight: '34px' }, value: podMustInclude, onChange: e => setPodMustInclude(e.target.value), placeholder: 'agent' })),
      field('Newest N episodes (0 = all, show only)', _jsx('input', { style: input, type: 'number', min: 0, max: 500, value: podLatest, onChange: e => setPodLatest(e.target.value) })),
      field('Episodes to analyse', _jsx('input', { style: input, type: 'number', min: 1, max: 20, value: podMaxEpisodes, onChange: e => setPodMaxEpisodes(e.target.value) })),
    ] }),
    _jsxs('label', { style: { fontSize: '12px', cursor: 'pointer', display: 'block', marginTop: '8px' }, children: [_jsx('input', { type: 'checkbox', checked: podNoWhisper, onChange: e => setPodNoWhisper(e.target.checked) }), ' Text transcripts only — do not transcribe audio (faster)'] }),
    _jsx('div', { style: { fontSize: '11px', color: 'var(--muted, #6b7280)', marginTop: '8px' }, children: 'One episode = deep-dive, unclear terms enriched from the web. A whole show = survey across episodes. Spotify audio is reached through the public feed. The deck cites every episode.' }),
  ] })

  const demoCard = _jsxs('div', { style: card, children: [
    sectionTitle('Explain an application through a real example'),
    field('Application address', _jsx('input', {style:input, value:demoUrl, onChange:e=>setDemoUrl(e.target.value), placeholder:'http://localhost:…/  or  file:///…/watch.html'}), {marginBottom:'10px'}),
    _jsx('button', {style:{...btn,marginBottom:'8px'}, 'aria-pressed':dictation==='recording', disabled:!voiceSupported || demoAction || ['starting','transcribing'].includes(dictation), onClick:()=>dictation==='recording'?stopDictation(false):startDictation(), children:dictation==='recording'?'⏹ Stop dictation':'🎤 Dictate'}),
    field('What should the viewer learn?', _jsx('textarea', {style:{...input,minHeight:'90px'},value:demoGoal,onChange:e=>setDemoGoal(e.target.value),placeholder:'For example: show how a learner opens a lesson, replays an explanation, and keeps a note.'})),
    _jsx('button', {style:{...btn,marginTop:'6px'},disabled:!demoGoal.trim()||improving,onClick:improve,children:improving?'Improving wording…':'Improve wording'}),
    note ? _jsx('p',{style:{fontSize:'12px',color:'var(--muted)',background:'var(--card)'},children:note}) : null,
    field('Application source folder (optional, read only)',_jsx('input',{style:input,value:demoSource,onChange:e=>setDemoSource(e.target.value),placeholder:'/absolute/path/to/application'}),{marginTop:'10px',marginBottom:'10px'}),
    _jsxs('div',{style:{display:'grid',gridTemplateColumns:'1fr 1fr',gap:'10px'},children:[
      field('Approximate length in seconds',_jsx('input',{style:input,type:'number',min:20,max:300,value:demoDuration,onChange:e=>setDemoDuration(e.target.value)})),
      field('Voice expression',_jsx('input',{style:input,type:'number',min:0.8,max:1,step:0.05,value:demoExpression,onChange:e=>setDemoExpression(e.target.value)})),
    ]}),
    _jsx('p',{style:{fontSize:'12px',color:'var(--muted)',background:'var(--card)'},children:'Heart explains; Michael asks questions. Natural speech with pauses to observe the application. Output: MP4, captions and script.'}),
    _jsxs('div',{style:{display:'flex',gap:'8px',flexWrap:'wrap',alignItems:'center'},children:[
      !demoRuntime.ready ? _jsx('button',{style:btn,disabled:demoAction||demoRuntime.installing,onClick:()=>demoCommand('setup'),children:demoRuntime.installing?'Preparing…':'Prepare local voice and browser'}) : null,
      _jsx('button',{style:btn,disabled:!demoRuntime.ready||!demoUrl.trim()||demoAction||demoRuntime.loginOpen,onClick:()=>demoCommand('login',{url:demoUrl}),children:demoRuntime.loginOpen?'Close the sign-in browser when finished':'Sign in to the demo application'}),
      _jsx('span',{style:{fontSize:'11px',color:'var(--muted)',background:'var(--card)'},children:demoRuntime.message||'Checking local demo runtime…'}),
    ]}),
  ]})


  const smallBtn = (active) => ({ background: active ? '#b91c1c' : 'transparent', color: active ? '#fff' : 'var(--text, #e2e8f0)', border: '1px solid ' + (active ? '#b91c1c' : 'var(--border, #2d2f3d)'), padding: '5px 12px', borderRadius: '9999px', fontSize: '12px', cursor: 'pointer', whiteSpace: 'nowrap' })
  const muted = { fontSize: '11px', color: 'var(--muted, #6b7280)' }
  const micFor = (setter, key, fieldHint) => {
    if (!voiceSupported) return null
    const listening = dictation === 'recording' && dictKey === key
    const labelText = (listening ? 'Stop dictation' : 'Dictate') + (fieldHint ? ' — ' + fieldHint : '')
    return _jsx('button', {
      type: 'button', 'aria-label': labelText, title: labelText, 'aria-pressed': listening,
      disabled: (dictation !== 'idle' && dictation !== 'recording') || improving || busy || (dictation === 'recording' && dictKey !== key),
      onClick: () => dictation === 'recording' ? stopDictation(false) : startDictation(setter, key),
      style: smallBtn(listening),
      children: listening ? '⏹' : '🎤',
    })
  }
  const roleLabel = (i) => epSpeakers.length === 1 ? 'Speaker' : epFormat === 'interview' ? (i === 0 ? 'Host' : 'Guest ' + i) : (i === 0 ? 'Moderator' : 'Participant ' + i)
  const voiceOption = (v) => _jsx('option', { value: v.id, children: v.name + ' — ' + [v.gender, v.accent].filter(Boolean).join(', ') + (v.kind === 'personal' ? ' (real voice)' : '') }, v.id)
  const personal = podVoices.filter(v => !v.builtin)

  const episodeCard = _jsxs(_Fragment, { children: [
    _jsxs('div', { style: card, children: [
      sectionTitle('What the podcast is about'),
      field('Title (optional)', _jsx('input', { style: input, value: title, onChange: e => setTitle(e.target.value), placeholder: 'e.g. Local models: worth it for a bank?' }), { marginBottom: '8px' }),
      _jsx('label', { style: label, htmlFor: 'ep-topic', children: 'Topic and key points' }),
      _jsx('textarea', { id: 'ep-topic', style: { ...input, minHeight: '120px', lineHeight: 1.5, fontFamily: 'inherit' }, value: epTopic, onChange: e => setEpTopic(e.target.value),
        onKeyDown: e => { if (e.key === 'Escape' && dictation === 'recording') { e.preventDefault(); stopDictation(true); setNote('Dictation discarded.') } },
        placeholder: 'What should the people talk about? The questions to cover, the points that matter, anything to leave out.' }),
      _jsxs('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', margin: '6px 0 10px' }, children: [
        voiceSupported ? _jsx('button', { type: 'button', 'aria-pressed': dictation === 'recording' && dictKey === 'topic', 'aria-label': dictation === 'recording' && dictKey === 'topic' ? 'Stop dictation' : 'Dictate', disabled: (dictation !== 'idle' && dictation !== 'recording') || improving || busy,
          onClick: () => dictation === 'recording' ? stopDictation(false) : startDictation(setEpTopic, 'topic'),
          style: smallBtn(dictation === 'recording' && dictKey === 'topic'),
          children: dictation === 'recording' && dictKey === 'topic' ? '⏹ Stop dictation' : '🎤 Dictate' }) : null,
        _jsx('button', { type: 'button', disabled: improving || busy || !epTopic.trim() || dictation !== 'idle', onClick: improve, style: smallBtn(false), children: improving ? '✨ …' : '✨ Improve wording' }),
        dictation === 'recording' ? _jsx('span', { style: { fontSize: '11px', color: 'var(--danger, #b91c1c)' }, children: '● Recording. Click Stop when done, Esc to discard.' })
          : note ? _jsx('span', { style: muted, children: note }) : null,
      ] }),
      _jsxs('details', { children: [
        _jsx('summary', { style: { fontSize: '12px', cursor: 'pointer', marginBottom: '6px' }, children: 'Documents, web pages and project folders' + ((epDocs + epUrls + epRepos).trim() ? ' (added)' : ' (optional)') }),
        _jsxs('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '10px', marginTop: '6px' }, children: [
          field('Documents (full path, one per line)', _jsx('textarea', { style: { ...input, minHeight: '56px' }, value: epDocs, onChange: e => setEpDocs(e.target.value), placeholder: '~/Documents/meeting-notes.md' })),
          field('Web pages (one per line)', _jsx('textarea', { style: { ...input, minHeight: '56px' }, value: epUrls, onChange: e => setEpUrls(e.target.value), placeholder: 'https://example.com/article' })),
          field('Project folders (one per line)', _jsx('textarea', { style: { ...input, minHeight: '56px' }, value: epRepos, onChange: e => setEpRepos(e.target.value), placeholder: '~/repos/my-project' })),
        ] }),
      ] }),
    ] }),

    _jsxs('div', { style: card, children: [
      sectionTitle('People'),
      _jsxs('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1.4fr 1fr 1fr 1fr', gap: '10px', marginBottom: '12px' }, children: [
        field('Number of people', _jsx('select', { style: input, value: epSpeakers.length, onChange: e => setSpeakerCount(Number(e.target.value)),
          children: [1, 2, 3, 4].map(n => _jsx('option', { value: n, children: n === 1 ? '1 (a talk)' : String(n) }, n)) })),
        epSpeakers.length > 1 ? field('Format', _jsx('select', { style: input, value: epFormat, onChange: e => setEpFormat(e.target.value), children: [
          _jsx('option', { value: 'interview', children: 'Interview: a host asks the guests' }, 'interview'),
          _jsx('option', { value: 'discussion', children: 'Discussion: people exchange views' }, 'discussion'),
        ] })) : _jsx('div', { style: { ...muted, alignSelf: 'end' }, children: 'One person gives a short talk.' }),
        field('Length (minutes)', _jsx('input', { style: input, type: 'number', min: 1, max: 20, value: epMinutes, onChange: e => setEpMinutes(e.target.value) })),
        field('Audience', _jsx('select', { style: input, value: audience, onChange: e => setAudience(e.target.value), children: AUDIENCES.map(a => _jsx('option', { value: a.value, children: a.label }, a.value)) })),
        field('Expression (0.8 to 1)', _jsx('input', { style: input, type: 'number', min: 0.8, max: 1, step: 0.05, value: epExpression, onChange: e => setEpExpression(e.target.value) })),
      ] }),
      epSpeakers.map((sp, i) => _jsxs('div', { style: { display: 'grid', gridTemplateColumns: '90px 1.3fr 1fr 2fr', gap: '10px', alignItems: 'end', marginBottom: '8px' }, children: [
        _jsx('div', { style: { fontSize: '12px', fontWeight: 600, paddingBottom: '7px' }, children: roleLabel(i) }),
        field('Voice', _jsxs('div', { style: { display: 'flex', gap: '6px' }, children: [
          _jsx('select', { style: input, value: sp.voice, onChange: e => pickVoice(i, e.target.value), children: [
            _jsx('option', { value: '', children: '— choose a voice —' }, ''),
            _jsx('optgroup', { label: 'Voices', children: podVoices.filter(v => v.builtin).map(voiceOption) }, 'b'),
            personal.length ? _jsx('optgroup', { label: 'Your voices', children: personal.map(voiceOption) }, 'p') : null,
          ] }),
          _jsx('button', { type: 'button', style: smallBtn(false), disabled: !sp.voice, title: 'Listen to this voice', 'aria-label': 'Listen to this voice', onClick: () => playSample(sp.voice), children: '▶' }),
        ] })),
        field('Name', _jsx('input', { style: input, value: sp.name, onChange: e => setSpeaker(i, { name: e.target.value }) })),
        field('Specialty (optional)', _jsxs('div', { style: { display: 'flex', gap: '6px' }, children: [
          _jsx('input', { style: input, value: sp.specialty, onChange: e => setSpeaker(i, { specialty: e.target.value }), placeholder: i === 0 && epFormat === 'interview' && epSpeakers.length > 1 ? 'e.g. technology journalist' : 'e.g. security architect at a bank' }),
          micFor(v => setEpSpeakers(list => list.map((s2, j) => j === i ? { ...s2, specialty: typeof v === 'function' ? v(s2.specialty) : v } : s2)), 'specialty-' + i, 'the specialty'),
        ] })),
      ] }, i)),
      new Set(epSpeakers.map(s => s.voice)).size < epSpeakers.length ? _jsx('div', { style: { fontSize: '11px', color: 'var(--danger, #b91c1c)' }, children: 'Choose a different voice for each person.' }) : null,
      _jsxs('details', { style: { marginTop: '10px' }, children: [
        _jsx('summary', { style: { fontSize: '12px', cursor: 'pointer' }, children: 'Add your own voice' + (personal.length ? ' (' + personal.length + ' saved)' : '') }),
        _jsxs('div', { style: { marginTop: '8px' }, children: [
          _jsx('div', { style: muted, children: 'Read this text aloud for 20 to 40 seconds, at a normal, steady volume, close to the microphone, in a quiet room. Keep your voice strong to the end of each sentence. The recording stays on this computer.' }),
          _jsx('blockquote', { style: { fontSize: '13px', lineHeight: 1.5, margin: '8px 0', padding: '8px 12px', borderLeft: '3px solid var(--accent, #7c3aed)', background: 'var(--bg, #111)', color: 'var(--text, #e2e8f0)' }, children: readingText }),
          _jsxs('div', { style: { display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap', marginBottom: '8px' }, children: [
            voiceSupported ? _jsx('button', { type: 'button', style: smallBtn(voiceRec === 'recording'), onClick: () => voiceRec === 'recording' ? stopVoiceRec() : startVoiceRec(),
              children: voiceRec === 'recording' ? '⏹ Stop (' + voiceSeconds + ' s)' : '🎤 Record my voice' }) : null,
            _jsx('span', { style: muted, children: 'or' }),
            _jsx('input', { type: 'file', accept: 'audio/*,video/*', 'aria-label': 'Choose an audio file', style: { fontSize: '12px' }, onChange: e => { setVoiceFile(e.target.files && e.target.files[0] || null); setVoiceBlob(null); setVoiceNote('') } }),
            recordedUrl ? _jsx('audio', { src: recordedUrl, controls: true, style: { height: '32px' } }) : null,
          ] }),
          _jsxs('div', { style: { display: 'grid', gridTemplateColumns: '1fr 2fr auto', gap: '10px', alignItems: 'center' }, children: [
            _jsx('input', { style: input, value: newVoiceName, onChange: e => setNewVoiceName(e.target.value), placeholder: 'Voice name, e.g. Anna', 'aria-label': 'Voice name' }),
            _jsxs('label', { style: { fontSize: '12px', cursor: 'pointer' }, children: [_jsx('input', { type: 'checkbox', checked: voiceConsent, onChange: e => setVoiceConsent(e.target.checked) }), ' This is my own voice, or I have the speaker\u2019s permission'] }),
            _jsx('button', { type: 'button', style: { ...btn, opacity: (voiceBlob || voiceFile) && newVoiceName.trim() && voiceConsent && !savingVoice ? 1 : 0.6 },
              disabled: !(voiceBlob || voiceFile) || !newVoiceName.trim() || !voiceConsent || savingVoice, onClick: saveVoice, children: savingVoice ? 'Saving…' : 'Save voice' }),
          ] }),
          voiceNote ? _jsx('div', { style: { ...muted, marginTop: '6px' }, children: voiceNote }) : null,
          personal.length ? _jsxs('div', { style: { marginTop: '10px' }, children: [
            _jsx('div', { style: label, children: 'Your saved voices' }),
            personal.map(v => _jsxs('div', { style: { display: 'flex', gap: '8px', alignItems: 'center', fontSize: '12px', padding: '3px 0' }, children: [
              _jsx('button', { type: 'button', style: smallBtn(false), onClick: () => playSample(v.id), 'aria-label': 'Listen to ' + v.name, children: '▶' }),
              _jsx('span', { style: { fontWeight: 600 }, children: v.name }),
              _jsx('span', { style: muted, children: (v.seconds ? v.seconds + ' s' : '') + (v.warning ? ' · quiet recording' : '') }),
              _jsx('button', { type: 'button', style: smallBtn(false), onClick: () => deleteVoice(v), children: 'Delete' }),
            ] }, v.id)),
          ] }) : null,
        ] }),
      ] }),
    ] }),

    _jsxs('div', { style: { ...card, display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }, children: [
      !demoRuntime.ready ? _jsx('button', { style: btn, disabled: demoAction || demoRuntime.installing, onClick: () => demoCommand('setup'), children: demoRuntime.installing ? 'Preparing…' : 'Prepare local voices' }) : null,
      _jsx('span', { style: muted, children: demoRuntime.ready ? 'Local voices ready. The first podcast also downloads the speech checker (about 0.5 GB, once).' : (demoRuntime.message || 'Checking the local voice runtime…') }),
    ] }),
  ] })

  const revoiceCard = _jsxs('div', { style: card, children: [
    sectionTitle('Screen recording to re-voice'),
    field('Recent recordings (Desktop, Movies, Downloads)', _jsx('select', { style: input, value: recordings.some(r => r.path === recPath) ? recPath : '', onChange: e => setRecPath(e.target.value),
      children: [_jsx('option', { value: '', children: recordings.length ? '— choose a recording —' : 'No video found in Desktop / Movies / Downloads' }, '')]
        .concat(recordings.map(r => _jsx('option', { value: r.path, children: r.name + '  ·  ' + r.folder + '  ·  ' + sizeText(r.bytes) + '  ·  ' + r.modified.slice(0, 16).replace('T', ' ') }, r.path))) }), { marginBottom: '8px' }),
    field('… or the full path of the video', _jsx('input', { style: input, value: recPath, onChange: e => setRecPath(e.target.value), placeholder: '~/Desktop/Screen Recording ….mov' }), { marginBottom: '8px' }),
    field('Names and words to spell right (optional)', _jsx('input', { style: input, value: recPrompt, onChange: e => setRecPrompt(e.target.value), placeholder: 'Kiro, Python, Bedrock' }), { marginBottom: '8px' }),
    _jsxs('label', { style: { fontSize: '12px', cursor: 'pointer' }, children: [_jsx('input', { type: 'checkbox', checked: review, onChange: e => setReview(e.target.checked) }), ' Let me check the rewritten text before the video is made'] }),
    _jsx('div', { style: { fontSize: '11px', color: ffmpeg ? 'var(--muted, #6b7280)' : 'var(--danger, #b91c1c)', marginTop: '8px' }, children: 'Needs ffmpeg. The first re-voice installs Whisper (about 2 GB, once).' }),
  ] })

  return _jsxs('div', { style: { maxWidth: '1200px', margin: '0 auto', padding: '16px', fontFamily: 'system-ui', color: 'var(--text, #e2e8f0)' }, children: [
    _jsxs('div', { style: { display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '12px' }, children: [
      _jsx('h2', { style: { margin: 0, fontSize: '18px' }, children: 'Presentation Forge' }),
      _jsx('span', { style: badge('var(--accent-subtle, #e8d5f5)', 'var(--accent, #7c3aed)'), children: current.label }),
    ] }),
    tabBar,
    _jsx('div', { style: { fontSize: '12px', color: 'var(--muted, #6b7280)', marginBottom: '12px' }, children: current.hint }),

    tab === 'demo' ? demoCard : tab === 'episode' ? episodeCard : tab === 'research' ? researchCard : tab === 'podcast' ? podcastCard : tab === 'revoice' ? revoiceCard : _jsxs('div', { style: card, children: [
      _jsx('div', { style: { fontSize: '13px', fontWeight: 600, color: 'var(--accent, #7c3aed)', marginBottom: '10px' }, children: 'Sources (at least one)' }),
      _jsx('label', { style: label, children: 'Topic / outline (free text)' }),
      _jsx('textarea', { style: { ...input, minHeight: '220px', padding: '10px', lineHeight: 1.5, resize: 'vertical', fontFamily: 'inherit' }, value: topic, onChange: e => setTopic(e.target.value), onKeyDown: e => { if (e.key === 'Escape' && dictation === 'recording') { e.preventDefault(); stopDictation(true); setNote('Dictation discarded.') } }, placeholder: 'What should the presentation say?\ne.g. Q3 platform review — reliability, cost, roadmap.\nList the key messages, the story you want to tell, and anything to leave out.' }),
      _jsxs('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', marginTop: '6px', marginBottom: '8px' }, children: [
        voiceSupported ? _jsx('button', {
          disabled: dictation === 'transcribing' || dictation === 'starting' || improving || busy,
          onClick: () => dictation === 'recording' ? stopDictation(false) : startDictation(),
          'aria-pressed': dictation === 'recording',
          'aria-label': dictation === 'recording' ? 'Stop dictation' : 'Dictate',
          title: dictation === 'recording' ? 'Stop and turn the speech into text (Esc discards it)' : 'Dictate the topic with your voice, the same way the chat composer does',
          style: { background: dictation === 'recording' ? 'var(--danger, #b91c1c)' : 'transparent', color: dictation === 'recording' ? 'var(--danger-fg, #fff)' : (dictation === 'idle' ? 'var(--text, #e2e8f0)' : 'var(--muted, #6b7280)'), border: '1px solid ' + (dictation === 'recording' ? 'var(--danger, #b91c1c)' : 'var(--border, #2d2f3d)'), padding: '5px 12px', borderRadius: '9999px', fontSize: '12px', cursor: dictation === 'transcribing' || dictation === 'starting' || improving || busy ? 'default' : 'pointer', whiteSpace: 'nowrap' },
          children: dictation === 'recording' ? '⏹ Stop dictation' : dictation === 'idle' ? '🎤 Dictate' : '🎤 …',
        }) : null,
        _jsx('button', {
          disabled: improving || busy || !topic.trim() || dictation !== 'idle', onClick: improve,
          title: 'Rephrase the text with the model, the same way the chat composer does',
          style: { background: 'transparent', color: topic.trim() && !improving && dictation === 'idle' ? 'var(--text, #e2e8f0)' : 'var(--muted, #6b7280)', border: '1px solid var(--border, #2d2f3d)', padding: '5px 12px', borderRadius: '9999px', fontSize: '12px', cursor: improving || busy || !topic.trim() || dictation !== 'idle' ? 'default' : 'pointer', whiteSpace: 'nowrap' },
          children: improving ? '✨ …' : '✨ Rephrase',
        }),
        dictation === 'recording' ? _jsx('span', { style: { fontSize: '11px', color: 'var(--danger, #b91c1c)' }, children: '● Recording — click Stop when done, Esc to discard' })
          : note ? _jsx('span', { style: { fontSize: '11px', color: 'var(--muted, #6b7280)' }, children: note }) : null,
      ] }),
      _jsx('label', { style: label, children: 'Document paths (one per line)' }),
      _jsx('textarea', { style: { ...input, minHeight: '40px', marginBottom: '8px' }, value: documents, onChange: e => setDocuments(e.target.value), placeholder: '/abs/path/brief.md' }),
      _jsx('label', { style: label, children: 'Repo paths (one per line)' }),
      _jsx('textarea', { style: { ...input, minHeight: '40px', marginBottom: '8px' }, value: repos, onChange: e => setRepos(e.target.value), placeholder: '~/repos/my-project' }),
      _jsx('label', { style: label, children: 'Website URLs (one per line)' }),
      _jsx('textarea', { style: { ...input, minHeight: '40px' }, value: urls, onChange: e => setUrls(e.target.value), placeholder: 'https://example.com/post' }),
    ] }),

    tab === 'demo' || tab === 'episode' ? null : _jsxs('div', { style: card, children: [
      sectionTitle(isDeck ? 'Settings' : 'Settings (voice)'),
      _jsxs('div', { style: { display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '10px' }, children: [
        field('Title', _jsx('input', { style: input, value: title, onChange: e => setTitle(e.target.value), placeholder: 'optional' })),
        field('Voice', _jsx('select', { style: input, value: voice, onChange: e => setVoice(e.target.value), children: (voices.length ? voices : [{ value: voice }]).filter(v => tab !== 'revoice' || !v.value.startsWith('chatterbox:')).map(v => _jsx('option', { value: v.value, children: (v.label || v.value) + (v.character ? ' — ' + v.character : '') }, v.value)) })),
        isDeck ? field('Slide count', _jsx('input', { style: input, type: 'number', min: 1, max: 60, value: count, onChange: e => setCount(e.target.value) })) : null,
        isDeck ? field('Audience', _jsx('select', { style: input, value: audience, onChange: e => setAudience(e.target.value), children: AUDIENCES.map(a => _jsx('option', { value: a.value, children: a.label }, a.value)) })) : null,
        isDeck ? field('Narration style', _jsx('select', { style: input, value: style, onChange: e => setStyle(e.target.value), children: STYLES.map(s => _jsx('option', { value: s, children: s }, s)) })) : null,
        isDeck ? field('Theme', _jsx('select', { style: input, value: theme, onChange: e => setTheme(e.target.value), children: THEMES.map(t => _jsx('option', { value: t, children: t }, t)) })) : null,
      ] }),
      isDeck && voice.startsWith('chatterbox:') ? _jsxs('div', { style: { display:'flex', alignItems:'center', gap:'10px', marginTop:'10px' }, children: [
        !demoRuntime.ready ? _jsx('button', { style:btn, disabled:demoAction || demoRuntime.installing, onClick:()=>demoCommand('setup'), children:demoRuntime.installing ? 'Preparing…' : 'Prepare local voices' }) : null,
        _jsx('span', { style:muted, children:demoRuntime.ready ? 'Local Heart and Michael voices are ready.' : 'Local narration needs the optional voice setup.' }),
      ] }) : null,
      isDeck ? _jsxs('div', { style: { display: 'flex', gap: '16px', marginTop: '12px', alignItems: 'center', flexWrap: 'wrap' }, children: [
        _jsx('span', { style: label, children: 'Outputs:' }),
        _jsxs('label', { style: { fontSize: '12px', cursor: 'pointer' }, children: [_jsx('input', { type: 'checkbox', checked: wantHtml, onChange: e => setWantHtml(e.target.checked) }), ' HTML'] }),
        _jsxs('label', { style: { fontSize: '12px', cursor: 'pointer' }, children: [_jsx('input', { type: 'checkbox', checked: wantPptx, onChange: e => setWantPptx(e.target.checked) }), ' PPTX'] }),
        _jsxs('label', { style: { fontSize: '12px', cursor: ffmpeg ? 'pointer' : 'not-allowed', opacity: ffmpeg ? 1 : 0.5 }, title: ffmpeg ? '' : 'ffmpeg not found — MP4 export needs it', children: [_jsx('input', { type: 'checkbox', checked: wantVideo, disabled: !ffmpeg, onChange: e => setWantVideo(e.target.checked) }), ' + Video (MP4)'] }),
      ] }) : _jsx('div', { style: { fontSize: '11px', color: 'var(--muted, #6b7280)', marginTop: '8px' }, children: 'Output: the same video with the new voice (MP4), plus the rewritten text.' }),
    ] }),

    err ? _jsx('div', { style: { ...card, color: 'var(--danger, #b91c1c)', borderColor: 'var(--danger, #b91c1c)' }, children: err }) : null,

    _jsx('button', { style: { ...btn, opacity: busy || !ready ? 0.6 : 1, cursor: busy || !ready ? 'default' : 'pointer' }, disabled: busy || !ready, onClick: generate, children: busy ? 'Launching…' : current.action }),

    _jsxs('div', { style: { ...card, marginTop: '16px' }, children: [
      _jsxs('div', { style: { fontSize: '13px', fontWeight: 600, color: 'var(--accent, #7c3aed)', marginBottom: '8px' }, children: ['Jobs (', jobs.length, ')'] }),
      jobs.length === 0 ? _jsx('div', { style: { fontSize: '12px', color: 'var(--muted, #6b7280)' }, children: 'No jobs yet.' }) :
        jobs.map(j => _jsxs('div', { style: { padding: '8px 0', borderBottom: '1px solid var(--border, #2d2f3d)' }, children: [
          _jsxs('div', { style: { display: 'flex', alignItems: 'center', gap: '8px', fontSize: '12px' }, children: [
            _jsx('span', { style: badge('var(--bg-hover, #e5e7eb)', 'var(--muted, #374151)'), children: KIND_LABEL[j.kind || 'deck'] || 'Presentation' }),
            _jsx('span', { style: { fontWeight: 600, maxWidth: '260px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }, children: j.title }),
            statusBadge(j.status),
            _jsx('span', { style: { color: 'var(--muted, #6b7280)', fontSize: '10px' }, children: j.createdAt }),
          ] }),
          j.kind === 'episode' && j.phase ? _jsx('div', { style: { fontSize: '12px', color: 'var(--muted)', marginTop: '4px' }, children: j.phase }) : null,
          j.kind === 'episode' && j.status === 'failed' ? _jsx('button', { style: btn, onClick: () => episodeRetry(j.jobId), children: 'Retry podcast' }) : null,
          j.kind === 'demo' && j.phase ? _jsx('div',{style:{fontSize:'12px',color:'var(--muted)',background:'var(--card)',marginTop:'4px'},children:j.phase}) : null,
          j.kind === 'demo' && j.status === 'failed' ? _jsx('button',{style:btn,onClick:()=>demoCommand('retry/'+j.jobId),disabled:demoAction,children:'Retry demo'}) : null,
          j.error ? _jsx('div', { style: { fontSize: '11px', color: 'var(--danger, #b91c1c)', marginTop: '4px' }, children: j.error }) : null,
          j.status === 'review' ? _jsx('div', { style: { fontSize: '11px', color: 'var(--info-text, #1d4ed8)', marginTop: '4px' }, children: 'The rewritten text is ready — open this job\u2019s chat to check it and say go.' }) : null,
          _jsx('div', { style: { display: 'flex', gap: '10px', marginTop: '6px' }, children: (j.outputs || []).map(o => {
            const href = `${API}/output/${j.jobId}/${o.file}`
            return _jsxs('a', { href, target: '_blank', style: { color: 'var(--accent, #7c3aed)', fontSize: '11px', textDecoration: 'none' }, children: [o.file, ' (', sizeText(o.bytes), ')'] }, o.file)
          }) }),
          (j.outputs || []).some(o => o.file === 'deck.html') ?
            _jsx('iframe', { src: `${API}/output/${j.jobId}/deck.html`, style: { width: '100%', height: '360px', border: '1px solid var(--border, #2d2f3d)', borderRadius: '6px', marginTop: '8px', background: '#fff' } }) : null,
          (j.outputs || []).some(o => o.file === 'podcast.mp3') ?
            _jsx('audio', { src: `${API}/output/${j.jobId}/podcast.mp3`, controls: true, preload: 'metadata', style: { width: '100%', marginTop: '8px' } }) : null,
          (j.outputs || []).some(o => o.file === 'demo.mp4') ?
            _jsx('video', { src: `${API}/output/${j.jobId}/demo.mp4`, controls: true, preload:'metadata', style:{width:'100%',maxHeight:'420px',marginTop:'8px',borderRadius:'6px'}, children:_jsx('track',{src:`${API}/output/${j.jobId}/captions.vtt`,kind:'captions',srcLang:'en',label:'English',default:true}) }) : null,
          (j.outputs || []).some(o => o.file === 'revoiced.mp4') ?
            _jsx('video', { src: `${API}/output/${j.jobId}/revoiced.mp4`, controls: true, preload: 'metadata', style: { width: '100%', maxHeight: '360px', borderRadius: '6px', marginTop: '8px', background: '#000' } }) : null,
        ] }, j.jobId)),
    ] }),
  ] })
}
