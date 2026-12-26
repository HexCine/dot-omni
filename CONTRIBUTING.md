# Contributing to `dot-omni`

Contributions, bug reports, security audits, and client integration snippets are very welcome!

## Design Principles

1. **Zero required dependencies:** Everything in `dot_omni/` must run on stock Python 3.11+ standard library. Optional accelerators (`Pillow`, `PyMuPDF`, `pypdf`) must always degrade gracefully via `try: import ... except ImportError`.
2. **Low resource footprint:** Keep idle RAM tiny (`~2 MB`) and avoid spawning heavy runtimes or browser engines.
3. **Security & quota safety by default:**
   - Never bind to non-loopback interfaces (`0.0.0.0`).
   - Keep public tunnel requests strictly isolated to `/dot/mcp/<dot_secret_path>`.
   - Preserve `dot_only_mode: true` (`pure_reasoning`) as the default.
   - Keep local workspace read access strictly opt-in (`workspace_roots: []`).
4. **No secrets in git:** Never commit personal domains, API keys, `whsec_` secrets, or local machine paths.

## Running Tests

```bash
python -B -X utf8 -m unittest discover -s tests -v
```

All tests use Python's built-in `unittest` and run completely offline in ~7 seconds.

## Pull Request Checklist

- [ ] Tests pass locally (`python -B -X utf8 -m unittest discover -s tests -v`).
- [ ] Zero new mandatory third-party dependencies added.
- [ ] Security boundaries preserved (loopback bind, secret path isolation, CSRF nonce, SSRF IP pinning, workspace sandbox).
- [ ] Docs (`README.md` / `README.ru.md`) updated if CLI flags, tools, or endpoints changed.
