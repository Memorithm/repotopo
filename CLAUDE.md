# repotopo — instructions for agents

- **Public** repository. No private profile here: profiles live outside the
  repository (`REPOTOPO_PROFILES`). Never copy corpus excerpts, machine names or
  paths, tokens, or reports of a private repository into it.
- Python standard library only (3.11+). No dependency to install.
- The analyzer must **execute nothing** from the analyzed repository (no cargo,
  npm, pip, go, hooks, submodules): static reading only.
- The web server listens on `127.0.0.1` only; never expose it.
- Proposed links are **hypotheses**: never present them as proof.
- English is the primary repository language and default for new installations. Keep English documentation, CI and release text first; preserve translated catalogs and user language preferences. Planned Arabic, Urdu and Hindi must not be selectable before the gates in docs/LANGUAGES.md pass.
- English is the default language. Any new user-facing text goes through the
  catalogs `repotopo/locales/{en,fr,ja,ko}.json` (same keys everywhere; the
  `I18n` tests check keys and placeholders).
- Tests: `python3 -m unittest discover -s tests -v`.
