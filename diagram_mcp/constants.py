class Meta:
    name = "diagram-mcp"
    version = "1.1.0"
    protocol = "2025-06-18"


class JsonKey:
    jsonrpc = "jsonrpc"
    id = "id"
    method = "method"
    params = "params"
    result = "result"
    error = "error"
    code = "code"
    message = "message"
    protocol_version = "protocolVersion"
    capabilities = "capabilities"
    server_info = "serverInfo"
    name = "name"
    version = "version"
    tools = "tools"
    list_changed = "listChanged"
    arguments = "arguments"
    content = "content"
    type = "type"
    text = "text"
    data = "data"
    mime_type = "mimeType"
    is_error = "isError"
    structured = "structuredContent"
    input_schema = "inputSchema"
    annotations = "annotations"
    description = "description"
    properties = "properties"
    required = "required"
    additional = "additionalProperties"
    enum = "enum"
    items = "items"


class RpcMethod:
    initialize = "initialize"
    initialized = "notifications/initialized"
    ping = "ping"
    tools_list = "tools/list"
    tools_call = "tools/call"


class RpcValue:
    version = "2.0"
    object = "object"
    string = "string"
    number = "number"
    boolean = "boolean"
    text = "text"
    image = "image"


class MimeType:
    png = "image/png"


class RpcError:
    parse = -32700
    invalid_request = -32600
    method_not_found = -32601
    invalid_params = -32602
    internal = -32603


class Engine:
    mermaid = "mermaid"
    plantuml = "plantuml"
    excalidraw = "excalidraw"
    values = (mermaid, plantuml, excalidraw)


class Format:
    svg = "svg"
    png = "png"
    values = (svg, png)
    default = svg


class Tool:
    compile = "diagram_compile"
    render = "diagram_render"
    status = "diagram_status"


class ToolDesc:
    compile = (
        "Check Mermaid, PlantUML, or Excalidraw input. "
        "Syntax failures return repairable=true with line, excerpt, and hint so the source can be fixed."
    )
    render = (
        "Render Mermaid, PlantUML, or Excalidraw to SVG or PNG. "
        "Mermaid and PlantUML errors include the failing line and a hint. "
        "Excalidraw accepts a scene, an elements array, or {nodes, edges}. "
        "Set inline=true to also return PNG image content or SVG text directly for visual inspection."
    )
    status = "Report whether Java, the PlantUML jar, Graphviz, Node, Mermaid, roughjs, and Playwright Chromium are available."


class Field:
    engine = "engine"
    source = "source"
    input_path = "input_path"
    scene = "scene"
    format = "format"
    output_path = "output_path"
    theme = "theme"
    background = "background"
    scale = "scale"
    look = "look"
    html_labels = "html_labels"
    inline = "inline"
    ok = "ok"
    repairable = "repairable"
    line = "line"
    column = "column"
    excerpt = "excerpt"
    diagnostics = "diagnostics"
    hint = "hint"
    message = "message"
    bytes = "bytes"
    warnings = "warnings"
    diagram_type = "diagram_type"
    elements = "elements"
    cached = "cached"


class Theme:
    values = ("default", "base", "dark", "forest", "neutral")
    default = "default"


class Look:
    values = ("classic", "handDrawn")
    default = "classic"


class Default:
    background = "white"
    timeout = 90
    plantuml_limit_size = 16384
    scale = 1.0
    cache_size = 64
    max_output_files = 200
    inline_png_max_bytes = 5_000_000
    inline_svg_max_bytes = 256_000


class Limit:
    source = 1_000_000
    excerpt = 2
    min_scale = 1.0
    max_scale = 4.0


class Env:
    home = "DIAGRAM_MCP_HOME"
    timeout = "DIAGRAM_MCP_TIMEOUT"
    plantuml_limit_size = "PLANTUML_LIMIT_SIZE"
    plantuml_security_profile = "DIAGRAM_MCP_PLANTUML_SECURITY_PROFILE"
    scale = "DIAGRAM_MCP_SCALE"
    cache_size = "DIAGRAM_MCP_CACHE_SIZE"
    max_output_files = "DIAGRAM_MCP_MAX_OUTPUT_FILES"
    browser_idle_ms = "DIAGRAM_MCP_BROWSER_IDLE_MS"


class PathName:
    script = "render.js"
    vendor = "vendor"
    jar = "plantuml.jar"
    bundle = ("node_modules", "mermaid", "dist", "mermaid.min.js")
    state = ".diagram_mcp"
    output = "output"
    node = "node"
    java = "java"
    dot = "dot"


class Jar:
    version = "1.2026.9"
    url = "https://github.com/plantuml/plantuml/releases/download/v1.2026.9/plantuml-1.2026.9.jar"
    sha256 = "aa4a1d06f8911c4b842beff4828dd955be431692b631a312d04c0e9fab9581de"


class Marker:
    syntax = "Syntax Error"
    plant_error = "Error line"
    plant_some = "Some diagram description contains errors"
    not_diagram = "not a diagram"


class Msg:
    invalid_json = "invalid json"
    invalid_request = "invalid request"
    stdio_closed = "stdio closed"
    need_source = "source or input_path is required"
    need_scene = "scene or input_path is required for excalidraw"
    bad_engine = "engine must be mermaid, plantuml, or excalidraw"
    bad_format = "format must be svg or png"
    bad_theme = "theme must be default, base, dark, forest, or neutral"
    bad_plantuml_theme = "PlantUML theme may only contain letters, digits, hyphens, and underscores"
    bad_scale = "scale must be a number between 1 and 4"
    bad_look = "look must be classic or handDrawn"
    source_large = "source exceeds 1000000 characters"
    empty_renderer = "renderer returned no JSON"
    java_missing = "java is not installed"
    jar_missing = "PlantUML jar is missing; run setup.sh"
    node_missing = "node is not installed"
    bundle_missing = "mermaid bundle is missing; run npm install"
    timeout = "renderer timed out"
