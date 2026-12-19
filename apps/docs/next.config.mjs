import { createMDX } from 'fumadocs-mdx/next';

const withMDX = createMDX();

export default withMDX({
  reactStrictMode: true,
  // Project instructions and dependency maintenance live at the repository root.
  agentRules: false,
  experimental: { agentUpgrade: false },
});
