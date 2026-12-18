import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../../design/hx.css'
import './app.css'
import './dark.css'

const root = createRoot(document.getElementById('root')!)
const load = location.hash.startsWith('#/call/') ? import('./call-main') : import('./boot-app')

load.then(({ default: Root }) => {
  root.render(
    <StrictMode>
      <Root />
    </StrictMode>,
  )
})
