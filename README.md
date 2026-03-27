# Fitness Evidence MCP Server

An MCP server that gives Claude access to peer-reviewed fitness and nutrition research from PubMed. Ask Claude evidence-based questions about training, nutrition, supplements, and recovery — backed by real studies with quality scores.

## What it does

Once connected, Claude gets 5 research tools:

| Tool | Description |
|------|-------------|
| `search_fitness_evidence` | Semantic search over paper abstracts using natural language |
| `get_fitness_paper` | Get full details for a specific paper by PubMed ID |
| `filter_fitness_papers` | Filter papers by study type, quality score, year, journal, population |
| `get_fitness_evidence_summary` | Database overview — paper counts, top journals, year range |
| `search_fitness_author` | Find all papers by a specific researcher |

Papers are scored by evidence quality: meta-analyses > systematic reviews > RCTs > clinical trials > observational studies.

## Quick start

### 1. Clone and install

```bash
git clone https://github.com/YOUR_USERNAME/fitness-mcp.git
cd fitness-mcp
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure

```bash
cp .env.example .env
```

Edit `.env` and add your NCBI API key (optional but recommended for faster ingestion):
- Get one free at https://www.ncbi.nlm.nih.gov/account/settings/

Edit `config/seed_queries.json`:
- Set `entrez.email` to your email (required by NCBI's terms of use)
- Customize seed authors, journals, and topics to your interests

### 3. Ingest papers from PubMed

```bash
# Preview how many papers each query finds
python -m ingestion.fetch_pubmed --dry-run

# Fetch papers (authors + topics, ~15 min)
python -m ingestion.fetch_pubmed

# Generate embeddings for semantic search
python -m embeddings.embed_chunks
```

### 4. Connect to Claude

Add this to your Claude Desktop config (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS):

```json
{
  "mcpServers": {
    "fitness-evidence": {
      "command": "/ABSOLUTE/PATH/TO/fitness-mcp/.venv/bin/python",
      "args": ["-m", "mcp_server.server"],
      "cwd": "/ABSOLUTE/PATH/TO/fitness-mcp"
    }
  }
}
```

Or for Claude Code, add to your project's `.mcp.json`:

```json
{
  "mcpServers": {
    "fitness-evidence": {
      "command": ".venv/bin/python",
      "args": ["-m", "mcp_server.server"]
    }
  }
}
```

Restart Claude and the fitness evidence tools will be available.

## Example prompts

Once connected, try asking Claude:

- "What does the research say about optimal protein intake for muscle growth?"
- "Find meta-analyses on creatine and strength"
- "What are the highest-quality studies on training volume and hypertrophy?"
- "Show me recent papers by Schoenfeld BJ"
- "What does the evidence say about sleep supplements for recovery?"

## Customizing your database

The `config/seed_queries.json` file controls what gets ingested. You can:

- **Add authors** — researchers whose work you want to track
- **Add journals** — specific journals to pull from (use `--all` flag to include these)
- **Add topics** — custom PubMed search queries for your areas of interest
- **Adjust date range** — default is 2010–2026

After editing, re-run ingestion to fetch new papers.

## Project structure

```
fitness-mcp/
├── config/
│   └── seed_queries.json      # Authors, journals, topics to ingest
├── ingestion/
│   └── fetch_pubmed.py        # PubMed fetcher + metadata extraction
├── embeddings/
│   └── embed_chunks.py        # Sentence-transformer embedding pipeline
├── storage/
│   └── database.py            # SQLite schema + helpers
├── mcp_server/
│   ├── server.py              # FastMCP server (tool definitions)
│   └── tools.py               # Tool implementations (search, filter, etc.)
├── data/                      # Created on first run (gitignored)
│   ├── papers.db              # SQLite database
│   └── chroma/                # ChromaDB vector store
├── .env.example               # Environment template
├── pyproject.toml
├── requirements.txt
└── README.md
```

## Requirements

- Python 3.10+
- ~2GB disk space for embeddings model (downloaded on first run)
- Database size depends on ingestion scope (~25MB for default seed queries)

## License

MIT
