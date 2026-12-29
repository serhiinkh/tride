import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { DocsBody, DocsPage, DocsTitle } from 'fumadocs-ui/layouts/docs/page';
import { source } from '../../lib/source';
import { getMDXComponents } from '../../mdx-components';
import { OpenAPIPage } from '../../components/openapi-page';
import { StartHeader } from '../../components/start-header';

type Props = { params: Promise<{ slug?: string[] }> };

export function generateStaticParams() {
  return source.generateParams();
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params;
  const page = source.getPage(slug);
  if (!page) notFound();
  return { title: page.data.title, description: page.data.description };
}

export default async function Page({ params }: Props) {
  const { slug } = await params;
  const page = source.getPage(slug);
  if (!page) notFound();
  if ('getOpenAPIPageProps' in page.data) {
    return (
      <DocsPage toc={page.data.toc} full>
        <DocsTitle>{page.data.title}</DocsTitle>
        <OpenAPIPage {...page.data.getOpenAPIPageProps()} />
      </DocsPage>
    );
  }
  const MDX = page.data.body;
  return (
    <DocsPage toc={page.data.toc}>
      {!slug?.length && <StartHeader title={page.data.title} />}
      <DocsBody><MDX components={getMDXComponents()} /></DocsBody>
    </DocsPage>
  );
}
