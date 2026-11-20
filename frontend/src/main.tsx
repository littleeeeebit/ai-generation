import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { connect, resolveBaseUrl } from './api'
import App from './App'
import { PanoramaPreview } from './PanoramaPreview'

const root = createRoot(document.getElementById('root')!)
const status = (text: string, detail?: string) =>
  root.render(
    <div className="grid h-screen place-items-center p-8">
      <div className="max-w-2xl space-y-2 text-center">
        <p className="text-sm text-muted-foreground">{text}</p>
        {detail && <pre className="max-h-96 overflow-auto text-left text-xs whitespace-pre-wrap">{detail}</pre>}
      </div>
    </div>,
  )

const preview = new URLSearchParams(location.search).get('panorama-preview')
if (preview && /^[0-9a-f-]{36}$/.test(preview)) {
  root.render(<PanoramaPreview channel={preview} />)
} else {
  status('Starting the backend…')
  resolveBaseUrl()
    .then((url) => {
      connect(url)
      root.render(
        <StrictMode>
          <QueryClientProvider client={new QueryClient()}>
            <App />
          </QueryClientProvider>
        </StrictMode>,
      )
    })
    .catch((err) => status('The backend did not start.', String(err)))
}
