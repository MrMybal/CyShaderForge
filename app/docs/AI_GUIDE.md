# CyShaderForge agent guide

CyShaderForge indexes HLSL functions, validates shader experiments on qualified
D3D12/Vulkan targets, and captures, audits and replays Unreal workloads. Use real
schemas and preserve validation evidence. GPU compilation and execution use the
application's workers; Code Mode itself runs inside the application.

Start with `cy_tools_search({view:"categories"})`. Follow `nextCursor` with the
same filters. Search a category, for example
`cy_tools_search({category:"functions",query:"scan"})`, then load only the needed
schema with `cy_tools_describe({name:"functions.scan"})`.

Call `cy_tools_call({name:"functions.scan",arguments:{sources:["ABSOLUTE_PATH"]}})`.
Names use a dot after the category: `functions.scan`, `functions.query`,
`desktop.state`, `desktop.run`, `unreal.workloads`, `workspace.context` and
`shader.compile`. All asynchronous aliases are in `jobs.submit.OPERATION_ID`;
job controls include `jobs.get_job`, `jobs.cancel_job` and `jobs.export_job`.
Task controls include `tasks.begin_task`, `tasks.finish_task` and
`tasks.keep_task_alive`. Original underscore names remain usable by the app CLI
and the explicitly selected legacy MCP catalogue.

Use `desktop.state` and `desktop.read` before changing an open window. Use the
returned revision for draft edits and saves. `desktop.run` displays its job in
the window. A write requires the identity's permissions and, in chat, changes
enabled for that message. Remote Unreal tools use the `editor` category in
discovery mode. Discover their real schemas before invoking them.

For large command results add `grep:{text:"error",ignore_case:true,limit:20,
context_lines:1}` to `cy_tools_call`. The command runs once. Keep `resource.uri`;
continue through `cy_resources_grep` with that URI, the same search options and
`cursor:nextCursor` until `complete:true`. A retained handle is private and
temporary. Never repeat a mutation to recover an expired handle or a failed
filter; `ResultFilterFailed` means the operation has already completed.

If `cy_tools_execute` is exposed, its `code` is an async JavaScript function body:

```js
const scan = await tools.call('functions.scan', {sources: input.sources});
const found = await tools.call('functions.query', {query: input.query});
return {count: scan.report.function_definitions, groups: found.groups};
```

Return only useful final fields. `tools.search`, `tools.describe`,
`resources.read` and `resources.grep` are also available. Tools retain application
permissions, validation and cancellation. The VM has no Node.js, shell, `require`,
filesystem or network API. A script failure does not roll back completed tools.
Without Code Mode, use separate `cy_tools_call` requests.

When enabled, `cy_tools_search({view:"documentation"})` discovers the AI guide,
the CyDoc reader and complete English/French text manuals. `readable:true`
identifies explicitly registered resources: read them with `cy_resources_read`.
Other links require a client with the corresponding reader. Discovery never
downloads a document. Large resources use manifests with `firstUri`/`nextUri`.

Poll asynchronous jobs to a terminal state, inspect the output, and export any
evidence you want to keep before finishing a temporary task. Respect resource
owners and use absolute paths. Validation on one GPU/driver/device does not
qualify a different platform. Desktop distribution is Windows x64; Android ARM64
is a remote Vulkan target. The gateway can also be built/tested on Linux.
