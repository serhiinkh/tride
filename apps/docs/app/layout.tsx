import type { Metadata } from 'next'
import { Layout, Navbar } from 'nextra-theme-docs'
import { Head } from 'nextra/components'
import { getPageMap } from 'nextra/page-map'
import 'nextra-theme-docs/style.css'

export const metadata: Metadata = {
  title: {
    default: 'Tride Docs',
    template: '%s - Tride Docs'
  },
  description: 'Documentation for using Tride as a team knowledge workspace.',
  icons: {
    icon: '/favicon.svg'
  }
}

function TrideDocsLogo() {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.5rem', fontWeight: 600 }}>
      <svg
        viewBox="0 0 32 32"
        xmlns="http://www.w3.org/2000/svg"
        aria-hidden="true"
        style={{ width: 24, height: 24 }}
      >
        <polygon fill="currentColor" points="5,8 11,8 9,16 7,16" />
        <polygon fill="currentColor" points="13,8 19,8 17,26 15,26" />
        <polygon fill="currentColor" points="21,8 27,8 25,16 23,16" />
      </svg>
      <span>Tride</span>
    </span>
  )
}

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" dir="ltr" suppressHydrationWarning>
      <Head />
      <body>
        <Layout
          pageMap={await getPageMap()}
          navbar={<Navbar logo={<TrideDocsLogo />} />}
          docsRepositoryBase="https://github.com/serhiinkh/tride/tree/main/apps/docs"
          editLink={null}
          feedback={{ content: null }}
        >
          {children}
        </Layout>
      </body>
    </html>
  )
}
