# Strix Creative Studio

A TUI to generate images and videos on the AMD Strix Halo GPU (Radeon 8060S, `gfx1151`), with Podman:

- **images** with antirez's [Iris](https://github.com/antirez/iris.c), in a container the studio builds and keeps up to date;
- **videos with sound** with [MiniMax H3](https://huggingface.co/MiniMaxAI/MiniMax-H3), run by [Gufo](https://github.com/gufo-org/gufo) in kyuz0's [Strix Halo toolbox](https://github.com/kyuz0/amd-strix-halo-toolboxes) image: from a prompt, from a first frame (for example an image made with Iris), or between a first and a last frame.

Until version 0.6 the project was called *Iris Cockpit* and only did images (see *Upgrading from Iris Cockpit*). The approach follows kyuz0's [AI Toolbox Cockpit](https://github.com/kyuz0/ai-toolbox-cockpit): Textual, explicit `podman run` commands, and models kept in host folders that survive updates.

## Host requirements

A distro with a recent kernel and the `amdgpu` driver loaded (`/dev/kfd` must exist), Podman, Python 3.10+ and pipx. Your user must be able to open `/dev/kfd` and `/dev/dri/renderD*`. On many distros, Fedora included, these are already accessible to everyone; otherwise add yourself to the `render` and `video` groups. The Status tab checks this for you:

```bash
sudo usermod -aG render,video "$USER"   # then log out and back in
```

You do **not** need ROCm on the host: everything lives in the container (Fedora 44 with the distro's ROCm packages).

## Installation

Straight from GitHub:

```bash
pipx install git+https://github.com/olac-acul/strix-creative-studio.git
strix-creative-studio
```

Or from a local clone:

```bash
git clone https://github.com/olac-acul/strix-creative-studio.git
pipx install ./strix-creative-studio
```

After that the studio updates itself from the TUI (see *Studio updates*).

### Upgrading from Iris Cockpit

The package and the command changed name, so the old *Update cockpit* button can't make the jump: reinstall once by hand.

```bash
pipx uninstall iris-cockpit
pipx install git+https://github.com/olac-acul/strix-creative-studio.git
strix-creative-studio
```

Everything else stays where it was: the Iris image, the models and the generated images. The settings are read from `~/.config/iris-cockpit/` until you save them in the new place.

On first start the **Status** tab shows what is missing on the host. Press **Install / update**: the first build downloads Fedora and ROCm (a few GB) and compiles Iris. Run it on the Strix Halo machine itself, because Iris's Makefile uses `-march=native` for the CPU code.

Then download *FLUX.2 Klein 4B distilled* from the **Models** tab (no token needed), go back to **Status** and run **Check GPU** and **Quick test**. The test compares the output against the reference images in Iris's repository.

## Image models

| Model | Size | Token |
|---|---|---|
| FLUX.2 Klein 4B distilled / base | ~16 GB | no |
| Z-Image-Turbo 6B | ~12 GB | no |
| FLUX.2 Klein 9B distilled / base | ~30 GB | yes |
| FLUX.3 Image Klein distilled / base | ~20 GB | yes |

Models marked "yes" are gated on Hugging Face. Accept the license on the model's page, then create a read token at huggingface.co/settings/tokens. Paste the token in the Models tab when downloading; it is never saved. Alternatively, export `HF_TOKEN` before starting the studio.

## Generating images

The **Images** tab runs a single generation with the chosen model, size, steps, seed and optional reference images (img2img / multi-reference). **Interactive session** opens Iris's REPL, which keeps the model loaded between prompts. The REPL starts at the width and height selected in the tab. Inside it, `!size WxH` changes the size, `!help` lists the commands and `!quit` exits.

### Showing images in the terminal

With *Show the image in the terminal* ticked, Iris draws the result directly in the terminal. This needs a terminal that supports the Kitty or iTerm2 graphics protocol:

- **Kitty and Ghostty** work locally and over SSH, because Iris recognizes them from `TERM`. With Kitty you can use `kitten ssh` if the server lacks Kitty's terminfo.
- **WezTerm, iTerm2 and Konsole** work locally. Over SSH their environment variables are not forwarded, so Iris does not recognize them.
- **Alacritty, GNOME Terminal/Ptyxis** and other terminals without these protocols cannot show images.
- **tmux** works with Kitty (0.28 or later) and Ghostty, from the studio, after the image has been built with version 0.6.0 or later, once passthrough is enabled. Add this line to `~/.tmux.conf` on the server and reload it with `tmux source-file ~/.tmux.conf`:

  ```
  set -g allow-passthrough on
  ```

  Inside tmux the studio asks tmux which terminal it is attached to and its cell size. Iris sends the picture to the terminal through tmux's passthrough, then draws it with Kitty's [Unicode placeholders](https://sw.kovidgoyal.net/kitty/graphics-protocol/#unicode-placeholders): special characters that tmux handles as ordinary text. The picture scrolls with the text, survives window switches and redraws, and stays in tmux's scrollback. It is sized to fit the window.
- **screen** blocks the graphics escape codes.

If nothing appears, the image is still saved in `~/iris/output`.

## Generating videos

The **Video** tab runs `gufo video` with MiniMax H3 (the FL2VA text-to-video-and-audio model) and saves an MP4 with sound in the output folder, next to the images.

**What you need.** Press **Install / update engine** to pull kyuz0's `rocm-10.0-gufo` image (a few GB; the same button updates it later). Gufo never downloads the model: accept the MiniMax H3 Community License on [Hugging Face](https://huggingface.co/MiniMaxAI/MiniMax-H3), then download the FL2VA files (about 135 GB) at the revision Gufo pins, into the folder set in Settings (default `~/models/MiniMax-H3`):

```bash
hf download MiniMaxAI/MiniMax-H3 \
  --revision 42ed227ee7df40d41602854ae760620d6eb651fe \
  --include LICENSE README.md model_index.json "FL2VA/**" \
  --local-dir ~/models/MiniMax-H3
```

Gufo checks the files against its pinned manifest every time it loads them and refuses missing or modified ones.

**Presets** (from [Gufo's documentation](https://github.com/gufo-org/gufo/blob/main/docs/models/minimax-h3.md)):

| Preset | Output | Notes |
|---|---|---|
| `fast` | 512 × 512 | 20 steps at a smaller internal size, approximate. A 5 s video took about 4 minutes on a Strix Halo. |
| `aggressive` | 512 × 512 | Like `fast`, skipping more work. |
| `exact` | 512 × 512 | The released schedule, 50 steps: best quality, slow. A 5 s video took about 21 minutes on a Strix Halo (memory peak 38 GiB); it keeps the colours of a first frame better than `fast`, and the motion is more natural. |
| `exact-1344x768` | 1344 × 768 | The released schedule at full resolution: the sharpest result, but slow. A 5 s video took about 1 h 47 min on a Strix Halo (92 min of denoising, 15 min of video decoding; memory peak 41 GiB). |
| `dev` | 3 frames, 256 × 256 | No audio, no MP4: checks the setup in under a minute. |

**Length** goes from 5.2 to 14.4 seconds at 24 frames per second (H3 takes 22 + 17n frames). Leave the seed empty for a random one: the studio prints it, so you can repeat a video you like.

**First and last frame.** *First frame* animates an image (PNG, JPEG or WebP); **Latest image as first frame** fills in the newest image from the output folder, so you can go straight from the Images tab to a video. *Last frame* sets the image the video ends on; with both, H3 makes the transition. The first frame sets the aspect ratio, the preset the size. `fast` and `aggressive` follow the frames less closely than `exact`.

While it runs, Gufo prints the phases (prompt, denoising, video and audio decoding). At the end the studio shows a summary with the time of each phase and the memory peak. Loading the weights takes a while before the first step. The denoiser needs about 34 GiB of GPU memory with `fast`, 38 GiB with `exact` and 41 GiB with `exact-1344x768`. In practice H3 doesn't run next to another model (for example an LLM server): in one test it ran out of memory with 97 of 124 GiB free while an LLM server held 27 GiB. The Video tab shows how much GPU memory other programs are using and asks for confirmation before starting if it's more than 4 GiB.

**libx264.** Gufo encodes the video with `libx264`, but the toolbox's Fedora ffmpeg doesn't have it ([issue #149](https://github.com/kyuz0/amd-strix-halo-toolboxes/issues/149)). The studio mounts a small ffmpeg wrapper ([`ffmpeg-openh264`](strix_creative_studio/assets/ffmpeg-openh264)) through `GUFO_FFMPEG`: if `libx264` is missing it encodes with `libopenh264` at a high bitrate, otherwise it changes nothing.

## How updates work

On start (and with the `u` key) the studio compares the Iris commit inside the image with the latest commit of the branch on GitHub and, if you are behind, lists what's new. There are two levels of update:

- **Install / update** recompiles only Iris at the latest commit. The Fedora + ROCm layer stays cached, so it takes a couple of minutes.
- **Rebuild from scratch** downloads the latest Fedora image and ROCm packages again, without cache. Use it now and then, or when Fedora ships a ROCm update.

After each successful build, old images are removed. Models are never touched.

The status also says **Rebuild needed** when a newer studio adds something to the image (for example the interactive session size, or pictures inside tmux). In that case press **Install / update** once.

### Studio updates

The studio also checks GitHub for a newer version of itself (the *Studio* card in the Status tab). It compares version numbers fetched from raw.githubusercontent.com, so it keeps working when the GitHub API rate limit (60 requests/hour without login) is exhausted. When a new version exists, an **Update studio** button appears. It reinstalls the package at that exact commit into the same pipx environment (with pip or uv, depending on how pipx created it) and restarts the TUI. You don't need `pipx --force` or `pipx reinstall`, which fail with pipx's uv backend.

Iris Cockpit (versions up to 0.6) can't update itself to the studio: see *Upgrading from Iris Cockpit*.

## Where files go

| What | Host (default) | In the container |
|---|---|---|
| Iris models | `~/iris/models` | `/models` |
| Generated images and videos | `~/iris/output` | `/output` |
| Interactive sessions | `~/iris/output/interactive` | `/tmp` |
| MiniMax H3 weights | `~/models/MiniMax-H3` | `/models/MiniMax-H3` (read only) |
| Video timing reports, ffmpeg wrapper | `~/.cache/strix-creative-studio/` | `/reports` |
| Settings | `~/.config/strix-creative-studio/config.json` | |

Folders can be changed in the **Settings** tab.

## Changes to Iris

The image applies two small patches to Iris before compiling ([`patch-iris.sh`](strix_creative_studio/assets/patch-iris.sh)):

- **cli-size**: the interactive session reads its starting size from `IRIS_CLI_WIDTH` / `IRIS_CLI_HEIGHT`, while upstream always starts at 256x256.
- **tmux-placeholders**: when `TMUX` is set, Kitty pictures go through tmux's passthrough and are drawn with Unicode placeholders, so tmux keeps them in place ([`iris-tmux-kitty.c`](strix_creative_studio/assets/iris-tmux-kitty.c), appended to Iris's `terminals.c`).

If Iris's code changes and a patch no longer applies, the build still succeeds and Iris behaves like upstream (the session starts at 256x256, no pictures inside tmux).

## Using it without the TUI

The studio always prints the command it runs. For example, a generation is equivalent to:

```bash
podman run --rm -it --device /dev/kfd --device /dev/dri \
  --security-opt seccomp=unconfined --security-opt label=disable \
  --group-add keep-groups \
  -v ~/iris/models:/models -v ~/iris/output:/output \
  localhost/iris-strix-halo:latest \
  iris -d /models/flux-klein-4b -p "a lighthouse at dawn" -W 1024 -H 1024 -o /output/lighthouse.png
```

The container also provides `iris-download <model>` (downloads into `/models`) and `iris-selftest`.

A video is equivalent to:

```bash
podman run --rm -it --device /dev/kfd --device /dev/dri \
  --security-opt seccomp=unconfined --security-opt label=disable \
  --group-add keep-groups --ipc=host --userns=keep-id \
  -v ~/models/MiniMax-H3:/models/MiniMax-H3:ro -v ~/iris/output:/output \
  -v ~/.cache/strix-creative-studio/ffmpeg-openh264:/usr/local/bin/ffmpeg-openh264:ro \
  -e GUFO_FFMPEG=/usr/local/bin/ffmpeg-openh264 \
  docker.io/kyuz0/amd-strix-halo-toolboxes:rocm-10.0-gufo \
  gufo video --model /models/MiniMax-H3 --preset fast --frames 124 --seed 42 \
    --output /output/fox.mp4 --profile "A red fox walking through snow"
```

## Troubleshooting

**The GPU is not visible in the container.** With rootless Podman, `--group-add keep-groups` requires the `crun` runtime (the default on Fedora). If you use `runc` or rootful Podman, switch *GPU access* to *video + render* in Settings.

**The build fails on ROCm packages.** Package names change between Fedora releases: try setting *Fedora version* to the previous or next release and rebuild from scratch.

**The studio ignores keys after "Update studio".** Close it (Ctrl+Q, or close the terminal window) and start `strix-creative-studio` again. After restarting itself, the studio logs what it receives from the terminal for one minute in `~/.cache/strix-creative-studio/restart.log`: if keys don't show up there, they never reached the TUI. Please attach that file when reporting the problem.

**A video stops with an out-of-memory error.** MiniMax H3 needs about 34 GiB of GPU memory (about 41 GiB with `exact-1344x768`, more with long videos). Stop other models that are loaded (for example an LLM server) or try `fast` with a shorter length.

**Large models run out of memory.** On Strix Halo the GPU uses GTT memory, whose limit depends on the kernel. The Status tab shows how much the driver sees; AMD documents the `amd-ttm` tool (`pipx install amd-debug-tools`) to raise it.
