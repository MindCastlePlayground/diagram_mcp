import base64
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from diagram_mcp.cache import CACHE, OutputCleaner
from diagram_mcp.constants import Env, Field, Tool
from diagram_mcp.diagnostics import Caret, Excerpt, LinePick
from diagram_mcp.rpc import McpServer
from diagram_mcp.tools import ToolCatalog, ToolService


PUML_OK = "@startuml\nAlice -> Bob: hello\n@enduml\n"
PUML_BAD = "@startuml\nAlice -> Bob: ok\nthis is garbage $$$\n@enduml\n"
PUML_CLASS = "@startuml\nclass A\nclass B\nA --> B\n@enduml\n"
MERMAID_OK = "flowchart LR\n  A[Start] --> B[End]\n"
MERMAID_BAD = "flowchart LR\n  A[Start] --> B[End]\n  this is garbage $$$\n"
SCENE = {
    "nodes": [
        {"id": "a", "label": "Cast", "shape": "rectangle"},
        {"id": "b", "label": "Draw", "shape": "ellipse"},
    ],
    "edges": [{"from": "a", "to": "b", "label": "next"}],
}


class DiagTests(unittest.TestCase):
    def test_line_excerpt_and_caret(self):
        self.assertEqual(LinePick.choose("Parse error on line 4:\nfoo", None), 4)
        self.assertEqual(LinePick.choose("Error line 3 in file: x.puml", None), 3)
        self.assertEqual(LinePick.choose("no digits", 0, 2), 3)
        message = "oops\n----^\n"
        self.assertEqual(Caret.column(message), 5)
        source = "one\ntwo\nthree\nfour"
        excerpt = Excerpt.build(source, 3)
        self.assertIn("> 3: three", excerpt)
        self.assertIn("  2: two", excerpt)


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.service = ToolService()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def out(self, name: str) -> str:
        return str(Path(self.tmp.name) / name)

    def call(self, name: str, args: dict) -> dict:
        result = self.service.call(name, args)
        self.assertIn("content", result)
        return result

    def body(self, result: dict) -> dict:
        return result["structuredContent"]

    def test_status_sees_local_engines(self):
        data = self.body(self.call(Tool.status, {}))
        self.assertTrue(data[Field.ok])
        self.assertFalse(result_is_error(self.call(Tool.status, {})))
        self.assertTrue(data["engines"]["plantuml"]["java"])
        self.assertTrue(data["engines"]["plantuml"]["jar"])
        self.assertTrue(data["engines"]["mermaid"]["bundle"])
        self.assertTrue(data["engines"]["mermaid"]["chromium"])
        self.assertTrue(data["engines"]["excalidraw"]["chromium"])
        self.assertIn("cache", data)

    def test_plantuml_svg_png_and_class(self):
        svg = self.body(self.call(Tool.render, {
            Field.engine: "plantuml",
            Field.format: "svg",
            Field.source: PUML_OK,
            Field.output_path: self.out("ok.svg"),
        }))
        self.assertTrue(svg[Field.ok])
        text = Path(svg[Field.output_path]).read_text(encoding="utf-8")
        self.assertIn("<svg", text)
        self.assertNotIn("Syntax Error", text)
        png = self.body(self.call(Tool.render, {
            Field.engine: "plantuml",
            Field.format: "png",
            Field.source: PUML_OK,
            Field.output_path: self.out("ok.png"),
        }))
        self.assertGreater(png[Field.bytes], 100)
        drawn = self.body(self.call(Tool.render, {
            Field.engine: "plantuml",
            Field.format: "svg",
            Field.source: PUML_CLASS,
            Field.output_path: self.out("class.svg"),
        }))
        self.assertTrue(drawn[Field.ok], drawn)

    def test_plantuml_syntax_error_is_repairable(self):
        result = self.call(Tool.render, {
            Field.engine: "plantuml",
            Field.format: "svg",
            Field.source: PUML_BAD,
            Field.output_path: self.out("bad.svg"),
        })
        self.assertTrue(result["isError"])
        data = self.body(result)
        self.assertFalse(data[Field.ok])
        self.assertTrue(data[Field.repairable])
        self.assertEqual(data[Field.line], 3)
        self.assertIn("garbage", data[Field.excerpt])
        self.assertIn("line 3", data[Field.hint])
        self.assertIn("plantuml error on line 3", result["content"][0]["text"].splitlines()[0].lower())
        self.assertFalse(Path(self.out("bad.svg")).exists())

    def test_plantuml_compile_rejects_garbage(self):
        data = self.body(self.call(Tool.compile, {Field.engine: "plantuml", Field.source: PUML_BAD}))
        self.assertEqual(data[Field.line], 3)
        self.assertTrue(data[Field.repairable])

    def test_excalidraw_svg_and_png(self):
        svg = self.body(self.call(Tool.render, {
            Field.engine: "excalidraw",
            Field.format: "svg",
            Field.scene: SCENE,
            Field.output_path: self.out("draw.svg"),
        }))
        self.assertTrue(svg[Field.ok], svg)
        text = Path(svg[Field.output_path]).read_text(encoding="utf-8")
        self.assertIn("<svg", text)
        self.assertIn("Cast", text)
        self.assertIn("Draw", text)
        png = self.body(self.call(Tool.render, {
            Field.engine: "excalidraw",
            Field.format: "png",
            Field.scene: json.dumps(SCENE),
            Field.output_path: self.out("draw.png"),
        }))
        self.assertTrue(png[Field.ok], png)
        self.assertGreater(png[Field.bytes], 100)

    def test_excalidraw_elements_and_bad_scene(self):
        elements = [
            {"type": "rectangle", "x": 10, "y": 10, "width": 80, "height": 40, "label": "Box"},
            {"type": "arrow", "x": 90, "y": 30, "points": [[0, 0], [40, 0]]},
        ]
        data = self.body(self.call(Tool.compile, {Field.engine: "excalidraw", Field.scene: elements}))
        self.assertTrue(data[Field.ok])
        self.assertEqual(data["elements"], 2)
        bad = self.body(self.call(Tool.render, {Field.engine: "excalidraw", Field.scene: {"nope": 1}}))
        self.assertFalse(bad[Field.ok])
        self.assertTrue(bad[Field.repairable])

    def test_mermaid_good_and_bad(self):
        good = self.body(self.call(Tool.render, {
            Field.engine: "mermaid",
            Field.format: "svg",
            Field.source: MERMAID_OK,
            Field.output_path: self.out("m.svg"),
        }))
        self.assertTrue(good[Field.ok], good)
        text = Path(good[Field.output_path]).read_text(encoding="utf-8")
        self.assertIn("<svg", text)
        self.assertIn("Start", text)
        png = self.body(self.call(Tool.render, {
            Field.engine: "mermaid",
            Field.format: "png",
            Field.source: MERMAID_OK,
            Field.output_path: self.out("m.png"),
        }))
        self.assertTrue(png[Field.ok], png)
        self.assertGreater(png[Field.bytes], 100)
        result = self.call(Tool.render, {
            Field.engine: "mermaid",
            Field.source: MERMAID_BAD,
            Field.output_path: self.out("mbad.svg"),
        })
        self.assertTrue(result["isError"])
        data = self.body(result)
        self.assertTrue(data[Field.repairable])
        self.assertEqual(data[Field.line], 3)
        self.assertIn("garbage", data[Field.excerpt])
        self.assertIn("line 3", data[Field.hint])
        self.assertFalse(Path(self.out("mbad.svg")).exists())

    def test_mermaid_png_sizes_to_diagram_bounds(self):
        small_path = self.out("m_small.png")
        small = self.body(self.call(Tool.render, {
            Field.engine: "mermaid",
            Field.format: "png",
            Field.source: MERMAID_OK,
            Field.output_path: small_path,
        }))
        self.assertTrue(small[Field.ok], small)
        small_w, small_h = png_size(small_path)
        self.assertLess(small_w, 600)
        self.assertGreater(small_h, 40)

        wide_src = "flowchart LR\n  " + " --> ".join(
            f"N{i}[Node Number {i} With Longer Text]" for i in range(12)
        ) + "\n"
        wide_path = self.out("m_wide.png")
        wide = self.body(self.call(Tool.render, {
            Field.engine: "mermaid",
            Field.format: "png",
            Field.source: wide_src,
            Field.output_path: wide_path,
        }))
        self.assertTrue(wide[Field.ok], wide)
        wide_w, wide_h = png_size(wide_path)
        self.assertGreater(wide_w, 1800)
        self.assertGreater(wide_h, 60)

        tall_src = "flowchart TD\n  " + " --> ".join(
            f"N{i}[Step {i} Processing]" for i in range(18)
        ) + "\n"
        tall_path = self.out("m_tall.png")
        tall = self.body(self.call(Tool.render, {
            Field.engine: "mermaid",
            Field.format: "png",
            Field.source: tall_src,
            Field.output_path: tall_path,
        }))
        self.assertTrue(tall[Field.ok], tall)
        tall_w, tall_h = png_size(tall_path)
        self.assertLess(tall_w, 600)
        self.assertGreater(tall_h, 1200)

    def test_excalidraw_bounds_include_text_and_default_shapes(self):
        elements = [
            {"type": "text", "x": 100, "y": 50, "text": "A very long title extending beyond x=100"},
            {"type": "rectangle", "x": 50, "y": 100, "label": "Default Size Box"},
        ]
        png_path = self.out("ex_bounds.png")
        res = self.body(self.call(Tool.render, {
            Field.engine: "excalidraw",
            Field.format: "png",
            Field.scene: elements,
            Field.output_path: png_path,
        }))
        self.assertTrue(res[Field.ok], res)
        w, h = png_size(png_path)
        self.assertGreater(w, 300)
        self.assertGreater(h, 150)

    def test_plantuml_tall_png_exceeds_default_4096_limit(self):
        puml_tall = "@startuml\n" + "\n".join(
            f"Alice -> Bob: message number {i}" for i in range(160)
        ) + "\n@enduml\n"
        png_path = self.out("puml_tall.png")
        res = self.body(self.call(Tool.render, {
            Field.engine: "plantuml",
            Field.format: "png",
            Field.source: puml_tall,
            Field.output_path: png_path,
        }))
        self.assertTrue(res[Field.ok], res)
        _, h = png_size(png_path)
        self.assertGreater(h, 4096)

    def test_hidpi_scale_for_all_engines(self):
        m1 = self.out("m1.png")
        m2 = self.out("m2.png")
        r1 = self.body(self.call(Tool.render, {
            Field.engine: "mermaid", Field.format: "png", Field.source: MERMAID_OK,
            Field.output_path: m1, Field.scale: 1,
        }))
        r2 = self.body(self.call(Tool.render, {
            Field.engine: "mermaid", Field.format: "png", Field.source: MERMAID_OK,
            Field.output_path: m2, Field.scale: 2,
        }))
        self.assertTrue(r1[Field.ok] and r2[Field.ok])
        w1, h1 = png_size(m1)
        w2, h2 = png_size(m2)
        self.assertGreaterEqual(w2, int(w1 * 1.8))
        self.assertGreaterEqual(h2, int(h1 * 1.8))

        e1 = self.out("e1.png")
        e2 = self.out("e2.png")
        self.assertTrue(self.body(self.call(Tool.render, {
            Field.engine: "excalidraw", Field.format: "png", Field.scene: SCENE,
            Field.output_path: e1, Field.scale: 1,
        }))[Field.ok])
        self.assertTrue(self.body(self.call(Tool.render, {
            Field.engine: "excalidraw", Field.format: "png", Field.scene: SCENE,
            Field.output_path: e2, Field.scale: 2,
        }))[Field.ok])
        ew1, eh1 = png_size(e1)
        ew2, eh2 = png_size(e2)
        self.assertGreaterEqual(ew2, int(ew1 * 1.8))
        self.assertGreaterEqual(eh2, int(eh1 * 1.8))

        p1 = self.out("p1.png")
        p2 = self.out("p2.png")
        self.assertTrue(self.body(self.call(Tool.render, {
            Field.engine: "plantuml", Field.format: "png", Field.source: PUML_OK,
            Field.output_path: p1, Field.scale: 1,
        }))[Field.ok])
        self.assertTrue(self.body(self.call(Tool.render, {
            Field.engine: "plantuml", Field.format: "png", Field.source: PUML_OK,
            Field.output_path: p2, Field.scale: 2,
        }))[Field.ok])
        pw1, ph1 = png_size(p1)
        pw2, ph2 = png_size(p2)
        self.assertGreater(pw2, pw1)
        self.assertGreater(ph2, ph1)

        bad_scale = self.body(self.call(Tool.render, {
            Field.engine: "mermaid", Field.format: "png", Field.source: MERMAID_OK,
            Field.output_path: self.out("bad_scale.png"), Field.scale: 10,
        }))
        self.assertFalse(bad_scale[Field.ok])
        self.assertTrue(bad_scale[Field.repairable])

    def test_inline_png_and_svg_content(self):
        png_res = self.call(Tool.render, {
            Field.engine: "excalidraw",
            Field.format: "png",
            Field.scene: SCENE,
            Field.output_path: self.out("inline.png"),
            Field.inline: True,
        })
        self.assertFalse(png_res["isError"])
        self.assertEqual(len(png_res["content"]), 2)
        img_block = png_res["content"][1]
        self.assertEqual(img_block["type"], "image")
        self.assertEqual(img_block["mimeType"], "image/png")
        raw = base64.b64decode(img_block["data"])
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))

        svg_res = self.call(Tool.render, {
            Field.engine: "excalidraw",
            Field.format: "svg",
            Field.scene: SCENE,
            Field.output_path: self.out("inline.svg"),
            Field.inline: True,
        })
        self.assertEqual(len(svg_res["content"]), 2)
        self.assertEqual(svg_res["content"][1]["type"], "text")
        self.assertIn("<svg", svg_res["content"][1]["text"])

    def test_mermaid_look_and_html_labels(self):
        svg_path = self.out("mermaid_pure.svg")
        res = self.body(self.call(Tool.render, {
            Field.engine: "mermaid",
            Field.format: "svg",
            Field.source: MERMAID_OK,
            Field.look: "handDrawn",
            Field.html_labels: False,
            Field.output_path: svg_path,
        }))
        self.assertTrue(res[Field.ok], res)
        svg = Path(svg_path).read_text(encoding="utf-8")
        self.assertIn("<svg", svg)
        self.assertNotIn("<foreignObject", svg)

    def test_plantuml_theme_and_png_syntax_error(self):
        themed = self.body(self.call(Tool.render, {
            Field.engine: "plantuml",
            Field.format: "svg",
            Field.source: PUML_OK,
            Field.theme: "plain",
            Field.output_path: self.out("themed.svg"),
        }))
        self.assertTrue(themed[Field.ok], themed)

        bad_png_path = self.out("bad_puml.png")
        bad_png = self.call(Tool.render, {
            Field.engine: "plantuml",
            Field.format: "png",
            Field.source: PUML_BAD,
            Field.output_path: bad_png_path,
        })
        self.assertTrue(bad_png["isError"])
        data = self.body(bad_png)
        self.assertFalse(data[Field.ok])
        self.assertEqual(data[Field.line], 3)
        self.assertTrue(data[Field.repairable])
        self.assertFalse(Path(bad_png_path).exists())

        bad_theme = self.body(self.call(Tool.render, {
            Field.engine: "plantuml",
            Field.source: PUML_OK,
            Field.theme: "../invalid",
        }))
        self.assertFalse(bad_theme[Field.ok])
        self.assertTrue(bad_theme[Field.repairable])

    def test_excalidraw_multiline_styles_and_container_text(self):
        doc = {
            "type": "excalidraw",
            "appState": {"viewBackgroundColor": "#f7f9fc"},
            "elements": [
                {
                    "id": "box1",
                    "type": "rectangle",
                    "x": 20,
                    "y": 20,
                    "width": 160,
                    "height": 80,
                    "strokeStyle": "dashed",
                    "roundness": {"type": 3},
                    "opacity": 80,
                    "angle": 0.1,
                },
                {
                    "id": "txt1",
                    "type": "text",
                    "x": 0,
                    "y": 0,
                    "containerId": "box1",
                    "text": "Line 1\nLine 2",
                },
            ],
        }
        out = self.out("ex_rich.svg")
        res = self.body(self.call(Tool.render, {
            Field.engine: "excalidraw",
            Field.format: "svg",
            Field.scene: doc,
            Field.output_path: out,
        }))
        self.assertTrue(res[Field.ok], res)
        svg = Path(out).read_text(encoding="utf-8")
        self.assertIn("<tspan", svg)
        self.assertIn("Line 1", svg)
        self.assertIn("Line 2", svg)
        self.assertIn("#f7f9fc", svg)
        self.assertIn("rotate(", svg)
        self.assertIn('opacity="0.8"', svg)

    def test_cache_hit_and_no_orphan_dir_on_bad_input(self):
        CACHE.clear()
        p1 = self.out("cache1.svg")
        p2 = self.out("cache2.svg")
        r1 = self.body(self.call(Tool.render, {
            Field.engine: "excalidraw", Field.format: "svg", Field.scene: SCENE, Field.output_path: p1,
        }))
        r2 = self.body(self.call(Tool.render, {
            Field.engine: "excalidraw", Field.format: "svg", Field.scene: SCENE, Field.output_path: p2,
        }))
        self.assertTrue(r1[Field.ok] and r2[Field.ok])
        self.assertFalse(r1.get(Field.cached, False))
        self.assertTrue(r2.get(Field.cached, False))
        self.assertEqual(Path(p1).read_bytes(), Path(p2).read_bytes())

        orphan_dir = Path(self.tmp.name) / "should_not_exist"
        bad = self.body(self.call(Tool.render, {
            Field.engine: "mermaid",
            Field.output_path: str(orphan_dir / "x.svg"),
        }))
        self.assertFalse(bad[Field.ok])
        self.assertFalse(orphan_dir.exists())

    def test_output_cleaner_prunes_oldest_files(self):
        folder = Path(self.tmp.name) / "prune_dir"
        folder.mkdir()
        for i in range(5):
            f = folder / f"f{i}.svg"
            f.write_text("x", encoding="utf-8")
            os.utime(f, (1000 + i, 1000 + i))
        old_env = os.environ.get(Env.max_output_files)
        os.environ[Env.max_output_files] = "3"
        try:
            removed = OutputCleaner.prune(folder)
            self.assertEqual(removed, 2)
            remaining = sorted(p.name for p in folder.iterdir())
            self.assertEqual(remaining, ["f2.svg", "f3.svg", "f4.svg"])
        finally:
            if old_env is None:
                os.environ.pop(Env.max_output_files, None)
            else:
                os.environ[Env.max_output_files] = old_env

    def test_rpc_notifications_and_tool_annotations(self):
        server = McpServer()
        self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}}))
        self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "custom/notify"}))
        tools = {item["name"]: item for item in ToolCatalog.list()}
        self.assertTrue(tools[Tool.compile]["annotations"]["readOnlyHint"])
        self.assertTrue(tools[Tool.status]["annotations"]["readOnlyHint"])
        self.assertFalse(tools[Tool.render]["annotations"]["readOnlyHint"])


