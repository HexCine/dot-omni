"""Zero-friction interactive setup wizard, OS autostart manager, MCP client connector,
and OS clipboard helper.

Pure Python stdlib — zero external dependencies, works on Windows, macOS, and Linux.
"""
from __future__ import annotations

import base64
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape


def derive_public_base_url(cfg: dict) -> str:
    tunnel = cfg.get("tunnel") if isinstance(cfg.get("tunnel"), dict) else {}
    explicit = str(tunnel.get("public_base_url") or "").strip().rstrip("/")
    if explicit.startswith("https://"):
        return explicit
    if tunnel.get("mode") == "serveo" and tunnel.get("serveo"):
        sub = str(tunnel["serveo"]).strip()
        host = sub if "." in sub else f"{sub}.serveousercontent.com"
        return f"https://{host}"
    return ""


def detect_environment() -> dict:
    def _has_mod(name: str) -> bool:
        try:
            __import__(name)
            return True
        except ImportError:
            return False

    ssh_bin = shutil.which("ssh")
    cf_bin = shutil.which("cloudflared") or (
        r"C:\Program Files (x86)\cloudflared\cloudflared.exe"
        if os.name == "nt" and Path(r"C:\Program Files (x86)\cloudflared\cloudflared.exe").is_file()
        else None
    )
    ts_bin = shutil.which("tailscale")
    tc_bin = shutil.which("tunnel-client")
    clients_found: list[str] = []
    if shutil.which("claude"):
        clients_found.append("claude-code")
    if shutil.which("codex") or (Path.home() / ".codex").is_dir():
        clients_found.append("codex")
    if (Path.home() / ".cursor").is_dir():
        clients_found.append("cursor")
    if (Path.home() / ".codeium" / "windsurf").is_dir():
        clients_found.append("windsurf")
    claude_dir = (
        Path(os.environ.get("APPDATA") or (Path.home() / "AppData/Roaming")) / "Claude"
        if os.name == "nt"
        else (Path.home() / "Library/Application Support/Claude" if sys.platform == "darwin" else Path.home() / ".config/Claude")
    )
    if claude_dir.is_dir():
        clients_found.append("claude-desktop")
    if shutil.which("bb"):
        clients_found.append("bb")

    return {
        "os": platform.system(),
        "python": platform.python_version(),
        "ssh": ssh_bin,
        "cloudflared": cf_bin,
        "tailscale": ts_bin,
        "tunnel_client": tc_bin,
        "pillow": _has_mod("PIL"),
        "pymupdf": _has_mod("fitz"),
        "pypdf": _has_mod("pypdf"),
        "clients": clients_found,
    }


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        val = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        return default
    return val or default


def ensure_ssh_key(key_path: Path) -> str:
    pub_path = key_path.with_suffix(".pub")
    if not key_path.exists():
        key_path.parent.mkdir(parents=True, exist_ok=True)
        keygen = shutil.which("ssh-keygen") or "ssh-keygen"
        subprocess.run([keygen, "-t", "ed25519", "-N", "", "-C", "dot-omni", "-f", str(key_path)], check=True)
    return pub_path.read_text(encoding="utf-8").strip() if pub_path.exists() else ""


