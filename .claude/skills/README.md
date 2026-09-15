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

Optional domain plugins (CS2 skins, rigged characters, GLB export) are installed separately
through the `img2` harness and are not vendored here — see the skill's README.
