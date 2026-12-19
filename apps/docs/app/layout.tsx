import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import { DocsLayout } from 'fumadocs-ui/layouts/docs';
import { Providers } from '../components/providers';
import { source } from '../lib/source';
import './global.css';

export const metadata: Metadata = {
  title: { default: 'Tride Docs', template: '%s - Tride Docs' },
  description: 'Tride guides, architecture diagrams, and API reference.',
  icons: { icon: '/favicon.svg' },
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
                  <svg viewBox="0 0 32 32" aria-hidden="true" className="size-6">
                    <polygon fill="currentColor" points="5,8 11,8 9,16 7,16" />
                    <polygon fill="currentColor" points="13,8 19,8 17,26 15,26" />
                    <polygon fill="currentColor" points="21,8 27,8 25,16 23,16" />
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