def grab_clipboard() -> tuple[str | None, dict | None]:
    """Read an image screenshot OR plain text from the OS clipboard (zero external Python deps).
    Returns (text_or_none, attachment_dict_or_none).
    """
    system = platform.system()
    if system == "Windows":
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tmp_png = Path(tf.name)
        try:
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing; "
                "if ([System.Windows.Forms.Clipboard]::ContainsImage()) { "
                f"  $img = [System.Windows.Forms.Clipboard]::GetImage(); "
                f"  $img.Save('{str(tmp_png).replace(chr(39), chr(39)*2)}', [System.Drawing.Imaging.ImageFormat]::Png); "
                "  Write-Output '__DOT_OMNI_IMAGE__' "
                "} elseif ([System.Windows.Forms.Clipboard]::ContainsText()) { "
                "  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "  Write-Output ([System.Windows.Forms.Clipboard]::GetText()) "
                "}"
            )
            r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], capture_output=True, text=True, encoding="utf-8", timeout=8)
            out = (r.stdout or "").strip()
            if out == "__DOT_OMNI_IMAGE__" and tmp_png.is_file() and tmp_png.stat().st_size > 0:
                raw = tmp_png.read_bytes()
                return None, {
                    "name": "clipboard.png",
                    "mime_type": "image/png",
                    "size_bytes": len(raw),
                    "data_base64": base64.b64encode(raw).decode("ascii"),
                }
            if out:
                return out, None
        finally:
            tmp_png.unlink(missing_ok=True)
        return None, None

    if system == "Darwin":
        if shutil.which("pngpaste"):
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                tmp_png = Path(tf.name)
            try:
                r = subprocess.run(["pngpaste", str(tmp_png)], capture_output=True, timeout=5)
                if r.returncode == 0 and tmp_png.stat().st_size > 0:
                    raw = tmp_png.read_bytes()
                    return None, {
                        "name": "clipboard.png",
                        "mime_type": "image/png",
                        "size_bytes": len(raw),
                        "data_base64": base64.b64encode(raw).decode("ascii"),
                    }
            finally:
                tmp_png.unlink(missing_ok=True)
        if shutil.which("pbpaste"):
            r = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=5)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip(), None
        return None, None

    # Linux (Wayland / X11)
    if shutil.which("wl-paste"):
        r_img = subprocess.run(["wl-paste", "--type", "image/png"], capture_output=True, timeout=5)
        if r_img.returncode == 0 and r_img.stdout:
            return None, {
                "name": "clipboard.png",
                "mime_type": "image/png",
                "size_bytes": len(r_img.stdout),
                "data_base64": base64.b64encode(r_img.stdout).decode("ascii"),
            }
        r_txt = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, text=True, timeout=5)
        if r_txt.returncode == 0 and r_txt.stdout.strip():
            return r_txt.stdout.strip(), None
    if shutil.which("xclip"):
        r_img = subprocess.run(["xclip", "-selection", "clipboard", "-t", "image/png", "-o"], capture_output=True, timeout=5)
        if r_img.returncode == 0 and r_img.stdout:
            return None, {
                "name": "clipboard.png",
                "mime_type": "image/png",
                "size_bytes": len(r_img.stdout),
                "data_base64": base64.b64encode(r_img.stdout).decode("ascii"),
            }
        r_txt = subprocess.run(["xclip", "-selection", "clipboard", "-o"], capture_output=True, text=True, timeout=5)
        if r_txt.returncode == 0 and r_txt.stdout.strip():
            return r_txt.stdout.strip(), None
    return None, None


