"""Strix Creative Studio: TUI for images (Iris) and videos (MiniMax H3 via Gufo) on Strix Halo."""

from __future__ import annotations

import os
import random
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import (
    Button, Checkbox, DataTable, Footer, Input, Label, Select, Static,
    TabbedContent, TabPane, TextArea,
)

from . import __version__
from .runtime import (
    COCKPIT_REPO, DOWNLOADED, GPU_BUSY_GIB, H3_DOWNLOAD_HINT, INCOMPLETE, MISSING, MODELS, PACKAGE,
    VIDEO_FPS, VIDEO_PRESETS, CockpitInfo, Config, ImageInfo, RemoteInfo, VideoEngineInfo,
    build_cmd, cache_dir, check_cockpit, check_remote, cockpit_update_cmd, dir_size_gb,
    engine_available, gpu_memory_used_gib, h3_weights_status, host_report, inspect_image, inspect_video_engine,
    model_status, now_stamp, pretty, prune_cmd, pull_video_engine_cmd, remove_image_cmd,
    run_cmd, running_containers, tmux_passthrough_off, video_cmd, video_frame_counts, video_report_lines,
)

SIZES = [256, 512, 768, 1024, 1280, 1536, 1792]

# Set before restarting after a cockpit update: the new process logs what it
# receives from the terminal for a minute, to diagnose a TUI that ignores keys.
RESTART_ENV = "STRIX_STUDIO_RESTARTED"
RESTART_LOG_SECONDS = 60


def restart_log_path() -> Path:
    return cache_dir() / "restart.log"

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


# Palette (same values as the Textual theme, also used in Rich text)
OK, WARN, ERR, MUTED, ACCENT = "#5EE6A0", "#F5C26B", "#F7768E", "#8B8499", "#A78BFA"

IRIS_THEME = Theme(
    name="iris",
    primary="#A78BFA",
    secondary="#7DD3FC",
    accent="#F472B6",
    foreground="#E6E1F0",
    background="#100E17",
    surface="#17141F",
    panel="#211D2C",
    success=OK,
    warning=WARN,
    error=ERR,
    dark=True,
)


def kv(t: Text, key: str, value: str = "", style: str = "") -> None:
    t.append(f"{key:<10}", style=MUTED)
    t.append(value + "\n", style=style)


def card(widget, title: str):
    widget.border_title = title
    widget.add_class("card")
    return widget


