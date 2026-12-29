import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import { DocsLayout } from 'fumadocs-ui/layouts/docs';
import { Providers } from '../components/providers';
import { source } from '../lib/source';
import './global.css';

export const metadata: Metadata = {
  title: { default: 'Tride Docs', template: '%s - Tride Docs' },
  description: 'Tride guides, architecture diagrams, and API reference.',
  // Link previews need full addresses, so they always use the public docs.
  openGraph: {
    type: 'website',
    siteName: 'Tride',
    images: [{ url: 'https://serhiinkh.github.io/tride/docs/preview.jpg', width: 1200, height: 630, alt: 'Tride Documentation' }],
  },
  twitter: { card: 'summary_large_image' },
  icons: { icon: `${process.env.NEXT_PUBLIC_DOCS_BASE_PATH}/favicon.svg` },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="flex min-h-screen flex-col">
        <Providers>
          <DocsLayout
            tree={source.getPageTree()}
            nav={{
              title: (
                <span className="inline-flex items-center gap-2 font-semibold">
                  <svg viewBox="0 0 100 100" aria-hidden="true" className="size-6">
                    <polygon fill="currentColor" points="10,14 50,30 90,14 90,29 50,45 10,29" />
                    <polygon fill="currentColor" points="30,42 50,50 70,42 70,57 50,65 30,57" />
                    <polygon fill="currentColor" points="30,62 50,70 70,62 70,77 50,85 30,77" />
                  </svg>
                  Tride
                </span>
              ),
            }}
          >
            {children}
          </DocsLayout>
        </Providers>
      </body>
    </html>
  );
}