def run_setup_wizard(home: Path, cfg_file: Path, cfg: dict) -> int:
    env = detect_environment()
    print("=== dot-omni interactive setup ===")
    print(f"OS: {env['os']} · Python: {env['python']} · Zero required dependencies")
    print(
        "Detected tunnels : "
        + (", ".join(k for k in ("ssh", "tailscale", "cloudflared", "tunnel_client") if env[k]) or "none")
    )
    print(
        "Detected clients : "
        + (", ".join(env["clients"]) or "none")
    )
    print(
        "Optional extras  : "
        + f"Pillow={'yes' if env['pillow'] else 'no'}, PDF={'yes' if (env['pymupdf'] or env['pypdf']) else 'no'}"
    )
    print("")
    print("Choose how ChatGPT Dot will reach your local gateway ($0 API credits):")
    print("  1) Serveo SSH (recommended: $0, permanent reserved subdomain, uses built-in ssh)")
    print("  2) Tailscale Funnel ($0, permanent *.ts.net HTTPS URL)")
    print("  3) Cloudflare Quick Tunnel ($0, no account, temporary trycloudflare.com URL)")
    print("  4) Official OpenAI Secure MCP Tunnel (tunnel-client YAML)")
    print("  5) Local-only (configure tunnel manually later)")

    choice = _ask("Select [1-5]", "1")
    tunnel_cfg: dict = {}
    chatgpt_url_hint = f"https://<your-tunnel-host>/dot/mcp/{cfg['dot_secret_path']}"

    if choice == "1":
        key_path = Path.home() / ".ssh" / "id_ed25519"
        pub = ensure_ssh_key(key_path)
        print("\nStep A: Add this SSH public key at https://console.serveo.net/keys (free login):")
        print(f"   {pub}")
        print("Step B: Reserve a short subdomain at https://console.serveo.net/domains -> + Add domain.")
        open_ans = _ask("Open console.serveo.net in your browser now? [Y/n]", "Y")
        if open_ans.lower() not in ("n", "no", "0", "false"):
            try:
                webbrowser.open("https://console.serveo.net/keys")
            except Exception:
                pass
        sub = _ask("Your reserved Serveo subdomain (e.g. mydot)", "mydot")
        sub_full = sub if "." in sub else f"{sub}.serveousercontent.com"
        tunnel_cfg = {
            "mode": "serveo",
            "serveo": sub_full,
            "ssh_key": str(key_path),
            "public_base_url": f"https://{sub_full}",
        }
        chatgpt_url_hint = f"https://{sub_full}/dot/mcp/{cfg['dot_secret_path']}"
    elif choice == "2":
        ts_host = _ask("Your Tailscale Funnel hostname (optional, e.g. mypc.tail123.ts.net)", "")
        tunnel_cfg = {"mode": "tailscale", **({"public_base_url": f"https://{ts_host}"} if ts_host else {})}
        chatgpt_url_hint = f"https://{ts_host or '<your-machine>.<tailnet>.ts.net'}/dot/mcp/{cfg['dot_secret_path']}"
    elif choice == "3":
        tunnel_cfg = {"mode": "cloudflared"}
        chatgpt_url_hint = f"https://<printed-trycloudflare-host>/dot/mcp/{cfg['dot_secret_path']}"
    elif choice == "4":
        yaml_path = _ask("Path to tunnel-client.yaml", "tunnel-client.yaml")
        tunnel_cfg = {"mode": "openai-tunnel", "openai_tunnel": yaml_path}
        chatgpt_url_hint = "Select Connection -> Tunnel in ChatGPT Plugins"

    dot_only_ans = _ask("Enable Dot-only quota guardrail (pure_reasoning, never spends shared Codex/GPT Work quota)? [Y/n]", "Y")
    cfg["dot_only_mode"] = dot_only_ans.lower() not in ("n", "no", "0", "false")
    if tunnel_cfg:
        cfg["tunnel"] = tunnel_cfg
    cfg.setdefault("attachment_retention_days", 7)
    cfg.setdefault("workspace_roots", [])
    cfg_file.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

    print("\n=== Setup saved! ===")
    print(f"Config           : {cfg_file}")
    print(f"Dashboard        : http://{cfg['host']}:{cfg['port']}/")
    print(f"ChatGPT MCP URL  : {chatgpt_url_hint}")
    print("Authentication   : None")
    print("\nNext steps:")
    print("  1) Start gateway + tunnel + open Dashboard:  python -m dot_omni start")
    print("  2) (Optional) Install OS autostart        :  python -m dot_omni autostart install")
    print("  3) Add plugin in ChatGPT -> Plugins -> Add custom MCP server (Auth: None)")
    print("  4) Copy the 1-time Dot Boot Prompt from http://127.0.0.1:8765/ and send it to Dot")
    print("  5) Connect your favorite clients          :  python -m dot_omni connect claude-desktop --write")
    return 0


def _repo_root() -> str:
    return str(Path(__file__).resolve().parent.parent)


def client_snippet(target: str, cfg: dict) -> dict | str:
    py = sys.executable or "python"
    base = f"http://{cfg['host']}:{cfg['port']}"
    mcp_entry = {
        "command": py,
        "args": ["-m", "dot_omni", "mcp-stdio"],
        "env": {"PYTHONPATH": _repo_root(), "PYTHONUTF8": "1"},
    }
    if target in ("claude-desktop", "cursor", "windsurf", "orca", "cline"):
        return {"mcpServers": {"chatgpt-dot": mcp_entry}}
    if target == "claude-code":
        return f"claude mcp add --transport http chatgpt-dot {base}/mcp"
    if target == "codex":
        return f'[mcp_servers.chatgpt-dot]\nurl = "{base}/mcp"\n'
    if target == "bb":
        return {
            "bb_dot_launcher_cmd": "python -m dot_omni init-bb",
            "streamable_http_mcp": f"{base}/mcp",
        }
    if target == "openai-sdk":
        return (
            "from openai import OpenAI\n"
            f'client = OpenAI(base_url="{base}/v1", api_key="{cfg.get("api_key", "<api_key>")}")\n'
            'resp = client.chat.completions.create(model="dot-reasoning", messages=[{"role": "user", "content": "Hello Dot"}])\n'
            "print(resp.choices[0].message.content)\n"
        )
    return {
        "streamable_http_mcp": f"{base}/mcp",
        "openai_base_url": f"{base}/v1",
        "claude_code_cmd": f"claude mcp add --transport http chatgpt-dot {base}/mcp",
        "codex_toml": f'[mcp_servers.chatgpt-dot]\nurl = "{base}/mcp"',
        "stdio_mcp": mcp_entry,
    }


