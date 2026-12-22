# rattle-mcp

The [Model Context Protocol](https://modelcontextprotocol.io), server side, in plain
[Rattle](https://github.com/anthropics/rattle): JSON-RPC 2.0 framing, the `initialize`
handshake, tools with JSON Schema validation, a stdio transport, and the rules of the
Streamable HTTP transport behind a hook that any HTTP server can call.

> **Status: experimental, v0.2.1.** The core is proved total. Its behaviour is tested,
> but apart from the lifecycle table (below) it is not proved correct. It has had no
> outside review.

JSON comes from [coilson](https://github.com/iluebbe/coilson) 0.1.2, taken from the
Rattle community registry. This crate has no JSON parser of its own.

## What is proved, and what is not

| Crate | Mode | What the build guarantees |
|---|---|---|
| `//core:mcp_core` | plain Rattle, `#![total]` | Every function returns, for every input, without panicking. Rattle checks every overflow, index, slice, cast (`as u8`, `as u64`) and shift as a proof obligation, and all of them are discharged. All recursion terminates, against measures in `core/proofs/Invariants.antt`. The crate does no IO. |
| `lifecycle::gate` | functional contract | Five `ensures` clauses on the decision table: an unknown method is always "not found"; before `initialize`, only `initialize` and `ping` can go through; after it, `initialize` is refused; every other known method goes through; in a stateless session every known method goes through. |
| `//io:mcp_io` | plain Rattle, not total | It is memory-safe, and its overflow and bounds obligations are discharged. Nothing promises it terminates: `serve_stdio` loops until its input ends, and your tools may do anything (`#[unconfined]`). |
| `//examples/demo` | plain Rattle binary | The same as `mcp_io`. |
| `//tests/selftest` | plain Rattle binary | A test harness, not part of the library. Since 0.2.1 it is plain Rattle, not `#![dialect(Rust)]`. The request builders, reply readers, server set-up and line-framing checks are `#[total]`. The sections that drive a server go through `mcp_io`'s `#[unconfined]` entry points, so they are `#[unconfined] #[partial]`. |

What this does **not** prove:

- That `receive` answers each request as MCP says. That is tested (109 checks, below), not
  proved. The proofs establish totality and the gate's table. `server::answer` calls
  `gate`, but no contract states that it obeys it.
- That the schema validator implements JSON Schema. It implements the subset listed
  below, and the tests check that subset.
- That a coilson round trip is faithful. coilson proves that itself (its `write`
  `ensures` that `read` gives the tree back); this crate only relies on it.
- Anything about the stack. A contract never rules out running out of stack. The schema
  walk recurses at most `MAX_SCHEMA_DEPTH = 32` levels. coilson's reader caps nesting at
  128, and a deeper message is a parse error (-32700).

The gate contract was checked against mutation. Letting `tools/list` through before
`initialize`, letting an unknown method proceed, or refusing `tools/call` in a stateless
session each makes the build fail with "`lifecycle-gate` has goals that its tactic
doesn't prove".

## Changes in 0.2.0

For a host that has to stand in for a Python SDK server (written for the Council's port
off `mcp==2.3.0`, and general):

- **Stateless sessions.** `Session::stateless()` is the Python SDK's
  `stateless_http=True`: no lifecycle, every known method (`initialize` included, any
  number of times) goes through. The gate's fifth clause states it.
- **Host validation.** `server.set_validation(Validation::Host)` hands every
  well-formed `tools/call` to the shell unchecked, registered name or not, for a host
  that must reproduce another validator (Pydantic's, say) message for message.
- **`outputSchema`.** `tool.with_output_schema(schema)` lists it in `tools/list`.
- **Capabilities and empty listings.** `ServerInfo.capabilities` replaces the default
  `{"tools":{"listChanged":false}}`; `server.add_empty_list("prompts/list", "prompts")`
  answers a method with an empty list (gated like `tools/list`).
- **The Python SDK's wire shapes.** MCP's own objects (a tool, its annotations, a content
  block, a call result, the `initialize` result) are written with their members in
  alphabetical order, as the Python SDK writes them, so outputs compare byte for byte.
  Host-supplied JSON (schemas, structured content) keeps its order. "Method not found"
  is `{"code":-32601,"message":"Method not found","data":METHOD}`. `"arguments": null`
  reads as `{}`. A non-POST request gets a -32600 body with its 405, and the 415 and 406
  bodies use the SDK's wording.

## Protocol

- **Versions:** the `initialize` handshake at `2025-11-25` (latest), `2025-06-18`,
  `2025-03-26` and `2024-11-05`. A client that asks for one of these gets it back; any
  other request gets `2025-11-25`, as the spec's version negotiation says.
- **2026-07-28 (`server/discover`, stateless):** not implemented. `server/discover` is an
  unknown method and gets -32601. The Python SDK 2.x probes it first and falls back to
  `initialize` on any error (see the transcript).
- **Methods:** `initialize`, `ping`, `tools/list` (one page; a `cursor` gets -32602, since
  the server never issues one), `tools/call`, and the notifications
  `notifications/initialized` (moves the session to `Ready`) and every other
  notification (ignored, never answered).
- **Lifecycle:** before a successful `initialize`, only `ping` is allowed; other known
  methods get -32600 "not initialized". A second `initialize` gets -32600. Once
  `initialize` has been answered, tools work, even before `notifications/initialized`
  (which the client SHOULD send, and the Python client does). A stateless session
  (`Session::stateless()`) skips all of this.
- **JSON-RPC 2.0:**
  - Not JSON → -32700, with id `null`.
  - Invalid message → -32600. That covers a non-object message, `jsonrpc` other than
    `"2.0"`, a non-string `method`, `params` that is neither an object nor an array, and
    an `id` that is `null` or neither a string nor a number.
  - Unknown method → -32601, with the method name as `data`.
  - Bad parameters → -32602.
  - Tool failure → -32603.
  - Batches are answered element by element, in order. An empty batch gets one -32600. A
    batch of only notifications gets nothing back. `initialize` inside a batch is refused.
  - Responses from the client are ignored, since this server sends no requests.
- **Tool errors:**
  - Unknown tool, missing `name`, or `arguments` that is neither an object nor `null` →
    -32602 (protocol errors). Under `Validation::Host` an unknown tool goes to the shell.
  - Arguments that fail the schema → a tool result with `isError: true`, as the
    2025-11-25 spec asks, so that the model can correct itself.
    `server.set_argument_errors(ArgumentErrors::AsInvalidParams)` turns those into -32602,
    with `data.path` naming the field.
  - A tool's own errors: return `ToolResult::error(..)` for `isError: true`, or
    `CallOutcome::Failed(..)` for -32603.

### The JSON Schema subset

Checked when a tool is registered and enforced on every `tools/call` before the tool runs:

| Kind | Keywords |
|---|---|
| Enforced | `type` (one name or a list: `null`, `boolean`, `object`, `array`, `number`, `integer`, `string`), `enum`, `const`, `properties`, `required`, `additionalProperties` (`true`, `false` or a schema), `items` (one schema), `anyOf`, `minLength`, `maxLength`, `minimum`, `maximum`, `minItems`, `maxItems`, `$ref` to `#/$defs/NAME`, `$defs`, and the schemas `true`/`false` |
| Annotation (never rejects) | `title`, `description`, `default`, `examples`, `$schema`, `$comment`, `$id`, `format`, `deprecated`, `readOnly`, `writeOnly` |
| Anything else | registration fails, naming the keyword's JSON Pointer (for example `/properties/a/pattern`) |

The root must say `"type": "object"`. This covers what Pydantic generates for MCP tools:
`Literal` becomes `enum`, `X | None` becomes `anyOf` with `null`, and nested models go
through `$defs`/`$ref`.

Where the subset departs from JSON Schema:

- **`integer`.** A number counts as an integer only if it is written without a fraction
  or exponent and fits in 64 bits, signed or unsigned. So `2.0` and `1e2` are not
  integers here, as coilson reads them.
- **`enum` and `const`.** These compare as coilson does: numbers by their text, so `1`
  and `1.0` differ, and object members in order.
- **Lengths.** `minLength` and `maxLength` count Unicode code points.
- **`minimum` and `maximum`.** These compare as 64-bit integers when both sides are, and
  otherwise as the nearest doubles.
- **`$ref` cycles.** These register, and validation follows them with fuel (32 levels).
  A value that would need more is refused with "nests too deeply", never looped on.

## API

```rattle
// mcp_core (total, no IO)
ServerInfo::new(name, version)                      // .title, .instructions are pub
Server::new(info) -> Server
server.add_tool(tool) -> Result<(), RegisterError>  // duplicate names refused
server.set_argument_errors(ArgumentErrors::AsToolResult | AsInvalidParams)
server.set_validation(Validation::Schema | Validation::Host)   // Host: the shell checks
server.add_empty_list(method, member)               // e.g. ("prompts/list", "prompts")
Tool::new(name, description, schema: Json) -> Result<Tool, RegisterError>
Tool::from_schema_text(name, description, schema: &str) -> Result<Tool, RegisterError>
tool.with_title(&str) / tool.with_annotations(Annotations { read_only, destructive, idempotent, open_world })
tool.with_output_schema(Json)
Session::new() / Session::stateless() / session.phase() / session.protocol_version()

receive(&Server, &mut Session, message: &[u8]) -> Incoming   // { steps: Vec<Step>, batch }
Step::Reply(Json) | Step::Call(ToolCall { id, name, arguments })   // arguments already validated
complete(ToolCall, CallOutcome) -> Json
CallOutcome::Done(ToolResult) | CallOutcome::Failed(String)
ToolResult::text(&str) / ToolResult::error(&str) / ToolResult::structured(Json)
finish(responses: Vec<Json>, batch) -> Option<Vec<u8>>       // None: nothing to send

LineBuffer::new(MAX_LINE).push(&[u8]) -> Vec<Line>          // stdio framing, bounded
http_start(&Server, &mut Session, method, content_type, accept, protocol_version, body) -> HttpStart
http_finish(responses, batch) -> HttpResponse { status, content_type, allow, body }

// mcp_io (IO shell)
trait Tools { #[unconfined] fn call(&mut self, name: &str, arguments: &Json, context: &CallContext) -> CallOutcome; }
serve_stdio(&Server, &mut impl Tools) -> bool
handle_message(&Server, &mut Session, &mut impl Tools, &CallContext, &[u8]) -> Option<Vec<u8>>
handle_http(&Server, &mut Session, &mut impl Tools, &CallContext, method, content_type, accept, protocol_version, body) -> HttpResponse
CallContext::empty().with_header(name, value); context.header(name)   // case-insensitive
```

The core is sans-IO. `receive` decides everything, and a `Step::Call` is a tool call that
has already passed its schema. The shell runs it and hands the outcome to `complete`, so
the core stays total while tools do whatever IO they need.

### HTTP

`mcp_core::http` holds the Streamable HTTP rules, and depends on no HTTP library. Your
server hands over the method, three headers and the body, and sends back the
`HttpResponse`:

| Request | Response |
|---|---|
| POST with requests | 200, `application/json` |
| POST with only notifications or responses | 202, no body |
| Body that is not JSON | 400 with the -32700 error |
| GET, DELETE or any other method | 405 with `Allow: POST` and a -32600 body (no SSE stream is offered) |
| `Content-Type` that is not `application/json` | 415 |
| `Accept` that rules out JSON | 406 |
| `MCP-Protocol-Version` the server doesn't speak | 400 |

Sessions are the host's. Keep a `Session` per `Mcp-Session-Id` (this crate neither
issues nor checks the header), or use `Session::stateless()` per request for a stateless
server, as the Python SDK's `stateless_http=True` does. Pass whatever the tools should see, such as an
authenticated caller's identity, in a `CallContext`.

### Example

`examples/demo/src/main.rt` is a complete stdio server: five tools with enums, defaults,
`anyOf` with `null`, and `$defs`/`$ref`.

```rattle
let mut server = Server::new(ServerInfo::new("demo", "0.1.0"));
server.add_tool(Tool::from_schema_text("echo", "Say it back.",
    r#"{"type":"object","properties":{"text":{"type":"string"}},"required":["text"]}"#)?)?;
serve_stdio(&server, &mut MyTools { .. });
```

## Building

The repository expects a Rattle checkout next to it (`../rattle/rattle`), or an override
in `user.bazelrc`:

```
common --override_module=rattle=/path/to/rattle/rattle
```

```sh
bazel build //...                       # builds and verifies every crate
./bazel-bin/tests/selftest/selftest     # 109 checks, non-zero exit on any failure
python -m venv .venv && .venv/bin/pip install mcp==2.3.0
.venv/bin/python interop/client.py bazel-bin/examples/demo/demo interop/transcript.txt
```

`.bazelrc` adds the registries: `https://rattle-registry-261221.web.app` for coilson, and
the BCR for everything else.

## Tests

`tests/selftest` pairs every refusal with a positive control: the same shape of message,
made valid, has to be accepted, so a server that refused everything would fail. It covers:

- malformed JSON → -32700
- unknown methods → -32601, including `server/discover`
- bad params → -32602
- calls before `initialize` refused, with `ping` allowed
- version negotiation
- batches (mixed, notification-only, empty, with an invalid element, `initialize` inside)
- notifications (never answered)
- UTF-8, escapes, surrogate pairs and an embedded `\n` round-tripping, with the response
  on one line
- `maxLength` counting code points
- schema validation (wrong types, missing and extra properties, enum, minimum, maxItems,
  `$ref` items inside `anyOf`, a `$ref` cycle)
- registration refusals
- stdio line framing (split reads, CRLF, an over-long line)
- every HTTP status above
- 0.2.0: stateless sessions (with a stateful control), host validation, empty listings,
  the member order of `initialize`, `tools/list` and call results, byte for byte

Planted bugs the selftest catches (each exits 1, then reverted): `maxLength` counting
bytes instead of code points fails `control: 200 of them (400 bytes) fit`, and answering
a bad `Accept` with 400 instead of 406 fails `Accept: text/html -> 406`.

`interop/` drives the demo with the official Python SDK, `mcp==2.3.0`. `interop/tee.py`
records the raw JSON-RPC lines in `interop/transcript.txt`.

## License

MIT. See [LICENSE](LICENSE).
