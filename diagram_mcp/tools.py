import base64
import json
from pathlib import Path

from .constants import (
    Default,
    Engine,
    Field,
    Format,
    JsonKey,
    Limit,
    Look,
    MimeType,
    RpcValue,
    Tool,
    ToolDesc,
)
from .diagnostics import Diag
from .engines import Engines


class Schema:
    @staticmethod
    def text(description: str) -> dict:
        return {JsonKey.type: RpcValue.string, JsonKey.description: description}

    @staticmethod
    def choice(values: tuple[str, ...], description: str) -> dict:
        return {JsonKey.type: RpcValue.string, JsonKey.enum: list(values), JsonKey.description: description}

    @staticmethod
    def number(description: str, *, minimum: float | None = None, maximum: float | None = None) -> dict:
        schema: dict = {JsonKey.type: RpcValue.number, JsonKey.description: description}
        if minimum is not None:
            schema["minimum"] = minimum
        if maximum is not None:
            schema["maximum"] = maximum
        return schema

    @staticmethod
    def flag(description: str) -> dict:
        return {JsonKey.type: RpcValue.boolean, JsonKey.description: description}

    @staticmethod
    def scene() -> dict:
        return {
            JsonKey.description: "Excalidraw document, elements array, or {nodes, edges}. A JSON string is also accepted.",
        }

    @staticmethod
    def tool(
        name: str,
        description: str,
        properties: dict,
        required: list[str],
        *,
        annotations: dict | None = None,
    ) -> dict:
        spec = {
            JsonKey.name: name,
            JsonKey.description: description,
            JsonKey.input_schema: {
                JsonKey.type: RpcValue.object,
                JsonKey.properties: properties,
                JsonKey.required: required,
                JsonKey.additional: False,
            },
        }
        if annotations:
            spec[JsonKey.annotations] = annotations
        return spec


class ToolCatalog:
    @staticmethod
    def list() -> list[dict]:
        shared = {
            Field.engine: Schema.choice(Engine.values, "Diagram engine."),
            Field.source: Schema.text("Diagram source. Use this or input_path for Mermaid and PlantUML."),
            Field.input_path: Schema.text("UTF-8 file to read when source or scene is omitted."),
            Field.theme: Schema.text(
                "Theme name. Mermaid: default, base, dark, forest, neutral. "
                "PlantUML: built-in theme such as plain, cerulean, sketchy."
            ),
            Field.background: Schema.text("CSS background color for Mermaid or Excalidraw. Default white."),
            Field.look: Schema.choice(Look.values, "Mermaid look style (classic or handDrawn)."),
            Field.html_labels: Schema.flag("Mermaid htmlLabels toggle. Set false for portable pure-SVG labels."),
            Field.scene: Schema.scene(),
        }
        compile_props = dict(shared)
        render_props = dict(shared)
        render_props[Field.format] = Schema.choice(Format.values, "Output format. Default svg.")
        render_props[Field.output_path] = Schema.text(
            "File to write. Default is under .diagram_mcp/output or DIAGRAM_MCP_HOME."
        )
        render_props[Field.scale] = Schema.number(
            "PNG scale factor (1 to 4). Default 1; use 2 for crisp HiDPI PNGs.",
            minimum=Limit.min_scale,
            maximum=Limit.max_scale,
        )
        render_props[Field.inline] = Schema.flag(
            "When true, include rendered PNG as MCP image content or SVG as text content for direct inspection."
        )

        readonly = {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
        writer = {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
        return [
            Schema.tool(Tool.compile, ToolDesc.compile, compile_props, [Field.engine], annotations=readonly),
            Schema.tool(Tool.render, ToolDesc.render, render_props, [Field.engine], annotations=writer),
            Schema.tool(Tool.status, ToolDesc.status, {}, [], annotations=readonly),
        ]


class Present:
    @staticmethod
    def of(payload: dict, *, inline: bool = False) -> dict:
        summary = Present.summary(payload)
        text = summary + "\n" + json.dumps(payload, ensure_ascii=False, indent=2)
        content: list[dict] = [{JsonKey.type: RpcValue.text, JsonKey.text: text}]
        if inline and payload.get(Field.ok) and payload.get(Field.output_path):
            Present._append_inline(content, payload)
        return {
            JsonKey.content: content,
            JsonKey.structured: payload,
            JsonKey.is_error: not bool(payload.get(Field.ok)),
        }

    @staticmethod
    def _append_inline(content: list[dict], payload: dict) -> None:
        path = Path(str(payload[Field.output_path]))
        if not path.is_file():
            return
        fmt = str(payload.get(Field.format) or "").lower()
        size = path.stat().st_size
        if fmt == Format.png and size <= Default.inline_png_max_bytes:
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            content.append({
                JsonKey.type: RpcValue.image,
                JsonKey.data: encoded,
                JsonKey.mime_type: MimeType.png,
            })
        elif fmt == Format.svg and size <= Default.inline_svg_max_bytes:
            content.append({
                JsonKey.type: RpcValue.text,
                JsonKey.text: path.read_text(encoding="utf-8", errors="replace"),
            })

    @staticmethod
    def summary(payload: dict) -> str:
        engine = str(payload.get(Field.engine) or "diagram")
        if payload.get(Field.ok):
            path = payload.get(Field.output_path)
            if path:
                return f"{engine} rendered {path}"
            return f"{engine} ok"
        message = str(payload.get(Field.message) or "render failed").splitlines()[0]
        line = payload.get(Field.line)
        if line:
            return f"{engine} error on line {line}: {message}"
        return f"{engine} error: {message}"


class ToolService:
    def call(self, name: str, args: dict | None) -> dict:
        args = args or {}
        if not isinstance(args, dict):
            payload = Diag.fail("diagram", "", "arguments must be an object", repairable=True)
            return Present.of(payload)
        inline = False
        try:
            if name == Tool.compile:
                payload = Engines.compile(args)
            elif name == Tool.render:
                inline = bool(args.get(Field.inline)) if isinstance(args.get(Field.inline), bool) else False
                payload = Engines.render(args)
            elif name == Tool.status:
                payload = Engines.status()
            else:
                payload = Diag.fail("diagram", "", f"unknown tool {name}", repairable=False)
        except ValueError as exc:
            payload = Diag.fail(str(args.get(Field.engine) or "diagram"), "", str(exc), repairable=True)
        except json.JSONDecodeError as exc:
            payload = Diag.fail(Engine.excalidraw, "", f"scene is not valid JSON: {exc}", repairable=True)
        except OSError as exc:
            payload = Diag.fail(str(args.get(Field.engine) or "diagram"), "", str(exc), repairable=False)
        except Exception as exc:
            payload = Diag.fail(
                str(args.get(Field.engine) or "diagram"),
                "",
                str(exc),
                repairable=False,
                hint="The renderer failed before it could check the diagram. Read the message and retry after the environment is fixed.",
            )
        return Present.of(payload, inline=inline)
