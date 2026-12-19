import { loader } from 'fumadocs-core/source';
import { defineDocs } from 'fumadocs-mdx/macro';
import { openapi } from './openapi';

const docs = defineDocs({ dir: 'content/docs', docs: { async: false } });

export const source = loader({
  baseUrl: '/',
  source: {
    docs: docs.toFumadocsSource(),
    api: await openapi.staticSource({ baseDir: 'api-reference', groupBy: 'tag', meta: false }),
  },
  plugins: [
    openapi.loaderPlugin(),
    {
      name: 'tride-navigation',
      transformPageTree: {
        file(node, path) {
          if (path === 'index.mdx') node.name = 'Overview';
          return node;
        },
      },
    },
  ],
});