class Confirm(ModalScreen[bool]):
    def __init__(self, question: str, confirm_label: str = "Confirm") -> None:
        super().__init__()
        self.question = question
        self.confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self.question, id="question")
            with Horizontal(id="dialog-buttons"):
                yield Button("Cancel", id="no", compact=True)
                yield Button(self.confirm_label, variant="error", id="yes", compact=True)

    def on_mount(self) -> None:
        self.query_one("#dialog").border_title = "Confirm"

    @on(Button.Pressed)
    def answer(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class StrixStudio(App):
    TITLE = "Strix Creative Studio"
    SUB_TITLE = f"Iris images and MiniMax H3 videos on AMD Strix Halo · v{__version__}"
    HORIZONTAL_BREAKPOINTS = [(0, "-narrow"), (110, "-wide")]
    CSS = """
    Screen { background: $background; align-horizontal: center; }

    /* Centered column with a maximum width */
    #banner, TabbedContent { width: 100%; max-width: 118; }
    TabbedContent { height: 1fr; }
    #banner { height: 3; padding: 1 2 0 2; }
    #brand { width: auto; color: $primary; text-style: bold; }
    #tagline { width: 1fr; content-align: right middle; color: $text-muted; }

    Tabs { margin: 0 1; }
    TabPane { padding: 1 1 0 1; }

    .card {
        height: auto;
        border: round $primary 35%;
        border-title-color: $primary;
        border-title-style: bold;
        background: $surface;
        padding: 0 2;
        margin: 0 0 1 0;
    }
    .card:focus-within { border: round $primary 80%; }

    #overview { grid-size: 2; grid-columns: 3fr 2fr; grid-gutter: 0 1; height: auto; }
    .-narrow #overview { grid-size: 1; grid-columns: 1fr; }
    #overview > .card { height: 100%; }

    .info { height: auto; padding: 1 0 0 0; }
    .buttons { height: auto; padding: 1 0; }
    .buttons Button { margin: 0 2 0 0; }

    .form { grid-size: 4; grid-columns: 13 1fr 13 1fr; grid-gutter: 1 2; grid-rows: auto; height: auto; padding: 1 0; }
    .form.single { grid-size: 2; grid-columns: 18 1fr; }
    .form Label { color: $text-muted; width: 100%; }
    .form .wide { column-span: 3; }
    .form Input, .form Select { width: 100%; }

    #prompt { height: 6; background: $panel; padding: 0 1; }
    #prompt-card { padding: 1 2; }
    #models-table { height: auto; max-height: 12; margin: 1 0; background: $surface; }
    #settings-actions, #settings-note { padding: 0 2; }
    .note { color: $text-muted; height: auto; padding: 0 0 1 0; }
    #gen-show { margin: 0; padding: 0; }
    #video-prompt { height: 6; background: $panel; padding: 0 1; }

    Confirm { align: center middle; background: $background 70%; }
    #dialog { width: 64; height: auto; padding: 1 2; background: $surface;
              border: round $error 70%; border-title-color: $error; border-title-style: bold; }
    #question { width: 100%; padding: 0 0 1 0; }
    #dialog-buttons { height: auto; align-horizontal: right; }
    #dialog-buttons Button { margin: 0 0 0 2; }
    """
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("u", "check_updates", "Check for updates"),
        ("r", "refresh", "Refresh"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.cfg = Config.load()
        self.image = ImageInfo(present=False)
        self.remote = RemoteInfo(ok=False)
        self.cockpit: CockpitInfo | None = None
        self.video_engine = VideoEngineInfo(present=False)
        self.restart = False
        self._restart_log = None
        self._rlog_last = None
        self._restart_t0 = time.monotonic()
        if os.environ.pop(RESTART_ENV, None):
            try:
                path = restart_log_path()
                path.parent.mkdir(parents=True, exist_ok=True)
                self._restart_log = open(path, "w", encoding="utf-8")
                self._rlog(f"restarted after update: v{__version__}, TERM={os.environ.get('TERM', '')}, "
                           f"tmux={'yes' if os.environ.get('TMUX') else 'no'}, {time.strftime('%Y-%m-%d %H:%M:%S')}")
            except OSError:
                self._restart_log = None

    # ------------------------------------------------- restart diagnostics --

    def _rlog(self, msg: str) -> None:
        if self._restart_log is None:
            return
        try:
            self._restart_log.write(f"{time.monotonic() - self._restart_t0:7.2f}s  {msg}\n")
            self._restart_log.flush()
        except (OSError, ValueError):
            self._restart_log = None

    def _rlog_threads(self) -> None:
        self._rlog("threads: " + ", ".join(sorted(t.name for t in threading.enumerate())))

    def _rlog_close(self) -> None:
        self._rlog("end of log")
        if self._restart_log is not None:
            self._restart_log.close()
            self._restart_log = None

    async def on_event(self, event: events.Event) -> None:
        # Key and mouse events come back here when they bubble up: log them once
        if self._restart_log is not None and event is not self._rlog_last and isinstance(
                event, (events.Key, events.MouseDown, events.Resize, events.AppFocus, events.AppBlur)):
            self._rlog_last = event
            detail = event.key if isinstance(event, events.Key) else (
                f"{event.size.width}x{event.size.height}" if isinstance(event, events.Resize) else "")
            self._rlog(f"{type(event).__name__} {detail}".rstrip())
        await super().on_event(event)

    # ------------------------------------------------------------------ UI --

    def compose(self) -> ComposeResult:
        with Horizontal(id="banner"):
            yield Static("✿  Strix Creative Studio", id="brand")
            yield Static(f"Iris images · MiniMax H3 video · AMD Strix Halo · v{__version__}", id="tagline")
        with TabbedContent(initial="tab-status"):
            with TabPane("Status", id="tab-status"):
                with VerticalScroll():
                    with Grid(id="overview"):
                        with card(Vertical(), "Iris (images)"):
                            yield Static("Checking...", id="status", classes="info")
                            with Horizontal(classes="buttons"):
                                yield Button("Install / update", id="build", variant="primary", compact=True)
                                yield Button("Rebuild from scratch", id="rebuild", variant="warning", compact=True)
                        with card(Vertical(), "Studio"):
                            yield Static("Checking...", id="cockpit", classes="info")
                            with Horizontal(classes="buttons"):
                                yield Button("Update studio", id="cockpit-update", variant="primary", compact=True)
                    yield card(Static("", id="changelog"), "What's new in Iris")
                    with card(Vertical(), "Tools"):
                        with Horizontal(classes="buttons"):
                            yield Button("Check for updates", id="check", compact=True)
                            yield Button("Check GPU", id="gpu", compact=True)
                            yield Button("Quick test (4B)", id="selftest", compact=True)
                            yield Button("Open shell", id="shell", compact=True)
                            yield Button("Delete image", id="rmi", variant="error", compact=True)
                    yield card(Static("", id="host", classes="info"), "Host")
            with TabPane("Models", id="tab-models"):
                with VerticalScroll():
                    with card(Vertical(), "Models"):
                        yield DataTable(id="models-table", cursor_type="row", zebra_stripes=True)
                        yield Static("", id="models-note", classes="note")
                    with card(Vertical(), "Download"):
                        with Grid(classes="form single"):
                            yield Label("Hugging Face token")
                            yield Input(placeholder="only needed for 9B and FLUX.3; never saved",
                                        password=True, id="hf-token", compact=True)
                        yield Static("", id="token-hint", classes="note")
                        with Horizontal(classes="buttons"):
                            yield Button("Download selected", id="download", variant="primary", compact=True)
                            yield Button("Delete selected", id="delete-model", variant="error", compact=True)
                            yield Button("Refresh list", id="refresh-models", compact=True)
            with TabPane("Images", id="tab-generate"):
                with VerticalScroll():
                    with card(Vertical(id="prompt-card"), "Prompt"):
                        yield TextArea(id="prompt", compact=True)
                    with card(Vertical(), "Parameters"):
                        with Grid(classes="form"):
                            yield Label("Model")
                            yield Select([], id="gen-model", prompt="Download a model first",
                                         classes="wide", compact=True)
                            yield Label("Width")
                            yield Select([(str(s), s) for s in SIZES], value=1024, id="gen-w",
                                         allow_blank=False, compact=True)
                            yield Label("Height")
                            yield Select([(str(s), s) for s in SIZES], value=1024, id="gen-h",
                                         allow_blank=False, compact=True)
                            yield Label("Steps")
                            yield Input(placeholder="model default", id="gen-steps",
                                        type="integer", compact=True)
                            yield Label("Seed")
                            yield Input(placeholder="random", id="gen-seed", type="integer", compact=True)
                            yield Label("References")
                            yield Input(placeholder="images for img2img / multi-reference, space separated",
                                        id="gen-refs", classes="wide", compact=True)
                        yield Checkbox("Show the image in the terminal (Kitty, Ghostty, WezTerm, iTerm2, Konsole)",
                                       id="gen-show", compact=True)
                        with Horizontal(classes="buttons"):
                            yield Button("Generate", id="generate", variant="primary", compact=True)
                            yield Button("Interactive session", id="interactive", compact=True)
                        yield Static("Width and height also set the starting size of the interactive session.",
                                     id="gen-log", classes="note")
            with TabPane("Video", id="tab-video"):
                with VerticalScroll():
                    with card(Vertical(), "MiniMax H3 with Gufo"):
                        yield Static("Checking...", id="video-status", classes="info")
                        with Horizontal(classes="buttons"):
                            yield Button("Install / update engine", id="video-pull", compact=True)
                    with card(Vertical(id="video-prompt-card"), "Prompt"):
                        yield TextArea(id="video-prompt", compact=True)
                    with card(Vertical(), "Parameters"):
                        with Grid(classes="form"):
                            yield Label("Preset")
                            yield Select([(p.label, p.key) for p in VIDEO_PRESETS], value="fast",
                                         id="video-preset", allow_blank=False, compact=True)
                            yield Label("Length")
                            yield Select([(f"{n / VIDEO_FPS:.1f} s ({n} frames)", n) for n in video_frame_counts()],
                                         value=video_frame_counts()[0], id="video-frames",
                                         allow_blank=False, compact=True)
                            yield Label("Seed")
                            yield Input(placeholder="random", id="video-seed", type="integer", compact=True)
                            yield Label("")
                            yield Static("")
                            yield Label("First frame")
                            yield Input(placeholder="optional: image to animate (PNG, JPEG, WebP)",
                                        id="video-first", classes="wide", compact=True)
                            yield Label("Last frame")
                            yield Input(placeholder="optional: image to end on", id="video-last",
                                        classes="wide", compact=True)
                        yield Static("", id="video-preset-note", classes="note")
                        with Horizontal(classes="buttons"):
                            yield Button("Generate video", id="video-generate", variant="primary", compact=True)
                            yield Button("Latest image as first frame", id="video-latest", compact=True)
                        yield Static("Videos are saved in the output folder, with sound. A first frame sets "
                                     "the aspect ratio; the preset sets the size.", id="video-log", classes="note")
            with TabPane("Settings", id="tab-settings"):
                with VerticalScroll():
                    for title, fields in [
                        ("Folders", [("models_dir", "Iris models"), ("output_dir", "Images and videos")]),
                        ("Video", [("video_image", "Gufo image"), ("h3_model_dir", "MiniMax H3 weights")]),
                        ("Build", [("image", "Image name"), ("iris_repo", "Iris repository"),
                                   ("iris_ref", "Branch"), ("gpu_arch", "GPU architecture"),
                                   ("fedora_version", "Fedora version"), ("engine", "Container engine")]),
                    ]:
                        with card(Vertical(), title):
                            with Grid(classes="form single"):
                                for key, label in fields:
                                    yield Label(label)
                                    yield Input(value=str(getattr(self.cfg, key)), id=f"set-{key}", compact=True)
                                if title == "Build":
                                    yield Label("GPU access")
                                    yield Select([("keep-groups (rootless podman)", "keep-groups"),
                                                  ("video + render", "video-render")],
                                                 value=self.cfg.group_mode, id="set-group_mode",
                                                 allow_blank=False, compact=True)
                    with Horizontal(classes="buttons", id="settings-actions"):
                        yield Button("Save settings", id="save-settings", variant="primary", compact=True)
                    yield Static("", id="settings-note", classes="note")
        yield Footer()

    def on_mount(self) -> None:
        self.register_theme(IRIS_THEME)
        self.theme = "iris"
        table = self.query_one("#models-table", DataTable)
        table.add_columns("Model", "Status", "Size", "License", "Token")
        self.query_one("#prompt", TextArea).text = "A picture of a lighthouse at dawn, ASA 400 film"
        self.query_one("#video-prompt", TextArea).text = (
            "A red fox walking through fresh snow at dawn, soft wind, crunching footsteps")
        self._video_preset_changed()
        self.query_one("#cockpit-update", Button).display = False
        self.query_one("#changelog").display = False
        self.refresh_models()
        self.update_token_hint()
        self.render_host()
        self.action_refresh()
        if self._restart_log is not None:
            self._rlog("mounted")
            self.set_timer(3, self._rlog_threads)
            self.set_timer(RESTART_LOG_SECONDS, self._rlog_close)

    # ------------------------------------------------------------ status --

    def action_refresh(self) -> None:
        self.load_status(check_remote_too=True)

    def action_check_updates(self) -> None:
        self.load_status(check_remote_too=True)

    @work(thread=True, exclusive=True, group="status")
    def load_status(self, check_remote_too: bool = True) -> None:
        image = inspect_image(self.cfg)
        self.call_from_thread(self._set_status, image, None)
        video = inspect_video_engine(self.cfg)
        self.call_from_thread(self._set_video_status, video)
        if check_remote_too:
            remote = check_remote(self.cfg, image.commit if image.present else "")
            self.call_from_thread(self._set_status, image, remote)
            cockpit = check_cockpit(__version__)
            self.call_from_thread(self._set_cockpit, cockpit)

    def _set_cockpit(self, info: CockpitInfo) -> None:
        self.cockpit = info
        t = Text()
        kv(t, "Installed", f"v{info.version}  {info.commit[:7] or '(unknown commit)'}")
        r = info.remote
        if not r.ok:
            kv(t, "GitHub", f"unreachable ({r.error})", ERR)
        else:
            kv(t, "GitHub", f"{'v' + info.remote_version if info.remote_version else '?'}  {r.sha[:7]}  {r.date}")
            if info.update_available:
                n = len(r.new_commits)
                t.append(f"● New version available{f' ({n} commits)' if n else ''}", style=f"bold {WARN}")
                for line in r.new_commits[:6]:
                    t.append("\n" + self._short(line.split("  ", 2)[-1], 40), style=MUTED)
            elif not info.verified:
                t.append("● Could not verify: try again later (key u)", style=f"bold {WARN}")
            else:
                t.append("● Up to date", style=f"bold {OK}")
        self.query_one("#cockpit", Static).update(t)
        self.query_one("#cockpit-update", Button).display = info.update_available
        if info.update_available:
            self.notify("A new version of the studio is available.", timeout=6)

    @staticmethod
    def _short(text: str, n: int = 50) -> str:
        return text if len(text) <= n else text[: n - 1] + "…"

    def _set_status(self, image: ImageInfo, remote: RemoteInfo | None) -> None:
        self.image = image
        if remote is not None:
            self.remote = remote
        t = Text()
        if not engine_available(self.cfg):
            t.append(f"● {self.cfg.engine} not found\n", style=f"bold {ERR}")
            t.append("Install it (e.g. sudo dnf install podman) and restart the studio.", style=MUTED)
            self.query_one("#status", Static).update(t)
            return
        if image.present:
            kv(t, "Image", self.cfg.image)
            kv(t, "Built", f"{image.created}  ·  Fedora {image.fedora}  ·  {image.gpu_arch}")
            kv(t, "Commit", f"{image.commit[:7] or '?'}  ({image.ref})")
        else:
            kv(t, "Image", "not built yet", WARN)
        if remote is None and not self.remote.ok:
            kv(t, "GitHub", "checking...", MUTED)
        elif self.remote.ok:
            kv(t, "GitHub", f"{self.remote.sha[:7]}  {self.remote.date}")
            kv(t, "", self._short(self.remote.message), MUTED)
        else:
            kv(t, "GitHub", f"unreachable ({self.remote.error})", ERR)
        if not image.present:
            t.append("● Not installed\n", style=f"bold {WARN}")
            t.append(f"The first build downloads Fedora and ROCm (a few GB) and compiles Iris for {self.cfg.gpu_arch}.",
                     style=MUTED)
        elif image.outdated:
            t.append("● Rebuild needed\n", style=f"bold {WARN}")
            t.append("This studio version adds features to the image: press Install / update.", style=MUTED)
        elif self.remote.ok:
            if image.commit == self.remote.sha or self.remote.status in ("behind", "identical"):
                t.append("● Up to date with the latest commit", style=f"bold {OK}")
            elif image.commit in ("", "unknown"):
                t.append("● Unknown version: update to get in sync", style=f"bold {WARN}")
            else:
                n = len(self.remote.new_commits)
                t.append(f"● Update available{f' ({n} commits)' if n else ''}", style=f"bold {WARN}")
        self.query_one("#status", Static).update(t)

        cl = self.query_one("#changelog", Static)
        if self.remote.new_commits:
            c = Text()
            for line in self.remote.new_commits[:25]:
                sha, date, msg = (line.split("  ", 2) + ["", ""])[:3]
                c.append(f"{sha} ", style=ACCENT)
                c.append(f"{date}  ", style=MUTED)
                c.append(msg + "\n")
            cl.update(c)
            cl.display = True
        else:
            cl.display = False

    def render_host(self) -> None:
        t = Text()
        rows = host_report()
        for i, (name, ok, detail) in enumerate(rows):
            t.append("✓ " if ok else "✗ ", style=f"bold {OK if ok else ERR}")
            t.append(f"{name:<13}", style=MUTED)
            t.append(detail + ("\n" if i < len(rows) - 1 else ""))
        self.query_one("#host", Static).update(t)

    # ----------------------------------------------------- run helpers --

    def run_suspended(self, cmd: list[str], title: str, env: dict[str, str] | None = None,
                      note: str = "", after=None) -> int:
        """Run cmd in the terminal with the TUI suspended. `after(rc)` runs before
        the "Press Enter" prompt, to print a summary next to the output."""
        with self.suspend():
            print(f"\n\033[1m{title}\033[0m\n\033[2m$ {pretty(cmd)}\033[0m\n", flush=True)
            if note:
                print(f"\033[33m{note}\033[0m\n", flush=True)
            try:
                rc = subprocess.call(cmd, env={**os.environ, **(env or {})})
            except FileNotFoundError:
                print(f"Command not found: {cmd[0]}")
                rc = 127
            except KeyboardInterrupt:
                rc = 130
            if after is not None:
                try:
                    after(rc)
                except Exception as e:  # noqa: BLE001 - a summary must never break the TUI
                    print(f"(no summary: {e})")
            colour = "32" if rc == 0 else "31"
            try:
                input(f"\n\033[{colour}m[exit code {rc}]\033[0m Press Enter to return to the studio...")
            except (EOFError, KeyboardInterrupt):
                pass
        return rc

    def need_image(self) -> bool:
        if not self.image.present:
            self.notify("Install Iris first from the Status tab.", severity="warning")
            return False
        return True

    # ---------------------------------------------------- status actions --

    @on(Button.Pressed, "#check")
    def _check(self) -> None:
        self.notify("Checking for updates...")
        self.load_status(check_remote_too=True)

    @on(Button.Pressed, "#build")
    def _build(self) -> None:
        self.do_build(fresh=False)

    @on(Button.Pressed, "#cockpit-update")
    def _cockpit_update(self) -> None:
        info = self.cockpit
        if not info or not info.update_available:
            return
        cmd = cockpit_update_cmd(info.remote.sha)
        if cmd is None:
            self.notify("Neither pip nor uv is available: update manually with "
                        f"pipx uninstall {PACKAGE} && pipx install git+{COCKPIT_REPO}",
                        severity="error", timeout=15)
            return
        rc = self.run_suspended(cmd, f"Updating the studio to {info.remote.sha[:7]}")
        if rc == 0:
            self.restart = True
            self.exit()
        else:
            self.notify("Studio update failed: check the output.", severity="error")

    @on(Button.Pressed, "#rebuild")
    def _rebuild(self) -> None:
        def go(ok: bool | None) -> None:
            if ok:
                self.do_build(fresh=True)
        self.push_screen(Confirm("Rebuild everything without cache? Downloads the latest Fedora and ROCm "
                                 "(slower, useful after ROCm updates).", "Rebuild"), go)

    def do_build(self, fresh: bool) -> None:
        if not engine_available(self.cfg):
            self.notify(f"{self.cfg.engine} is not installed.", severity="error")
            return
        with self.suspend():
            print("\nLooking up the latest Iris commit on GitHub...", flush=True)
            remote = check_remote(self.cfg)
            sha = remote.sha if remote.ok else "unknown"
            if not remote.ok:
                print(f"GitHub unreachable ({remote.error}): building branch {self.cfg.iris_ref}.")
        rc = self.run_suspended(build_cmd(self.cfg, sha, fresh),
                                f"Building Iris {sha[:7]} for {self.cfg.gpu_arch}")
        if rc == 0:
            subprocess.run(prune_cmd(self.cfg), capture_output=True)
            self.notify("Iris installed.", severity="information")
        else:
            self.notify("Build failed: check the output and try again.", severity="error")
        self.load_status(check_remote_too=True)

    @on(Button.Pressed, "#gpu")
    def _gpu(self) -> None:
        if self.need_image():
            self.run_suspended(run_cmd(self.cfg, ["sh", "-c",
                "rocminfo | grep -E 'Marketing Name|Name:.*gfx' ; echo; "
                "command -v rocm-smi >/dev/null && rocm-smi --showmeminfo vram gtt || true"]),
                "GPU check inside the container")

    @on(Button.Pressed, "#selftest")
    def _selftest(self) -> None:
        if not self.need_image():
            return
        if model_status(self.cfg, MODELS[0]) != DOWNLOADED:
            self.notify("The test uses FLUX.2 Klein 4B distilled: download it from the Models tab.",
                        severity="warning")
            return
        self.run_suspended(run_cmd(self.cfg, ["iris-selftest", "/models/flux-klein-4b"]),
                           "Quick test against the reference images")

    @on(Button.Pressed, "#shell")
    def _shell(self) -> None:
        if self.need_image():
            self.run_suspended(run_cmd(self.cfg, ["bash"]),
                               "Shell in the container (exit to leave). Models in /models, images in /output")

    @on(Button.Pressed, "#rmi")
    def _rmi(self) -> None:
        if not self.image.present:
            return
        def go(ok: bool | None) -> None:
            if ok:
                out = subprocess.run(remove_image_cmd(self.cfg), capture_output=True, text=True)
                if out.returncode == 0:
                    self.notify("Image deleted. Downloaded models stay on disk.")
                else:
                    self.notify(out.stderr.strip() or "Delete failed.", severity="error")
                self.load_status(check_remote_too=False)
        self.push_screen(Confirm(f"Delete the image {self.cfg.image}? Models stay on disk.",
                                 "Delete"), go)

    # ------------------------------------------------------------ models --

    def refresh_models(self) -> None:
        table = self.query_one("#models-table", DataTable)
        cursor = table.cursor_row
        table.clear()
        for spec in MODELS:
            status = model_status(self.cfg, spec)
            style = {DOWNLOADED: OK, INCOMPLETE: WARN, MISSING: MUTED}[status]
            size = f"~{spec.size_gb} GB"
            if status != MISSING:
                size = f"{dir_size_gb(self.cfg.models_path / spec.directory):.1f} / ~{spec.size_gb} GB"
            table.add_row(spec.name, Text("● " + status, style=style), size, spec.license,
                          Text("required", style=WARN) if spec.gated else "", key=spec.key)
        if cursor is not None and 0 <= cursor < len(MODELS):
            table.move_cursor(row=cursor)
        try:
            self.cfg.models_path.mkdir(parents=True, exist_ok=True)
            free = shutil.disk_usage(self.cfg.models_path).free
        except OSError:
            free = 0
        self.query_one("#models-note", Static).update(
            f"{self.cfg.models_path}  ·  {free / 1024**3:.0f} GB free\n"
            "For models that need a token, accept the license on their Hugging Face page first. "
            "An interrupted download starts over.")
        sel = self.query_one("#gen-model", Select)
        current = sel.value
        options = [(s.name, s.directory) for s in MODELS if model_status(self.cfg, s) == DOWNLOADED]
        sel.set_options(options)
        if current in [o[1] for o in options]:
            sel.value = current
        elif options:
            sel.value = options[0][1]

    def selected_model(self):
        table = self.query_one("#models-table", DataTable)
        if table.cursor_row is None or table.cursor_row >= len(MODELS):
            return None
        return MODELS[table.cursor_row]

    @on(DataTable.RowHighlighted, "#models-table")
    def _model_highlighted(self) -> None:
        self.update_token_hint()

    def update_token_hint(self) -> None:
        spec = self.selected_model()
        if not spec:
            return
        token_input = self.query_one("#hf-token", Input)
        t = Text()
        if spec.gated:
            token_input.disabled = False
            t.append(f"{spec.name}: needs a Hugging Face token. ", style=f"bold {WARN}")
            t.append(f"Accept the license at huggingface.co/{spec.hf_repo}, then create a read "
                     "token at huggingface.co/settings/tokens.", style=MUTED)
            if os.environ.get("HF_TOKEN"):
                t.append(" Leave it empty to use HF_TOKEN from the environment.", style=MUTED)
        else:
            token_input.disabled = True
            t.append(f"{spec.name}: downloads without a token.", style=f"bold {OK}")
        self.query_one("#token-hint", Static).update(t)

    @on(Button.Pressed, "#refresh-models")
    def _refresh_models(self) -> None:
        self.refresh_models()

    @on(Button.Pressed, "#download")
    def _download(self) -> None:
        spec = self.selected_model()
        if not spec or not self.need_image():
            return
        token = self.query_one("#hf-token", Input).value.strip()
        if spec.gated and not token and not os.environ.get("HF_TOKEN"):
            self.notify(f"{spec.name} needs a Hugging Face token and the license accepted at "
                        f"huggingface.co/{spec.hf_repo}", severity="warning", timeout=8)
            return
        env = {"HF_TOKEN": token or os.environ.get("HF_TOKEN", "")} if (token or os.environ.get("HF_TOKEN")) else None
        self.run_suspended(run_cmd(self.cfg, ["iris-download", spec.key], env=env, workdir="/models"),
                           f"Downloading {spec.name} (~{spec.size_gb} GB)", env=env)
        self.refresh_models()

    @on(Button.Pressed, "#delete-model")
    def _delete_model(self) -> None:
        spec = self.selected_model()
        if not spec:
            return
        path = self.cfg.models_path / spec.directory
        if not path.exists():
            self.notify("This model is not on disk.")
            return
        def go(ok: bool | None) -> None:
            if ok:
                shutil.rmtree(path, ignore_errors=True)
                self.notify(f"{spec.name} deleted.")
                self.refresh_models()
        self.push_screen(Confirm(f"Delete {spec.name} from {path}?", "Delete"), go)

    # ---------------------------------------------------------- generate --

    def _model_dir(self) -> str | None:
        val = self.query_one("#gen-model", Select).value
        if val is Select.BLANK or not val:
            self.notify("Pick a downloaded model.", severity="warning")
            return None
        return str(val)

    def _gen_size(self) -> tuple[int, int]:
        return int(self.query_one("#gen-w", Select).value), int(self.query_one("#gen-h", Select).value)

    @on(Button.Pressed, "#generate")
    def _generate(self) -> None:
        if not self.need_image():
            return
        model = self._model_dir()
        if not model:
            return
        prompt = self.query_one("#prompt", TextArea).text.strip()
        if not prompt:
            self.notify("Write a prompt.", severity="warning")
            return
        w, h = self._gen_size()
        fname = f"iris-{now_stamp()}.png"
        inner = ["iris", "-d", f"/models/{model}", "-p", prompt,
                 "-W", str(w), "-H", str(h), "-o", f"/output/{fname}", "-v"]
        steps = self.query_one("#gen-steps", Input).value.strip()
        seed = self.query_one("#gen-seed", Input).value.strip()
        if steps:
            inner += ["-s", steps]
        if seed:
            inner += ["-S", seed]
        mounts = []
        refs = self.query_one("#gen-refs", Input).value.strip()
        for i, ref in enumerate(shlex.split(refs) if refs else []):
            p = Path(ref).expanduser().resolve()
            if not p.is_file():
                self.notify(f"Image not found: {p}", severity="error")
                return
            target = f"/refs/{i}_{p.name}"
            mounts.append(f"{p}:{target}:ro")
            inner += ["-i", target]
        if self.query_one("#gen-show", Checkbox).value:
            inner.append("--show")
        note = self._tmux_note() if "--show" in inner else ""
        rc = self.run_suspended(run_cmd(self.cfg, inner, extra_mounts=mounts), f"Generating with {model}",
                                note=note)
        out = self.cfg.output_path / fname
        log = self.query_one("#gen-log", Static)
        if rc == 0 and out.exists():
            log.update(f"Saved to {out}")
            self.notify(f"Image saved: {out.name}")
        else:
            log.update("Generation failed: check the output in the terminal.")

    @on(Button.Pressed, "#interactive")
    def _interactive(self) -> None:
        if not self.need_image():
            return
        model = self._model_dir()
        if not model:
            return
        w, h = self._gen_size()
        if self._image_rev() < 2:
            self.notify(f"This image predates the size option: the session starts at 256x256. "
                        f"Press Install / update, or type !size {w}x{h} in the session.",
                        severity="warning", timeout=10)
        session = self.cfg.output_path / "interactive"
        session.mkdir(parents=True, exist_ok=True)
        # Read by patch-iris.sh (cli-size) inside the container
        env = {"IRIS_CLI_WIDTH": str(w), "IRIS_CLI_HEIGHT": str(h)}
        self.run_suspended(
            run_cmd(self.cfg, ["iris", "-d", f"/models/{model}"], env=env, extra_mounts=[f"{session}:/tmp"]),
            f"Interactive session with {model} at {w}x{h} (!help for commands, !size WxH to change "
            f"size, !quit to exit). Images in {session}", env=env, note=self._tmux_note())

    def _image_rev(self) -> int:
        try:
            return int(self.image.cockpit_rev or 0)
        except ValueError:
            return 0

    def _tmux_note(self) -> str:
        """Inside tmux, why pictures might not appear ("" if nothing to say)."""
        if not os.environ.get("TMUX"):
            return ""
        if self._image_rev() < 4:
            return ("Inside tmux this image can't show pictures properly: "
                    "press Install / update once in the Status tab.")
        if tmux_passthrough_off():
            return ("tmux blocks the pictures: add 'set -g allow-passthrough on' to ~/.tmux.conf, "
                    "then run 'tmux source-file ~/.tmux.conf'.")
        return ""

    # ------------------------------------------------------------- video --

    def _set_video_status(self, info: VideoEngineInfo) -> None:
        self.video_engine = info
        t = Text()
        if not engine_available(self.cfg):
            kv(t, "Engine", f"{self.cfg.engine} not found", ERR)
            self.query_one("#video-status", Static).update(t)
            return
        if info.present:
            kv(t, "Engine", f"Gufo {info.revision or '(unknown commit)'}  ·  built {info.created}")
        else:
            kv(t, "Engine", "not installed: press Install / update engine (a few GB)", WARN)
        kv(t, "Image", self.cfg.video_image, MUTED)
        status, detail = h3_weights_status(self.cfg)
        if status == DOWNLOADED:
            kv(t, "Weights", detail)
        else:
            kv(t, "Weights", f"{'incomplete' if status == INCOMPLETE else 'not found'}: {detail}", WARN)
            t.append(H3_DOWNLOAD_HINT + "\n", style=MUTED)
        used = gpu_memory_used_gib()
        if used is not None:
            busy = used >= GPU_BUSY_GIB
            kv(t, "GPU busy", f"{used:.0f} GiB in use by other programs"
               + (": stop them before a video (see Generate video)" if busy else ""), WARN if busy else "")
        if info.present and status == DOWNLOADED:
            t.append("● Ready", style=f"bold {OK}")
            t.append("  ·  uses about 36 GiB of GPU memory while it runs", style=MUTED)
        self.query_one("#video-status", Static).update(t)

    @on(Select.Changed, "#video-preset")
    def _video_preset_changed(self) -> None:
        key = self.query_one("#video-preset", Select).value
        preset = next((p for p in VIDEO_PRESETS if p.key == key), None)
        self.query_one("#video-preset-note", Static).update(preset.note if preset else "")
        self.query_one("#video-frames", Select).disabled = key == "dev"

    @on(Button.Pressed, "#video-pull")
    def _video_pull(self) -> None:
        if not engine_available(self.cfg):
            self.notify(f"{self.cfg.engine} is not installed.", severity="error")
            return
        rc = self.run_suspended(pull_video_engine_cmd(self.cfg), f"Pulling {self.cfg.video_image}")
        if rc == 0:
            subprocess.run([self.cfg.engine, "image", "prune", "-f"], capture_output=True)
            self.notify("Video engine up to date.")
        self.load_status(check_remote_too=False)

    @on(Button.Pressed, "#video-latest")
    def _video_latest(self) -> None:
        out = self.cfg.output_path
        images = [p for p in out.glob("*") if p.suffix.lower() in IMAGE_SUFFIXES and p.is_file()] \
            if out.is_dir() else []
        if not images:
            self.notify(f"No images in {out}: generate one in the Images tab.", severity="warning")
            return
        latest = max(images, key=lambda p: p.stat().st_mtime)
        self.query_one("#video-first", Input).value = str(latest)
        self.notify(f"First frame: {latest.name}")

    def _keyframe(self, widget_id: str) -> tuple[bool, Path | None]:
        """(ok, path) for the first/last frame field; ok is False after an error."""
        raw = self.query_one(widget_id, Input).value.strip()
        if not raw:
            return True, None
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = self.cfg.output_path / p
        p = p.resolve()
        if not p.is_file():
            self.notify(f"Image not found: {p}", severity="error")
            return False, None
        if p.suffix.lower() not in IMAGE_SUFFIXES:
            self.notify(f"Gufo reads PNG, JPEG and WebP, not {p.suffix}.", severity="error")
            return False, None
        return True, p

    @on(Button.Pressed, "#video-generate")
    def _video_generate(self) -> None:
        if not engine_available(self.cfg):
            self.notify(f"{self.cfg.engine} is not installed.", severity="error")
            return
        if not self.video_engine.present:
            self.notify("Install the video engine first (button above).", severity="warning")
            return
        status, detail = h3_weights_status(self.cfg)
        if status != DOWNLOADED:
            self.notify(f"MiniMax H3 weights not found: {detail}. See the Video tab.", severity="error",
                        timeout=10)
            return
        prompt = self.query_one("#video-prompt", TextArea).text.strip()
        if not prompt:
            self.notify("Write a prompt.", severity="warning")
            return
        used = gpu_memory_used_gib()
        if used is not None and used >= GPU_BUSY_GIB:
            names = ", ".join(running_containers(self.cfg)) or "none"
            def go(ok: bool | None) -> None:
                if ok:
                    self._video_run(prompt)
            self.push_screen(Confirm(
                f"Other programs are using {used:.0f} GiB of GPU memory (running containers: {names}). "
                "MiniMax H3 needs about 34 GiB and usually runs out of memory next to another model, "
                "even when enough looks free. Stop the other model first, or try anyway?", "Try anyway"), go)
            return
        self._video_run(prompt)

    def _video_run(self, prompt: str) -> None:
        ok_first, first = self._keyframe("#video-first")
        ok_last, last = self._keyframe("#video-last")
        if not (ok_first and ok_last):
            return
        preset = str(self.query_one("#video-preset", Select).value)
        frames = None if preset == "dev" else int(self.query_one("#video-frames", Select).value)
        seed_raw = self.query_one("#video-seed", Input).value.strip()
        seed = int(seed_raw) if seed_raw else random.randrange(1, 2**31)
        stamp = now_stamp()
        out_name = f"h3-{stamp}-frames" if preset == "dev" else f"h3-{stamp}.mp4"
        report = cache_dir() / "reports" / f"h3-{stamp}.json"
        cmd = video_cmd(self.cfg, prompt, preset=preset, frames=frames, seed=seed, out_name=out_name,
                        report=report, first=first, last=last)
        out = self.cfg.output_path / out_name
        what = "frames" if preset == "dev" else f"{frames / VIDEO_FPS:.1f} s"
        mode = ("first and last frame" if first and last else "first frame" if first
                else "last frame" if last else "text")
        note = "Loading 135 GB of weights takes a while before the first step; Ctrl+C stops the run."

        def summary(rc: int) -> None:
            lines = video_report_lines(report) if rc == 0 else []
            if lines:
                print("\n\033[1mSummary\033[0m")
                for line in lines:
                    print("  " + line)
            if rc == 0 and out.exists():
                size = (f"{out.stat().st_size / 1024**2:.1f} MB" if out.is_file()
                        else f"{len(list(out.glob('*')))} files")
                print(f"\n\033[32mSaved to {out}\033[0m ({size}, seed {seed})")

        rc = self.run_suspended(cmd, f"MiniMax H3 · {preset} · {what} · from {mode}", note=note, after=summary)
        log = self.query_one("#video-log", Static)
        if rc == 0 and out.exists():
            log.update(f"Saved to {out} (seed {seed})")
            self.notify(f"Video saved: {out.name}")
        else:
            log.update("Video generation failed or was stopped: check the output in the terminal.")

    # ---------------------------------------------------------- settings --

    @on(Button.Pressed, "#save-settings")
    def _save_settings(self) -> None:
        for key in ("models_dir", "output_dir", "video_image", "h3_model_dir", "image", "iris_repo",
                    "iris_ref", "gpu_arch", "fedora_version", "engine"):
            val = self.query_one(f"#set-{key}", Input).value.strip()
            if val:
                setattr(self.cfg, key, val)
        self.cfg.group_mode = str(self.query_one("#set-group_mode", Select).value)
        self.cfg.save()
        self.query_one("#settings-note", Static).update("Settings saved.")
        self._set_video_status(self.video_engine)
        self.refresh_models()
        self.load_status(check_remote_too=True)


def reset_terminal() -> None:
    """Put the terminal back in a plain state before restarting in place.

    A manual restart goes through the shell, which resets the line discipline
    and swallows stray input; os.execv does not. So undo every mode Textual may
    have left on (Kitty keyboard flags, alternate screen, mouse, paste, focus,
    in-band resize), wait for late replies from the terminal and drop them.
    """
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return
    import termios
    out = sys.__stdout__
    out.write("\x1b[=0;1u"        # Kitty keyboard flags off (alternate screen)
              "\x1b[?1049l"       # leave the alternate screen
              "\x1b[=0;1u"        # Kitty keyboard flags off (main screen)
              "\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?1015l\x1b[?1016l"  # mouse
              "\x1b[?2004l\x1b[?1004l\x1b[?2048l"   # paste, focus, in-band resize
              "\x1b[?7h\x1b[?25h\x1b[0m")           # wrap, cursor, colours
    out.flush()
    fd = sys.stdin.fileno()
    try:
        attrs = termios.tcgetattr(fd)
        attrs[0] |= termios.ICRNL
        attrs[3] |= termios.ICANON | termios.ECHO | termios.ISIG
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except termios.error:
        pass
    time.sleep(0.5)
    try:
        termios.tcflush(fd, termios.TCIFLUSH)
    except termios.error:
        pass


def main() -> None:
    if "--version" in sys.argv:
        print(__version__)
        return
    app = StrixStudio()
    app.run()
    if app.restart:
        # Restart with the freshly installed code, from a clean terminal
        reset_terminal()
        print("Studio updated: restarting...", flush=True)
        os.environ[RESTART_ENV] = "1"
        os.execv(sys.executable, [sys.executable, "-m", "strix_creative_studio", *sys.argv[1:]])


if __name__ == "__main__":
    main()
