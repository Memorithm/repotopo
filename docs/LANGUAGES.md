# Language roadmap

English is RepoTopo's primary and fallback language for source documentation,
human-readable reports, CLI and MCP descriptions, CI messages and fresh UI
and setup defaults. Preserve explicit user language preferences and all
existing machine-readable schema identifiers.

| Status | Language | Locale | Writing direction |
| --- | --- | --- | --- |
| Released | English | `en` | LTR |
| Released | French | `fr` | LTR |
| Released | Japanese (Japan) | `ja` | LTR |
| Released | Korean (South Korea) | `ko` | LTR |
| Planned | Arabic / العربية | `ar` | RTL |
| Planned | Urdu / اردو | `ur` | RTL |
| Planned | Hindi / हिन्दी | `hi` | LTR |

The released locales apply to the web window, report, issue and prompt
rendering, and relevant MCP language arguments. Windows Setup itself offers
English and French. The three planned languages are not yet selectable.

## Acceptance criteria for each additional locale

1. Translate the complete English catalog, including errors, explanations,
   evidence, accessibility labels and plural patterns; preserve all keys and
   placeholder names. Have a fluent speaker review terminology and meaning.
2. Validate language-specific number and plural formatting in Python and
   JavaScript, and round-trip JSON and standalone HTML exports without losing
   content or punctuation.
3. For Arabic and Urdu, implement and test RTL layouts with mixed-direction
   code paths, revision identifiers, URLs and command snippets isolated as
   LTR. Ensure focus order, controls, graph legends and text clipping work.
4. For Hindi, check Devanagari shaping, conjuncts and fallback fonts. Check
   native rendering and readability for each locale across platforms.
5. Exercise the actual installed application, language switching, report
   generation, comparison, exports, persistence and MCP language selection.
   Make the locale selectable only after catalog parity and these checks pass.

No translation changes may alter analysis semantics or rename stored IDs.
