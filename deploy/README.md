# Hosting several instances over Tailscale (Linux)

Each learner gets one systemd user service, one data directory and one tailnet
port. **Kaiwa has no login**: Tailscale access rules decide who can open what.

Run `./setup.sh` first, put `whisper-cli` on `~/.local/bin`, and unpack VOICEVOX
into `vendor/linux-x64/`. Then:

```bash
sudo tailscale set --operator=$USER        # once
loginctl enable-linger                     # once: keep running after logout
deploy/add-instance.sh owner  8131 10000 claude_cli,ollama,gemini,openai,anthropic
deploy/add-instance.sh guest1 8132 10001 claude_cli guest
```

The arguments are name, local port, tailnet port, allowed AI providers (the first
is the default) and, optionally, `guest`. Guests can't download models or change
the backup folder.

`claude_cli` runs on the owner's own Claude login. Allow it only on instances the
owner uses personally; give other people `ollama` or their own API key.

Use these services instead of `run.sh` on this machine. `run.sh` listens on every
network interface, so it refuses to start while instances are active.

## Access rules

Do this **before** sharing the machine. A rule whose source is `*` also covers
people you share with. In the admin console, replace it with:

```jsonc
"grants": [
  // your own devices keep full access
  {"src": ["autogroup:member"], "dst": ["*"], "ip": ["*"]},
  // each guest reaches only their own instance
  {"src": ["guest@example.com"], "dst": ["<this machine's 100.x address>"], "ip": ["tcp:10001"]},
],
```

## Managing

```bash
systemctl --user status 'kaiwa@*'
journalctl --user -u kaiwa@guest1 -f
deploy/update.sh                           # bring every instance to the latest main
```

`update.sh` stops before changing anything unless the checkout is a clean `main`.
It copies each learner's data to `before-update/` in their data folder (the newest
five are kept), then restarts one instance at a time, guests last, and stops at the
first one that doesn't answer.

To remove an instance: `systemctl --user disable --now kaiwa@guest1` and
`tailscale serve --https=10001 off`. Its data stays in
`~/.local/share/kaiwa/guest1`.

`/source` serves the committed code (`git archive HEAD`), so what runs must be
committed. `update.sh` checks this; a manual restart doesn't.
