import { createMDX } from 'fumadocs-mdx/next';

const withMDX = createMDX();

// GitHub Pages serves the docs as files below /tride/docs. Local development stays at /.
const basePath = process.env.DOCS_BASE_PATH || '';

export default withMDX({
  reactStrictMode: true,
  ...(basePath && { output: 'export', basePath, trailingSlash: true }),
  env: { NEXT_PUBLIC_DOCS_BASE_PATH: basePath },
  // Project instructions and dependency maintenance live at the repository root.
  agentRules: false,
  experimental: { agentUpgrade: false },
});
