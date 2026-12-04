import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

from .cache import CACHE, OutputCleaner
from .constants import (
    Default,
    Engine,
    Env,
    Field,
    Format,
    Jar,
    Limit,
    Look,
    Marker,
    Msg,
    PathName,
    Theme,
)
from .diagnostics import Diag, Notes
from .workers import WORKERS

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
PLANTUML_THEME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class Paths:
    @staticmethod
    def root() -> Path:
        return Path(__file__).resolve().parent.parent

    @staticmethod
    def script() -> Path:
        return Paths.root() / PathName.script

    @staticmethod
    def jar() -> Path:
        return Paths.root() / PathName.vendor / PathName.jar

    @staticmethod
    def bundle() -> Path:
        return Paths.root().joinpath(*PathName.bundle)

    @staticmethod
    def timeout() -> int:
        raw = os.environ.get(Env.timeout, "")
        if raw.isdigit() and int(raw) > 0:
            return int(raw)
        return Default.timeout

    @staticmethod
    def default_output_dir() -> Path:
        base = os.environ.get(Env.home)
        folder = Path(base).expanduser() if base else Path.cwd() / PathName.state
        return folder / PathName.output

    @staticmethod
    def output(engine: str, fmt: str, requested: str | None) -> tuple[Path, bool]:
        if requested:
            path = Path(requested).expanduser().resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            return path, False
        folder = Paths.default_output_dir()
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return folder / f"{engine}-{stamp}-{uuid.uuid4().hex[:8]}.{fmt}", True


