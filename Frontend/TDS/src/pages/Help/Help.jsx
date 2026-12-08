import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { useAuth } from '@/context/AuthContext'
import Breadcrumb from '@/components/Common/Breadcrumb'
import { HELP_SECTIONS } from './helpContent'
import '@/components/Common/Common.css'
import './Help.css'

export default function Help() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const { hash } = useLocation()
  const [activeId, setActiveId] = useState(HELP_SECTIONS[0].id)

  // Arriving from a page's "How to use this page" link (/help#tds-analysis):
  // scroll to that section once it is on screen.
  useEffect(() => {
    const id = decodeURIComponent(hash.replace('#', ''))
    if (!id) return
    const target = document.getElementById(id)
    if (target) {
      target.scrollIntoView({ block: 'start' })
      setActiveId(id)
    }
  }, [hash])

  // Highlight the section being read in the contents list.
  useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries.filter((entry) => entry.isIntersecting)
        if (visible.length) setActiveId(visible[0].target.id)
      },
      { rootMargin: '0px 0px -70% 0px' },
    )
    HELP_SECTIONS.forEach(({ id }) => {
      const el = document.getElementById(id)
      if (el) observer.observe(el)
    })
    return () => observer.disconnect()
  }, [])

  function jumpTo(event, id) {
    event.preventDefault()
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    window.history.replaceState(null, '', `#${id}`)
    setActiveId(id)
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <Breadcrumb current="Help" />
          <h1 className="page-title">Help &amp; User Guide</h1>
          <p className="help-subtitle">
            How to use TDS Intelligence, page by page{isAdmin ? ' (admin view: includes admin-only tasks)' : ''}.
          </p>
        </div>
      </div>

      <div className="help-layout">
        <nav className="help-toc" aria-label="Help contents">
          <div className="help-toc-title">Contents</div>
          {HELP_SECTIONS.map(({ id, title, icon: Icon }) => (
            <a
              key={id}
              href={`#${id}`}
              className={`help-toc-link ${activeId === id ? 'is-active' : ''}`}
              onClick={(event) => jumpTo(event, id)}
            >
              <Icon size={14} />{title}
            </a>
          ))}
        </nav>

        <div className="help-content">
          {HELP_SECTIONS.map(({ id, title, icon: Icon, body: Body }) => (
            <section key={id} id={id} className="help-section">
              <h2 className="help-section-title"><span className="help-section-icon"><Icon size={16} /></span>{title}</h2>
              <div className="help-section-body"><Body isAdmin={isAdmin} /></div>
            </section>
          ))}
        </div>
      </div>
    </div>
  )
}
