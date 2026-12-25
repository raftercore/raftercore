# Project skills

Skills in this directory are picked up automatically by Claude Code when working in
this repository (including ephemeral Claude Code on the web sessions, which is why they
are vendored here rather than installed into `~/.claude/skills`).

## img2threejs

Vendored copy of [img2threejs/img2threejs](https://github.com/img2threejs/img2threejs),
Apache-2.0 (see `img2threejs/LICENSE`).

- Upstream commit: `6e60b5e22419464b4853e01ddb6c0e6f6659a733`
- Skill version: `2.0.0`

Invoke with `/img2threejs` plus a reference image. Tooling needs only Python 3.10+;
there is nothing to `pip install`.

To update, replace the directory with a fresh checkout and refresh the commit above:

```bash
git clone --depth 1 https://github.com/img2threejs/img2threejs.git /tmp/img2threejs
rm -rf /tmp/img2threejs/.git
rm -rf .claude/skills/img2threejs && mv /tmp/img2threejs .claude/skills/img2threejs
```

Verify after updating:

```bash
cd .claude/skills/img2threejs && python3 -m unittest discover -s forge/tests -p 'test_*.py'
```

## kie-ai

Calls the [Kie.ai](https://kie.ai) unified AI API — one key and one credit balance across 200+
image, video, music, audio and chat models (Veo, Kling, Wan, Seedream, nano-banana, GPT Image,
Suno, ElevenLabs, Hailuo, Runway and others).

Written from the vendor docs at https://docs.kie.ai, verified 2026-12-25. Needs `KIE_API_KEY` in the
environment; get one at https://kie.ai/api-key.

- `SKILL.md` — base URL, auth, the create-then-poll flow, and the two traps that cause most bugs
  (`/api/v1/*` answers HTTP 200 on errors, and `createTask` only queues)
- `reference/api.md` — endpoints, response fields, state machine, per-model latency/timeout table
- `reference/errors.md` — every status code, credit impact, and whether it is safe to retry
- `scripts/kie_client.py` — stdlib-only client; also usable as a CLI
- `scripts/test_kie_client.py` — offline tests (no network, no key)

```bash
cd .claude/skills/kie-ai && python3 -m unittest discover -s scripts -p 'test_*.py'
```

The tests stub the transport, so they prove the envelope handling, polling, retry classification and
webhook signature logic — not that the live API still behaves this way. Re-check against the docs
if calls start failing unexpectedly.

## Domain plugins

Domain plugins add reconstruction profiles on top of the base skill's built-in `generic` and
`character`. They are **not** vendored here: the `img2` harness keeps its clones in `$IMG2_HOME`
(default `~/.img2`) and generates a per-machine `_img2_local.py` holding an absolute path, which
the plugin contract requires to stay gitignored. Committing that tree would break the contract,
so plugins are installed per machine instead.

That means an ephemeral environment — Claude Code on the web, CI, a fresh container — starts with
no plugins, and the base skill fails loud naming what is installed rather than silently
downgrading. Re-run these to restore the set:

```bash
npx github:img2threejs/img2 install --yes
export PATH="$HOME/.local/bin:$PATH"

img2 add img2threejs/plugin-cs2       --ref v0.1.2   # cs2 profile
img2 add img2threejs/plugin-character --ref v0.2.0   # animated-character profile

img2 doctor                                          # static audit, must end "ok"
```

The `--ref` pins are the versions verified against this checkout (cs2 `v0.1.2` @ `bee5766`,
character `v0.2.0` @ `796dd9c`, harness 0.2.3). Drop `--ref` to take the newest tag instead, and
re-verify if you do.

Verify a plugin install landed:

```bash
python3 .claude/skills/img2threejs/forge/state.py init --help   # --profile should list cs2 + animated-character
cd ~/.img2/plugins/cs2       && python3 -m unittest discover -s tests -p 'test_*.py'
cd ~/.img2/plugins/character && python3 -m unittest discover -s tests -p 'test_*.py'
```

`img2 doctor` reports the base skill here as "a directory, not a symlink". That is expected —
it is vendored into this repo rather than symlinked from one shared checkout — and is INFO, not
a failure.

Not installed, available if wanted: [plugin-img2glb](https://github.com/img2threejs/plugin-img2glb)
(`image → glb` export; needs network plus `gradio_client`/`huggingface_hub`) and
[plugin-hello-cube](https://github.com/img2threejs/plugin-hello-cube) (template for writing your own).

Before installing any plugin, read its `plugin.json`, `steps.json`, `gates.json` and `tools/` —
the harness pins and attributes plugin code but does not sandbox it. See the harness
[SECURITY.md](https://github.com/img2threejs/img2/blob/main/SECURITY.md).