class Args:
    @staticmethod
    def engine(args: dict, allowed: tuple[str, ...]) -> str:
        engine = str(args.get(Field.engine, "")).strip().lower()
        if engine not in allowed:
            raise ValueError(Msg.bad_engine)
        return engine

    @staticmethod
    def fmt(args: dict) -> str:
        fmt = str(args.get(Field.format, Format.default)).strip().lower()
        if fmt not in Format.values:
            raise ValueError(Msg.bad_format)
        return fmt

    @staticmethod
    def theme(args: dict, engine: str = Engine.mermaid) -> str | None:
        raw = args.get(Field.theme)
        if engine == Engine.mermaid:
            theme = str(raw if raw is not None else Theme.default).strip().lower() or Theme.default
            if theme not in Theme.values:
                raise ValueError(Msg.bad_theme)
            return theme
        if raw is None or str(raw).strip() == "":
            return None
        theme = str(raw).strip()
        if not PLANTUML_THEME_RE.match(theme):
            raise ValueError(Msg.bad_plantuml_theme)
        return theme

    @staticmethod
    def scale(args: dict) -> float:
        raw = args.get(Field.scale)
        if raw is None or raw == "":
            env_raw = os.environ.get(Env.scale, "").strip()
            if not env_raw:
                return Default.scale
            raw = env_raw
        if isinstance(raw, bool):
            raise ValueError(Msg.bad_scale)
        try:
            value = float(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(Msg.bad_scale) from exc
        if not (Limit.min_scale <= value <= Limit.max_scale):
            raise ValueError(Msg.bad_scale)
        return value

    @staticmethod
    def look(args: dict) -> str:
        raw = args.get(Field.look)
        if raw is None or str(raw).strip() == "":
            return Look.default
        value = str(raw).strip()
        if value not in Look.values:
            raise ValueError(Msg.bad_look)
        return value

    @staticmethod
    def html_labels(args: dict) -> bool | None:
        raw = args.get(Field.html_labels)
        if raw is None:
            return None
        if isinstance(raw, bool):
            return raw
        raise ValueError("html_labels must be a boolean")

    @staticmethod
    def inline(args: dict) -> bool:
        raw = args.get(Field.inline)
        if raw is None:
            return False
        if isinstance(raw, bool):
            return raw
        raise ValueError("inline must be a boolean")

    @staticmethod
    def source(args: dict) -> str:
        text = args.get(Field.source)
        if text is None or text == "":
            raw = args.get(Field.input_path)
            if not raw:
                raise ValueError(Msg.need_source)
            text = Path(str(raw)).expanduser().read_text(encoding="utf-8")
        source = str(text)
        if len(source) > Limit.source:
            raise ValueError(Msg.source_large)
        return source

    @staticmethod
    def scene(args: dict):
        if Field.scene in args and args.get(Field.scene) not in (None, ""):
            scene = args[Field.scene]
        else:
            raw = args.get(Field.input_path)
            if not raw:
                raise ValueError(Msg.need_scene)
            scene = Path(str(raw)).expanduser().read_text(encoding="utf-8")
        if isinstance(scene, str):
            scene = json.loads(scene)
        return scene


class Node:
    @staticmethod
    def run(payload: dict) -> dict:
        worker = WORKERS.node(Paths.root(), Paths.script())
        return worker.request(payload, timeout=Paths.timeout())


def _tool_version(cmd: list[str]) -> str | None:
    if shutil.which(cmd[0]) is None:
        return None
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        return out[0].strip() if out else None
    except (OSError, subprocess.TimeoutExpired):
        return None


class Plantuml:
    @staticmethod
    def limit_size() -> str:
        raw = os.environ.get(Env.plantuml_limit_size, "").strip()
        if raw.isdigit() and int(raw) > 0:
            return raw
        return str(Default.plantuml_limit_size)

    @staticmethod
    def security_profile() -> str:
        return os.environ.get(Env.plantuml_security_profile, "").strip()

    @staticmethod
    def available() -> dict:
        jar = Paths.jar()
        java_ok = shutil.which(PathName.java) is not None
        return {
            "java": java_ok,
            "java_version": _tool_version([PathName.java, "-version"]) if java_ok else None,
            "jar": jar.is_file() and jar.stat().st_size > 1_000_000,
            "version": Jar.version,
            "graphviz": shutil.which(PathName.dot) is not None,
        }

    @staticmethod
    def _pipe_eligible(source: str, theme: str | None, scale: float) -> bool:
        if theme or scale != Default.scale:
            return False
        low = source.lower()
        if "@start" not in low or "@end" not in low:
            return False
        if "newpage" in low:
            return False
        if low.count("@start") != 1:
            return False
        return True

    @staticmethod
    def _try_pipe(source: str, fmt: str) -> tuple[bytes, str] | None:
        worker = WORKERS.plantuml(
            Paths.jar(),
            fmt,
            Plantuml.limit_size(),
            Plantuml.security_profile(),
        )
        try:
            data, err = worker.render(source, timeout=Paths.timeout())
        except subprocess.TimeoutExpired:
            raise
        except RuntimeError:
            return None
        if err and ("ERROR" in err or Marker.plant_error in err or Marker.plant_some in err):
            return None
        if fmt == Format.svg:
            svg_text = data.decode("utf-8", "replace")
            if not svg_text.strip() or "<svg" not in svg_text or Marker.syntax in svg_text:
                return None
            return data, err
        if not data.startswith(PNG_MAGIC):
            return None
        return data, err

    @staticmethod
    def render(
        source: str,
        fmt: str,
        output: Path | None,
        *,
        theme: str | None = None,
        scale: float = Default.scale,
        is_default_dir: bool = False,
    ) -> dict:
        info = Plantuml.available()
        if not info["java"]:
            return Diag.fail(Engine.plantuml, source, Msg.java_missing, repairable=False)
        if not info["jar"]:
            return Diag.fail(Engine.plantuml, source, Msg.jar_missing, repairable=False)

        cache_key = CACHE.key(
            engine=Engine.plantuml,
            mode="compile" if output is None else "render",
            source=source,
            fmt=fmt,
            theme=theme or "",
            scale=scale,
            limit_size=Plantuml.limit_size(),
            security=Plantuml.security_profile(),
        )
        cached = CACHE.get(cache_key)
        if cached is not None:
            if output is None:
                return Diag.ok(Engine.plantuml, format=fmt, diagram_type="plantuml", cached=True)
            saved = Plantuml._write_cached(cached["files"], output)
            if is_default_dir:
                OutputCleaner.prune(Paths.default_output_dir())
            return Diag.ok(
                Engine.plantuml,
                format=fmt,
                output_path=str(saved[0]),
                output_paths=[str(item) for item in saved],
                bytes=saved[0].stat().st_size,
                warnings=list(cached.get("warnings") or []),
                cached=True,
            )

        if Plantuml._pipe_eligible(source, theme, scale):
            try:
                if fmt == Format.png:
                    # Validate via warm SVG worker first so a Syntax Error PNG can never slip through.
                    svg_check = Plantuml._try_pipe(source, Format.svg)
                    if svg_check is not None:
                        png_res = Plantuml._try_pipe(source, Format.png)
                        if png_res is not None:
                            data, err = png_res
                            return Plantuml._finish_pipe(cache_key, data, err, fmt, output, is_default_dir)
                else:
                    svg_res = Plantuml._try_pipe(source, Format.svg)
                    if svg_res is not None:
                        data, err = svg_res
                        return Plantuml._finish_pipe(cache_key, data, err, fmt, output, is_default_dir)
            except subprocess.TimeoutExpired:
                return Diag.fail(Engine.plantuml, source, Msg.timeout, repairable=False)

        return Plantuml._render_file_mode(
            source,
            fmt,
            output,
            theme=theme,
            scale=scale,
            cache_key=cache_key,
            is_default_dir=is_default_dir,
        )

    @staticmethod
    def _finish_pipe(
        cache_key: str,
        data: bytes,
        err: str,
        fmt: str,
        output: Path | None,
        is_default_dir: bool,
    ) -> dict:
        warnings = Notes.lines(err)
        if output is None:
            CACHE.put(cache_key, {"files": [data], "warnings": warnings})
            return Diag.ok(Engine.plantuml, format=fmt, diagram_type="plantuml")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
        CACHE.put(cache_key, {"files": [data], "warnings": warnings})
        if is_default_dir:
            OutputCleaner.prune(Paths.default_output_dir())
        return Diag.ok(
            Engine.plantuml,
            format=fmt,
            output_path=str(output),
            output_paths=[str(output)],
            bytes=len(data),
            warnings=warnings,
        )

    @staticmethod
    def _write_cached(blobs: list[bytes], output: Path) -> list[Path]:
        saved: list[Path] = []
        for index, blob in enumerate(blobs):
            dest = output if index == 0 else output.with_name(f"{output.stem}-{index + 1}{output.suffix}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob)
            saved.append(dest)
        return saved

    @staticmethod
    def _render_file_mode(
        source: str,
        fmt: str,
        output: Path | None,
        *,
        theme: str | None,
        scale: float,
        cache_key: str,
        is_default_dir: bool,
    ) -> dict:
        work = Path(tempfile.mkdtemp(prefix="diagram-puml-"))
        try:
            src = work / "diagram.puml"
            src.write_text(source, encoding="utf-8")
            cmd = [
                PathName.java,
                "-Djava.awt.headless=true",
                f"-DPLANTUML_LIMIT_SIZE={Plantuml.limit_size()}",
            ]
            sec = Plantuml.security_profile()
            if sec:
                cmd.append(f"-DPLANTUML_SECURITY_PROFILE={sec}")
            cmd.extend([
                "-jar",
                str(Paths.jar()),
                "-charset",
                "UTF-8",
                f"--{fmt}",
                "--stop-on-error",
                "--output-dir",
                str(work),
            ])
            if theme:
                cmd.extend(["-theme", theme])
            if fmt == Format.png and scale != Default.scale:
                dpi = max(96, int(round(96 * scale)))
                cmd.append(f"-Sdpi={dpi}")
            cmd.append(str(src))

            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=Paths.timeout(),
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return Diag.fail(Engine.plantuml, source, Msg.timeout, repairable=False)

            produced = sorted(work.glob(f"diagram*.{fmt}"))
            svg_text = ""
            if fmt == Format.svg:
                for item in produced:
                    svg_text += item.read_text(encoding="utf-8", errors="replace")
            stderr = proc.stderr or ""
            stdout = proc.stdout or ""
            if Plantuml.bad(proc.returncode, stderr, stdout, svg_text):
                notes = Notes.lines(stderr + "\n" + stdout)
                if Marker.syntax in svg_text and Marker.syntax not in " ".join(notes):
                    notes.append(Marker.syntax)
                message = Plantuml.message(proc.returncode, stderr, stdout, svg_text)
                return Diag.fail(
                    Engine.plantuml,
                    source,
                    message,
                    diagnostics=notes,
                    exit_code=proc.returncode,
                )
            if not produced:
                return Diag.fail(
                    Engine.plantuml,
                    source,
                    "PlantUML exited without an output file",
                    diagnostics=Notes.lines(stderr + "\n" + stdout),
                    repairable=False,
                    exit_code=proc.returncode,
                )
            # Extra safeguard: when rendering PNG in file mode (e.g. with theme/scale/newpage),
            # verify SVG doesn't contain Syntax Error if PlantUML exited 0 silently.
            if fmt == Format.png:
                svg_guard = Plantuml._verify_png_via_svg(source, theme)
                if svg_guard is not None:
                    return svg_guard

            blobs = [item.read_bytes() for item in produced]
            warnings = Notes.lines(stderr)
            CACHE.put(cache_key, {"files": blobs, "warnings": warnings})

            if output is None:
                return Diag.ok(Engine.plantuml, format=fmt, diagram_type="plantuml")
            saved = Plantuml.publish(produced, output)
            if is_default_dir:
                OutputCleaner.prune(Paths.default_output_dir())
            return Diag.ok(
                Engine.plantuml,
                format=fmt,
                output_path=str(saved[0]),
                output_paths=[str(item) for item in saved],
                bytes=saved[0].stat().st_size,
                warnings=warnings,
            )
        finally:
            shutil.rmtree(work, ignore_errors=True)

    @staticmethod
    def _verify_png_via_svg(source: str, theme: str | None) -> dict | None:
        if Plantuml._pipe_eligible(source, None, Default.scale):
            try:
                res = Plantuml._try_pipe(source, Format.svg)
            except subprocess.TimeoutExpired:
                return Diag.fail(Engine.plantuml, source, Msg.timeout, repairable=False)
            if res is not None:
                return None
            # Pipe detected a problem; run SVG file mode to get accurate line diagnostics.
            return Plantuml._render_file_mode(
                source,
                Format.svg,
                None,
                theme=theme,
                scale=Default.scale,
                cache_key=CACHE.key(engine=Engine.plantuml, mode="verify", source=source, theme=theme or ""),
                is_default_dir=False,
            )
        return None

    @staticmethod
    def bad(code: int, stderr: str, stdout: str, svg: str) -> bool:
        if code != 0:
            return True
        if svg and Marker.syntax in svg:
            return True
        blob = f"{stderr}\n{stdout}"
        return Marker.plant_some in blob or Marker.plant_error in blob

    @staticmethod
    def message(code: int, stderr: str, stdout: str, svg: str) -> str:
        rows = f"{stderr}\n{stdout}".splitlines()
        for row in rows:
            if Marker.plant_error in row:
                return row.strip()
        for row in rows:
            if "Error" in row and "Dot executable" not in row:
                return row.strip()
        if svg and Marker.syntax in svg:
            return "PlantUML wrote a diagram that contains Syntax Error"
        if Marker.not_diagram in (stderr + stdout).lower():
            return "PlantUML did not find a diagram. Wrap the source in @startuml and @enduml."
        return f"PlantUML failed with exit code {code}"

    @staticmethod
    def publish(produced: list[Path], output: Path) -> list[Path]:
        saved = []
        for index, item in enumerate(produced):
            dest = output if index == 0 else output.with_name(f"{output.stem}-{index + 1}{output.suffix}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item, dest)
            saved.append(dest)
        return saved


class Mermaid:
    @staticmethod
    def available(worker_status: dict | None = None) -> dict:
        node_ok = shutil.which(PathName.node) is not None
        info = {
            "node": node_ok,
            "node_version": _tool_version([PathName.node, "-v"]) if node_ok else None,
            "bundle": Paths.bundle().is_file(),
            "script": Paths.script().is_file(),
        }
        if worker_status is not None:
            info["chromium"] = bool(worker_status.get("chromium"))
            info["chromium_path"] = worker_status.get("chromiumPath")
        return info

    @staticmethod
    def run(
        source: str,
        fmt: str,
        output: Path | None,
        theme: str,
        background: str,
        *,
        scale: float = Default.scale,
        look: str = Look.default,
        html_labels: bool | None = None,
        is_default_dir: bool = False,
    ) -> dict:
        info = Mermaid.available()
        if not info["node"]:
            return Diag.fail(Engine.mermaid, source, Msg.node_missing, repairable=False)
        if not info["bundle"] or not info["script"]:
            return Diag.fail(Engine.mermaid, source, Msg.bundle_missing, repairable=False)

        cache_key = CACHE.key(
            engine=Engine.mermaid,
            mode="compile" if output is None else "render",
            source=source,
            fmt=fmt,
            theme=theme,
            background=background,
            scale=scale,
            look=look,
            html_labels=html_labels,
        )
        cached = CACHE.get(cache_key)
        if cached is not None:
            if output is None:
                return Diag.ok(Engine.mermaid, diagram_type=cached.get("diagram_type"), cached=True)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(cached["blob"])
            if is_default_dir:
                OutputCleaner.prune(Paths.default_output_dir())
            return Diag.ok(
                Engine.mermaid,
                format=fmt,
                output_path=str(output),
                bytes=len(cached["blob"]),
                diagram_type=cached.get("diagram_type"),
                cached=True,
            )

        payload = {
            "action": "compile" if output is None else "mermaid",
            "source": source,
            "format": fmt,
            "theme": theme,
            "background": background,
            "scale": scale,
            "look": look,
        }
        if html_labels is not None:
            payload["html_labels"] = html_labels
        if output is not None:
            payload["output"] = str(output)
        try:
            data = Node.run(payload)
        except subprocess.TimeoutExpired:
            return Diag.fail(Engine.mermaid, source, Msg.timeout, repairable=False)
        except RuntimeError as exc:
            return Diag.fail(Engine.mermaid, source, str(exc), repairable=False)
        if not data.get(Field.ok):
            return Diag.fail(
                Engine.mermaid,
                source,
                str(data.get(Field.message) or "Mermaid rejected the diagram"),
                line=data.get(Field.line),
                column=data.get(Field.column),
                hash_line=data.get("hashLine"),
                diagnostics=Notes.lines(str(data.get(Field.message) or "")),
                repairable=bool(data.get(Field.repairable, True)),
                token=data.get("token"),
                expected=data.get("expected"),
            )
        if output is None:
            CACHE.put(cache_key, {"diagram_type": data.get("type")})
            return Diag.ok(Engine.mermaid, diagram_type=data.get("type"))
        if not output.is_file():
            return Diag.fail(Engine.mermaid, source, "Mermaid did not write the output file", repairable=False)
        blob = output.read_bytes()
        CACHE.put(cache_key, {"blob": blob, "diagram_type": data.get("type")})
        if is_default_dir:
            OutputCleaner.prune(Paths.default_output_dir())
        return Diag.ok(
            Engine.mermaid,
            format=fmt,
            output_path=str(output),
            bytes=len(blob),
            diagram_type=data.get("type"),
        )


class Excalidraw:
    @staticmethod
    def run(
        scene,
        fmt: str,
        output: Path | None,
        *,
        background: str | None = None,
        scale: float = Default.scale,
        is_default_dir: bool = False,
    ) -> dict:
        if shutil.which(PathName.node) is None:
            return Diag.fail(Engine.excalidraw, "", Msg.node_missing, repairable=False)

        cache_key = CACHE.key(
            engine=Engine.excalidraw,
            mode="compile" if output is None else "render",
            scene=scene,
            fmt=fmt,
            background=background or "",
            scale=scale,
        )
        cached = CACHE.get(cache_key)
        if cached is not None:
            if output is None:
                return Diag.ok(
                    Engine.excalidraw,
                    elements=cached.get("elements"),
                    warnings=list(cached.get("warnings") or []),
                    cached=True,
                )
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(cached["blob"])
            if is_default_dir:
                OutputCleaner.prune(Paths.default_output_dir())
            return Diag.ok(
                Engine.excalidraw,
                format=fmt,
                output_path=str(output),
                bytes=len(cached["blob"]),
                elements=cached.get("elements"),
                warnings=list(cached.get("warnings") or []),
                cached=True,
            )

        payload = {"action": "excalidraw", "scene": scene, "format": fmt, "scale": scale}
        if background:
            payload["background"] = background
        if output is not None:
            payload["output"] = str(output)
        try:
            data = Node.run(payload)
        except subprocess.TimeoutExpired:
            return Diag.fail(Engine.excalidraw, "", Msg.timeout, repairable=False)
        except RuntimeError as exc:
            return Diag.fail(Engine.excalidraw, "", str(exc), repairable=False)
        if not data.get(Field.ok):
            return Diag.fail(
                Engine.excalidraw,
                "",
                str(data.get(Field.message) or "Excalidraw scene was rejected"),
                repairable=bool(data.get(Field.repairable, True)),
            )
        if output is None:
            CACHE.put(cache_key, {"elements": data.get("elements"), "warnings": data.get("warnings") or []})
            return Diag.ok(
                Engine.excalidraw,
                elements=data.get("elements"),
                warnings=data.get("warnings") or [],
            )
        if not output.is_file():
            return Diag.fail(Engine.excalidraw, "", "Excalidraw did not write the output file", repairable=False)
        blob = output.read_bytes()
        CACHE.put(
            cache_key,
            {"blob": blob, "elements": data.get("elements"), "warnings": data.get("warnings") or []},
        )
        if is_default_dir:
            OutputCleaner.prune(Paths.default_output_dir())
        return Diag.ok(
            Engine.excalidraw,
            format=fmt,
            output_path=str(output),
            bytes=len(blob),
            elements=data.get("elements"),
            warnings=data.get("warnings") or [],
        )


class Engines:
    @staticmethod
    def compile(args: dict) -> dict:
        engine = Args.engine(args, Engine.values)
        if engine == Engine.excalidraw:
            scene = Args.scene(args)
            bg = str(args.get(Field.background)).strip() if args.get(Field.background) else None
            return Excalidraw.run(scene, Format.svg, None, background=bg)
        source = Args.source(args)
        if engine == Engine.plantuml:
            theme = Args.theme(args, Engine.plantuml)
            return Plantuml.render(source, Format.svg, None, theme=theme)
        theme = Args.theme(args, Engine.mermaid)
        look = Args.look(args)
        html_labels = Args.html_labels(args)
        bg = str(args.get(Field.background) or Default.background)
        return Mermaid.run(source, Format.svg, None, theme or Theme.default, bg, look=look, html_labels=html_labels)

    @staticmethod
    def render(args: dict) -> dict:
        engine = Args.engine(args, Engine.values)
        fmt = Args.fmt(args)
        scale = Args.scale(args)
        Args.inline(args)
        if engine == Engine.excalidraw:
            scene = Args.scene(args)
            bg = str(args.get(Field.background)).strip() if args.get(Field.background) else None
            output, is_default = Paths.output(engine, fmt, args.get(Field.output_path))
            return Excalidraw.run(scene, fmt, output, background=bg, scale=scale, is_default_dir=is_default)
        source = Args.source(args)
        if engine == Engine.plantuml:
            theme = Args.theme(args, Engine.plantuml)
            output, is_default = Paths.output(engine, fmt, args.get(Field.output_path))
            return Plantuml.render(source, fmt, output, theme=theme, scale=scale, is_default_dir=is_default)
        theme = Args.theme(args, Engine.mermaid)
        look = Args.look(args)
        html_labels = Args.html_labels(args)
        bg = str(args.get(Field.background) or Default.background)
        output, is_default = Paths.output(engine, fmt, args.get(Field.output_path))
        return Mermaid.run(
            source,
            fmt,
            output,
            theme or Theme.default,
            bg,
            scale=scale,
            look=look,
            html_labels=html_labels,
            is_default_dir=is_default,
        )

    @staticmethod
    def status() -> dict:
        worker_status = None
        if shutil.which(PathName.node) is not None and Paths.script().is_file():
            try:
                worker_status = Node.run({"action": "status"})
            except (RuntimeError, subprocess.TimeoutExpired):
                worker_status = {"chromium": False, "chromiumPath": None}
        return Diag.ok(
            "diagram",
            engines={
                Engine.mermaid: Mermaid.available(worker_status),
                Engine.plantuml: Plantuml.available(),
                Engine.excalidraw: {
                    "node": shutil.which(PathName.node) is not None,
                    "roughjs": (Paths.root() / "node_modules" / "roughjs").is_dir(),
                    "jsdom": (Paths.root() / "node_modules" / "jsdom").is_dir(),
                    "chromium": bool(worker_status.get("chromium")) if worker_status else False,
                },
            },
            formats=list(Format.values),
            jar=Jar.url,
            cache=CACHE.stats(),
        )
