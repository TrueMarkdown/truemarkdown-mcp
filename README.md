# TrueMarkdown MCP

mcp-name: io.github.TrueMarkdown/truemarkdown

TrueMarkdown MCP is a local stdio adapter for Claude Code, Codex, and other
MCP clients. It exposes `convert_document` for PDF, DOCX, HTML/HTM, and TXT.
The adapter reads the selected file locally and uploads it to the
TrueMarkdown HTTPS API. Conversion is remote and consumes your account's
credits. Only upload files you are authorized to send.

## Setup

Requires Python 3.10+ and an API key from the [TrueMarkdown portal](https://truemarkdown.com/portal).
The adapter has no third-party Python runtime dependencies.

```bash
export TRUEMARKDOWN_API_KEY='<your key>'
export TRUEMARKDOWN_DOCUMENT_ROOT='/absolute/path/to/documents'
```

Set an explicit document root to limit file access. If unset, the adapter uses
the MCP process's working directory. `TRUEMARKDOWN_API_URL` can optionally
select a different trusted HTTPS origin.

Run the [PyPI package](https://pypi.org/project/truemarkdown-mcp/) with
[uv](https://docs.astral.sh/uv/):

```bash
claude mcp add truemarkdown -- uvx truemarkdown-mcp
```

For Codex, in `~/.codex/config.toml`:

```toml
[mcp_servers.truemarkdown]
command = "uvx"
args = ["truemarkdown-mcp"]
env_vars = ["TRUEMARKDOWN_API_KEY", "TRUEMARKDOWN_DOCUMENT_ROOT"]
```

Launch the client with those environment variables set. Do not put the key in
shared configuration. When using a source checkout, substitute
`python3 /absolute/path/to/truemarkdown_mcp.py` for `uvx truemarkdown-mcp`.

If the conversion result is uncertain, reuse the returned idempotency key
with the same file and settings within 24 hours. See the
[TrueMarkdown API docs](https://truemarkdown.com/docs) for conversion modes and limits.

## Releasing

For the first release, add a [pending Trusted Publisher](https://pypi.org/manage/account/publishing/)
on PyPI: project `truemarkdown-mcp`, GitHub owner `TrueMarkdown`, repository
`truemarkdown-mcp`, workflow `publish.yml`, environment `pypi`. Then run
**Publish TrueMarkdown MCP** from `main` in GitHub Actions. It builds and
checks the wheel, publishes to PyPI, then registers `server.json` using GitHub
OIDC. For subsequent releases, keep the package, MCP server, and manifest
versions in sync.

## License

The standalone MCP adapter and its release files are licensed under
[Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0). This license does
not apply to the TrueMarkdown service or the private conversion engine.
