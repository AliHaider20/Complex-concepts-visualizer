import { useEffect, useRef, useState } from 'react'

const DIFF_COLOR = {
  'medium': '#eab308',
  'hard': '#f97316',
  'very hard': '#ef4444',
}

export default function App() {
  const [url, setUrl] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [concepts, setConcepts] = useState([])
  const [videoId, setVideoId] = useState('')
  const [active, setActive] = useState(null)
  const [visualLoading, setVisualLoading] = useState(false)
  const [repairing, setRepairing] = useState(false)
  const [visuals, setVisuals] = useState({})   // name -> {html, code, library}

  // refs so the message listener always sees current state
  const activeRef = useRef(null)
  const visualsRef = useRef({})
  const retriedRef = useRef({})
  useEffect(() => { activeRef.current = active }, [active])
  useEffect(() => { visualsRef.current = visuals }, [visuals])

  // Listen for JS errors reported by the sandboxed visual iframe.
  // First failure per concept -> auto-repair once with the error fed back.
  useEffect(() => {
    async function onMessage(e) {
      const d = e.data
      if (!d || d.type !== 'viz-error') return
      const c = activeRef.current
      if (!c) return
      const prev = visualsRef.current[c.concept]
      if (!prev) return
      if (retriedRef.current[c.concept]) {
        setError(`The visual for "${c.concept}" has a bug even after an auto-fix. Click the button again to regenerate from scratch.`)
        return
      }
      retriedRef.current[c.concept] = true
      setRepairing(true)
      setError('')
      try {
        const res = await fetch('/api/visualize', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            concept: c.concept,
            context: c.context || '',
            previous_code: prev.code,
            error: d.message,
          }),
        })
        const data = await res.json()
        if (!res.ok) throw new Error(data.detail || 'Repair failed')
        setVisuals(v => ({ ...v, [c.concept]: data }))
      } catch (err) {
        setError(err.message)
      } finally {
        setRepairing(false)
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [])

  async function analyze(e) {
    e.preventDefault()
    setError(''); setConcepts([]); setActive(null); setVisuals({})
    retriedRef.current = {}
    setLoading(true)
    try {
      const res = await fetch('/api/extract', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Extraction failed')
      setConcepts(data.concepts)
      setVideoId(data.video_id)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  async function visualize(c, force = false) {
    setActive(c)
    if (!force && visuals[c.concept]) return
    if (force) {
      retriedRef.current[c.concept] = false
      setVisuals(v => { const n = { ...v }; delete n[c.concept]; return n })
    }
    setVisualLoading(true)
    setError('')
    try {
      const res = await fetch('/api/visualize', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ concept: c.concept, context: c.context || '' }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Visualization failed')
      setVisuals(v => ({ ...v, [c.concept]: data }))
    } catch (err) {
      setError(err.message)
      setActive(null)
    } finally {
      setVisualLoading(false)
    }
  }

  const current = active ? visuals[active.concept] : null

  return (
    <div className="app">
      <header>
        <h1>🧠 Concept Visualizer</h1>
        <p>Paste a YouTube link → get the hard concepts → click one for a visual explanation</p>
      </header>

      <form onSubmit={analyze} className="url-form">
        <input
          type="url"
          placeholder="https://www.youtube.com/watch?v=..."
          value={url}
          onChange={e => setUrl(e.target.value)}
          required
        />
        <button type="submit" disabled={loading}>
          {loading ? 'Analyzing…' : 'Analyze'}
        </button>
      </form>

      {loading && <div className="status">Fetching transcript and asking the AI for hard concepts… (~20s)</div>}
      {error && <div className="error">⚠ {error}</div>}

      {videoId && !loading && (
        <div className="video-row">
          <img src={`https://img.youtube.com/vi/${videoId}/mqdefault.jpg`} alt="thumbnail" />
          <span>{concepts.length} hard concepts found — click one:</span>
        </div>
      )}

      <div className="chips">
        {concepts.map(c => (
          <button
            key={c.concept}
            className={`chip ${active?.concept === c.concept ? 'active' : ''}`}
            style={{ '--diff': DIFF_COLOR[c.difficulty] || '#8b5cf6' }}
            onClick={() => visualize(c)}
            title={c.why_hard}
          >
            {c.concept}
            <span className="badge">{c.difficulty}</span>
          </button>
        ))}
      </div>

      {active && (
        <section className="visual">
          <div className="visual-head">
            <div>
              <h2>{active.concept}</h2>
              <p>{active.why_hard}</p>
            </div>
            {current && (
              <button className="regen" onClick={() => visualize(active, true)} title="Generate a fresh visual">
                ↻ Regenerate
              </button>
            )}
          </div>
          {repairing && <div className="status">The visual hit a bug — asking the AI to fix it…</div>}
          {visualLoading && !current ? (
            <div className="status">Generating visual explanation… (~20–40s on free models)</div>
          ) : (
            current && (
              <iframe
                key={current.code}
                title={active.concept}
                sandbox="allow-scripts"
                srcDoc={current.html}
              />
            )
          )}
        </section>
      )}
    </div>
  )
}
