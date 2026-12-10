# MCP reference

The MCP server **`product-knowledge`** lets Claude Code, or any MCP client, search all knowledge bases. It only reads,
uses no network, and needs no restart after a sync.

| | |
|---|---|
| Start | `python -m knowledge_engine.interfaces.mcp` |
| Transport | Standard input and output: JSON-RPC 2.0, one UTF-8 message per line |
| Knowledge bases | Those in `knowledge-bases/`, or in the folder `KB_HOME` names |
| Protocol versions | 2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05 |

This project registers it in `.mcp.json`. For other projects, see the [integration guide](INTEGRATION-GUIDE.md).

## Which knowledge base is searched

The first rule that applies:

1. The assistant names them in `knowledge_bases`: those.
2. There is only one: that one.
3. The question contains the name, title or an alias of one or more: those.
4. Otherwise **nothing is searched**. The answer lists what there is and asks which is meant.

The server never guesses from how well the results match: scores cannot tell similar products apart.

## `search_knowledge`

| Argument | | Meaning |
|---|---|---|
| `query` | required | A question or keywords, in English |
| `knowledge_bases` | list, up to 4 | Names, titles or aliases. See the rules above |
| `k` | 1–15, default 5 | Passages per knowledge base |
| `mode` | default `hybrid` | `keyword` for exact names and error codes; `semantic` for meaning only |
| `collection` | | Only collections whose name contains this |
| `document` | | Only documents whose name or title contains this |
| `max_tokens` | 200–20000 | Limit for the whole answer. Default 2500, plus 1500 for each further knowledge base |

```
## Informatica (informatica, version 3)
[1] IICS_October2026_RuntimeEnvironments_en.pdf p.143 | Chapter 7: … > Configuring the proxy settings | ref=informatica:1ee6eb9fbf-4d1d60583615
Configuring the proxy settings on Windows
If your organization uses an outgoing proxy server …

## My Product (my-product, version 1)
[2] …
```

- Each knowledge base is searched separately and gets a fair share of the space. Results are never mixed into one
  ranking, because scores from different products cannot be compared.
- If one of several cannot be searched, its heading says why, and the others are still shown.
- **"Low relevance"** under a heading means the documentation may not cover the question. It is a hint: it misses some
  questions about similar products, and very short queries can trigger it wrongly. It is not given in `keyword` mode.

## `read_passage`

| Argument | | Meaning |
|---|---|---|
| `reference` | required | The `ref` of a result. Old passage numbers work too: `informatica:1926` |
| `neighbors` | 0–3, default 1 | Also this many passages before and after |

If the text has changed since, the answer says so and names the document. It never shows other text instead.

## `list_knowledge_bases`

| Argument | Meaning |
|---|---|
| `knowledge_base` | List the documents of this one. Without it: all knowledge bases |
| `collection` | Only collections whose name contains this |

A knowledge base with very many documents lists its collections instead. Name one to see its documents.

## Errors

A problem the assistant can correct, such as an unknown name, comes back as a normal answer marked `isError`, saying
what to do. JSON-RPC errors are only for invalid messages: `-32700`, `-32600`, `-32601`, `-32602`, `-32603`.

## Up to date without a restart

| Change | Seen |
|---|---|
| A sync or rollback; a new knowledge base | At the next search |
| New aliases or settings in `kb.json` | At the next search |
| The list of products in the tool descriptions | In the next session. Searching by name works at once |
| The engine's own code | In the next session |

If a new version turns out to be damaged, the server keeps using the one it had open.