class StdioTests(unittest.TestCase):
    def test_protocol_reports_plantuml_error(self):
        env = os.environ.copy()
        proc = subprocess.Popen(
            [sys.executable, "-m", "diagram_mcp"],
            cwd=str(ROOT),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            def send(payload, expect=True):
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write(json.dumps(payload) + "\n")
                proc.stdin.flush()
                if not expect:
                    return None
                line = proc.stdout.readline()
                self.assertTrue(line, "stdio returned no response")
                return json.loads(line)

            init = send({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}},
            })
            self.assertEqual(init["result"]["serverInfo"]["name"], "diagram-mcp")
            send({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect=False)
            listed = send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            names = [item["name"] for item in listed["result"]["tools"]]
            self.assertEqual(names, ["diagram_compile", "diagram_render", "diagram_status"])
            called = send({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "diagram_render",
                    "arguments": {"engine": "plantuml", "format": "svg", "source": PUML_BAD},
                },
            })
            self.assertTrue(called["result"]["isError"])
            structured = called["result"]["structuredContent"]
            self.assertEqual(structured["line"], 3)
            self.assertTrue(structured["repairable"])
        finally:
            if proc.stdin:
                proc.stdin.close()
            proc.kill()
            proc.wait(timeout=5)
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()


def result_is_error(result: dict) -> bool:
    return bool(result["isError"])


def png_size(path: str) -> tuple[int, int]:
    data = Path(path).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


if __name__ == "__main__":
    unittest.main()