def _print_snippet(snippet: dict | str) -> None:
    if isinstance(snippet, str):
        print(snippet)
    else:
        print(json.dumps(snippet, indent=2, ensure_ascii=False))


def connect_client(target: str, cfg: dict, *, write: bool = False) -> int:
    snippet = client_snippet(target, cfg)
    if not write:
        _print_snippet(snippet)
        return 0

    if target == "claude-code":
        claude_bin = shutil.which("claude")
        url = f"http://{cfg['host']}:{cfg['port']}/mcp"
        if claude_bin:
            r = subprocess.run([claude_bin, "mcp", "add", "--transport", "http", "chatgpt-dot", url], capture_output=True, text=True)
            if r.returncode == 0:
                print(f"Registered `chatgpt-dot` ({url}) in Claude Code.")
                return 0
        print("Run this command in your shell to connect Claude Code:")
        print(f"  claude mcp add --transport http chatgpt-dot {url}")
        return 0

    if target == "codex":
        dest = Path.home() / ".codex" / "config.toml"
        dest.parent.mkdir(parents=True, exist_ok=True)
        existing = dest.read_text(encoding="utf-8-sig") if dest.exists() else ""
        if "[mcp_servers.chatgpt-dot]" in existing:
            print(f"`chatgpt-dot` is already configured in {dest}.")
            return 0
        if existing:
            dest.with_suffix(".toml.bak").write_text(existing, encoding="utf-8")
        sep = "\n\n" if existing and not existing.endswith("\n\n") else ""
        dest.write_text(existing + sep + str(snippet), encoding="utf-8")
        print(f"Appended [mcp_servers.chatgpt-dot] to {dest} (backup saved alongside).")
        return 0

    dest: Path | None = None
    if target == "claude-desktop":
        if os.name == "nt":
            dest = Path(os.environ.get("APPDATA") or (Path.home() / "AppData/Roaming")) / "Claude" / "claude_desktop_config.json"
        elif sys.platform == "darwin":
            dest = Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"
        else:
            dest = Path.home() / ".config/Claude/claude_desktop_config.json"
    elif target == "cursor":
        dest = Path.home() / ".cursor" / "mcp.json"
    elif target == "windsurf":
        dest = Path.home() / ".codeium" / "windsurf" / "mcp_config.json"
    else:
        print(f"--write is supported for claude-desktop, claude-code, cursor, windsurf, and codex. Copy this config manually:\n")
        _print_snippet(snippet)
        return 0

    dest.parent.mkdir(parents=True, exist_ok=True)
    existing_json: dict = {}
    if dest.exists():
        raw = dest.read_text(encoding="utf-8-sig")
        dest.with_suffix(dest.suffix + ".bak").write_text(raw, encoding="utf-8")
        if raw.strip():
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                existing_json = parsed
    assert isinstance(snippet, dict)
    existing_json.setdefault("mcpServers", {})["chatgpt-dot"] = snippet["mcpServers"]["chatgpt-dot"]
    dest.write_text(json.dumps(existing_json, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Updated {dest} (backup saved alongside). Restart {target} to load `chatgpt-dot`.")
    return 0


def autostart_status_text(task_name: str = "DotOmni") -> str:
    system = platform.system()
    if system == "Windows":
        names = list(dict.fromkeys([task_name, "DotOmni"]))
        for name in names:
            if not name:
                continue
            r = subprocess.run(["schtasks", "/Query", "/TN", name], capture_output=True, text=True)
            if r.returncode == 0:
                return f"INSTALLED (Windows Scheduled Task '{name}')"
        return "NOT INSTALLED (run `dot-omni autostart install`)"
    if system == "Darwin":
        plist = Path.home() / "Library/LaunchAgents/io.dot-omni.agent.plist"
        return f"INSTALLED ({plist})" if plist.exists() else "NOT INSTALLED"
    unit = Path.home() / ".config/systemd/user/dot-omni.service"
    return f"INSTALLED ({unit})" if unit.exists() else "NOT INSTALLED"


def manage_autostart(action: str, home: Path, cfg: dict) -> int:
    system = platform.system()
    py = sys.executable or "python"
    repo_root = _repo_root()
    log_file = home / "dot-omni-up.log"

    if system == "Windows":
        task_name = str(cfg.get("autostart_task_name") or "DotOmni")
        launcher = home / "run-dot-omni-autostart.cmd"
        if action == "status":
            print(autostart_status_text(task_name))
            return 0
        if action == "uninstall":
            subprocess.run(["schtasks", "/Delete", "/TN", task_name, "/F"], capture_output=True, text=True)
            print(f"Removed Windows Scheduled Task '{task_name}'.")
            return 0
        mode_cmd = f'"{py}" -B -X utf8 -m dot_omni up' if cfg.get("tunnel") else f'"{py}" -B -X utf8 -m dot_omni serve'
        launcher.write_text(
            f'@echo off\r\nchcp 65001 >nul\r\ncd /d "{repo_root}"\r\nset "PYTHONPATH={repo_root};%PYTHONPATH%"\r\n{mode_cmd} >> "{log_file}" 2>&1\r\n',
            encoding="utf-8",
        )
        ps = (
            f'$a = New-ScheduledTaskAction -Execute "cmd.exe" -Argument \'/c "{launcher}"\'; '
            f'$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; '
            f'$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries '
            f'-ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1); '
            f'Register-ScheduledTask -TaskName "{task_name}" -Action $a -Trigger $t -Settings $s -Force | Out-Null'
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
        print(f"Installed Windows logon task '{task_name}' (launcher: {launcher}, log: {log_file}).")
        print(f"Start now: schtasks /Run /TN {task_name}")
        return 0

    if system == "Darwin":
        plist = Path.home() / "Library/LaunchAgents/io.dot-omni.agent.plist"
        if action == "status":
            print(autostart_status_text())
            return 0
        if action == "uninstall":
            subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
            plist.unlink(missing_ok=True)
            print(f"Removed {plist}")
            return 0
        subcmd = "up" if cfg.get("tunnel") else "serve"
        plist.parent.mkdir(parents=True, exist_ok=True)
        x_root = xml_escape(repo_root)
        x_py = xml_escape(py)
        x_log = xml_escape(str(log_file))
        plist.write_text(
            f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>io.dot-omni.agent</string>
  <key>WorkingDirectory</key><string>{x_root}</string>
  <key>EnvironmentVariables</key><dict><key>PYTHONPATH</key><string>{x_root}</string></dict>
  <key>ProgramArguments</key><array><string>{x_py}</string><string>-B</string><string>-m</string><string>dot_omni</string><string>{subcmd}</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>{x_log}</string>
  <key>StandardErrorPath</key><string>{x_log}</string>
</dict></plist>
""",
            encoding="utf-8",
        )
        print(f"Wrote {plist}. Load now: launchctl load -w {plist}")
        return 0

    unit = Path.home() / ".config/systemd/user/dot-omni.service"
    if action == "status":
        print(autostart_status_text())
        return 0
    if action == "uninstall":
        subprocess.run(["systemctl", "--user", "disable", "--now", "dot-omni.service"], capture_output=True)
        unit.unlink(missing_ok=True)
        print(f"Removed {unit}")
        return 0
    subcmd = "up" if cfg.get("tunnel") else "serve"
    unit.parent.mkdir(parents=True, exist_ok=True)
    sd_root = repo_root.replace("\\", "\\\\").replace('"', '\\"')
    sd_py = py.replace("\\", "\\\\").replace('"', '\\"')
    unit.write_text(
        f"[Unit]\nDescription=dot-omni ChatGPT Dot MCP Gateway\nAfter=network-online.target\n\n"
        f'[Service]\nWorkingDirectory="{sd_root}"\nEnvironment="PYTHONPATH={sd_root}"\n'
        f'ExecStart="{sd_py}" -B -m dot_omni {subcmd}\nRestart=always\nRestartSec=3\n\n'
        f"[Install]\nWantedBy=default.target\n",
        encoding="utf-8",
    )
    print(f"Wrote {unit}. Enable now: systemctl --user enable --now dot-omni.service")
    return 0
