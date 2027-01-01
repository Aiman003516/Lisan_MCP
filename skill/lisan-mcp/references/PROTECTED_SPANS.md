# Protected Spans Policy

Spans detected by `src/spans.rs` are strictly **read-only**:

| Kind | Pattern | Why Protected |
| :--- | :--- | :--- |
| `code_fence` | ```` ```...``` ```` | Technical source code must never be altered |
| `inline_code` | `` `...` `` | Code identifiers, flags, filenames |
| `url` | `http://...`, `https://...`, `www....` | Punctuation and spelling must remain intact |
| `email` | `user@domain.tld` | Email addresses must remain intact |
| `quoted_quranic_uthmani` | `﴿...﴾` (`U+FD3F`/`U+FD3E`) | Uthmani Quranic orthography (e.g., `الصلوة`, `رحمت`) is sacred & intentional |
| `poetry` | Hemistich lines separated by `***`, `•••`, or `۞` | Classical meter and poetic license (`ضرورة شعرية`) |
| `direct_quote` | `«...»` or `"..."` (when `protect_quotes: true`) | Preserves verbatim quotes and colloquial character dialogue in novels |
