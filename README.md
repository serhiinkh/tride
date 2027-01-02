[![The Tride logo made of many small sheets of paper, with the text: Shared context for your team and its AI agents.](apps/site/public/preview.png)](https://serhiinkh.github.io/tride/)

Tride brings your team's documents and connected apps into one private workspace that people
and AI agents can search, cite, and keep up to date. It runs on your own computer or server,
or in your own Google Cloud project.

## Try It

With [Docker](https://docs.docker.com/get-started/get-docker/) running on your computer:

```bash
curl -fsSL https://serhiinkh.github.io/tride/try.sh | bash
```

It asks which AI models to use and starts Tride. You need an OpenAI or Gemini API key. On a Mac
with an Apple chip, free open-source models work too. Run the same command again to stop Tride or
delete it. [Try Tride](https://serhiinkh.github.io/tride/docs/try-tride) explains the choices.

## What It Does

- **One place for team knowledge.** Upload files and connect sources such as
  Google Drive and Jira, and search everything together.
- **Answers you can check.** Chat reads your documents and links its answers to the
  text it used.
- **Works with your agents.** Codex, Claude, and other MCP clients can search and read
  the same project, with only the access you give them.
- **Changes stay visible.** The history shows who changed what. A change can also wait as a
  suggestion for your team to apply or dismiss. For files Tride can't edit, such as
  PDFs, the correction is added as a note.
- **Helps fix outdated documents.** When an agent sees that documents disagree, or you
  correct something, it asks you and then updates the document.
- **Runs where you want.** Use your laptop, your own server, or your own Google Cloud
  project, with Gemini, OpenAI, or self-hosted open-source models. With your own models,
  your documents never leave your infrastructure, and Tride can work without internet access.

## Design Choices

### Agents get tools, not finished answers

Your agent already knows what it is working on, so Tride does not try to think for it.
It gives the agent search and reading tools and lets it decide what to look up. The
agent sees the original text and can judge it for itself. This works better than a fixed
search pipeline, especially with stronger models [[1]](#papers). For a quick question there is also a
`query` tool that returns a written answer.

### Answers you can check

Answers link to the text they use, so you can open the original and judge for
yourself. This matters most when an answer combines several documents, because that is
where language models most often leave out a source [[2]](#papers). Tride asks the model
to cite each fact separately, even when several come from the same file.

### Documents keep their structure

Before a document can be searched, it has to be split into smaller pieces. Cutting every
file into equal parts is simple, but it separates text from its heading and numbers from
their column names. No single way of splitting suits every document [[3]](#papers), so
Tride follows the structure each file already has. Text stays with its headings, and
tables are split between rows, with the column names repeated in every piece.

PDF, Office, and image files are read with [Docling](https://github.com/docling-project/docling),
which runs as part of Tride, so parsing does not send your files to an outside service.

### Search by meaning and by exact words

Every search runs twice. Vector search finds text that means the same thing in
different words. Keyword search (BM25) catches the names, codes, and terms that vector
search tends to miss. Tride then merges the two lists by rank, which usually beats
either search alone [[4]](#papers).

All of this runs inside PostgreSQL with pgvector and
[pg_textsearch](https://github.com/timescale/pg_textsearch), so there is no separate
search service to operate.

### No knowledge graph for now

Some tools turn your documents into a graph of people, systems, and the links between
them. Tride keeps the original text and lets the agent follow those links by searching
again. An agent with good search tools can match or beat graph-based methods
[[1]](#papers), and there is no second copy of your knowledge to keep up to date.

In a small test, an agent answered five questions about one made-up team chat with 493
messages, first with search tools only, then with a graph as an extra tool. It answered
all five correctly both times, and chose the graph for only two of them. Adding new
messages cost more than 10 times as much with the graph, by estimate, because a model has
to read every message and write down the facts in it. The test doesn't show how an agent
would do with a graph alone, or on larger collections.

Team chats may become a source in Tride, and graphs are worth another look then. Chats
spread knowledge over many short messages, so the links between people, projects, and
decisions may matter more there.

### Papers

1. [A-RAG: Scaling Agentic Retrieval-Augmented Generation via Hierarchical Retrieval Interfaces](https://arxiv.org/abs/2602.03442).
   Mingxuan Du et al., 2026.
2. [Citation Failure: Definition, Analysis and Efficient Mitigation](https://aclanthology.org/2026.tacl-1.66/).
   Buchmann and Gurevych, TACL 2026.
3. [Adaptive Chunking: Optimizing Chunking-Method Selection for RAG](https://arxiv.org/abs/2603.25333).
   Paulo Roberto de Moura Júnior et al., LREC 2026.
4. [An Analysis of Fusion Functions for Hybrid Retrieval](https://arxiv.org/abs/2210.11934).
   Sebastian Bruch, Siyu Gai and Amir Ingber, 2022.

## Get Started

- **On your computer:** the [one command](#try-it) above is the quickest way to try Tride.
- **For a team:** [Cloud Deployment](apps/docs/content/docs/operations/cloud.mdx) installs it in
  your own Google Cloud project.
- **From the source code:** [Getting Started](apps/docs/content/docs/getting-started.mdx) needs
  Docker, Python, and Node.

## Documentation

The full user and operator documentation lives in the Fumadocs docs app.

```bash
make docs
```

Open [http://localhost:15174](http://localhost:15174) locally.

Key docs:

- [Try Tride](apps/docs/content/docs/try-tride.mdx)
- [Local Installation](apps/docs/content/docs/operations/local.mdx)
- [Environment Configuration](apps/docs/content/docs/operations/environment.mdx)
- [Google Drive](apps/docs/content/docs/workspace/google-drive.mdx)
- [Suggested Updates](apps/docs/content/docs/workspace/suggested-updates.mdx)
- [MCP](apps/docs/content/docs/agents/mcp.mdx)
- [MCP Tools](apps/docs/content/docs/agents/tools.mdx)
- [What to Put in Tride](apps/docs/content/docs/knowledge/canonical-context.mdx)
- [Model Providers](apps/docs/content/docs/operations/model-providers.mdx)
- [Optional AI Gateway](apps/docs/content/docs/operations/ai-gateway.mdx)
- [Model Usage](apps/docs/content/docs/operations/model-usage.mdx)
- [Cloud Deployment](apps/docs/content/docs/operations/cloud.mdx)
- [Architecture](apps/docs/content/docs/architecture.mdx)

Engineering rules for agents live in [AGENTS.md](AGENTS.md).

## Contributing and Security

- [Contributing](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)
- [License](LICENSE)
