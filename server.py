#!/usr/bin/env python3
"""
Remote Control Server (Linux / Wayland, via ydotool)
-----------------------------------------------------
Runs on your LAPTOP. Listens for commands from your phone's browser
over WebSocket (local WiFi network) and simulates mouse/keyboard
input using `ydotool`.

SETUP (one-time, confirmed working on Ubuntu/GNOME/Wayland):
  1. Build ydotool from source (distro packages are often too old / missing
     the daemon binary):
       sudo apt install -y git cmake build-essential \
         libboost-program-options-dev scdoc pkg-config libudev-dev libevdev-dev
       git clone https://github.com/ReimuNotMoe/ydotool.git
       cd ydotool && mkdir build && cd build
       cmake .. && make -j$(nproc)
       sudo make install

  2. Make sure the uinput kernel module is loaded (once per boot, or
     persist with /etc/modules-load.d/uinput.conf):
       sudo modprobe uinput

  3. EVERY TIME before running this server, start the daemon with a fixed
     socket path and open its permissions so this script doesn't need root:
       sudo ydotoold -p /tmp/.ydotool_socket &
       sudo chmod 666 /tmp/.ydotool_socket

     Sanity check it works:
       YDOTOOL_SOCKET=/tmp/.ydotool_socket ydotool mousemove -x 50 -y 50

  4. Install Python deps:
       pip install websockets --break-system-packages

  5. Run this server (as your normal user, no sudo needed once step 3's
     chmod has been done):
       python3 server.py

  6. The server prints the laptop's local IP — enter that IP into the
     "remote.html" page loaded on your phone's browser (see that file's
     comments for how to serve it), and tap Connect.

SECURITY NOTE:
  This opens a WebSocket with NO authentication on your local network.
  Anyone on your WiFi could connect and control your mouse/keyboard.
  Fine for a home network you trust; do NOT run this on public WiFi
  without adding the token check already built in below (set REMOTE_TOKEN).
"""

import asyncio
import json
import subprocess
import socket
import os

import websockets

# Optional shared secret. If set, the phone must send this token on connect.
REMOTE_TOKEN = os.environ.get("REMOTE_TOKEN", "")

PORT = 8765

# ydotoold must be running with its socket at this path before this server
# starts, e.g.:
#   sudo ydotoold -p /tmp/.ydotool_socket &
#   sudo chmod 666 /tmp/.ydotool_socket
YDOTOOL_SOCKET = "/tmp/.ydotool_socket"
YDOTOOL_ENV = {**os.environ, "YDOTOOL_SOCKET": YDOTOOL_SOCKET}

# ydotool key names for special keys sent from the phone's on-screen controls
SPECIAL_KEYS = {
    "enter": "28:1 28:0",
    "backspace": "14:1 14:0",
    "space": "57:1 57:0",
    "tab": "15:1 15:0",
    "escape": "1:1 1:0",
    "up": "103:1 103:0",
    "down": "108:1 108:0",
    "left": "105:1 105:0",
    "right": "106:1 106:0",
}


def run(cmd: list[str]):
    try:
        subprocess.run(cmd, check=True, capture_output=True, env=YDOTOOL_ENV)
    except FileNotFoundError:
        print("ERROR: ydotool not found. Install it first (see top of this file).")
    except subprocess.CalledProcessError as e:
        print(f"ydotool error: {e.stderr.decode(errors='ignore')}")


def move_mouse(dx: int, dy: int):
    # Relative movement (no -a flag). Matches the confirmed working syntax:
    #   ydotool mousemove -x <dx> -y <dy>
    run(["ydotool", "mousemove", "-x", str(dx), "-y", str(dy)])


def click_mouse(button: str = "left"):
    # ydotool click codes: 0x40 left, 0x41 right (varies by version)
    code = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}.get(button, "0xC0")
    run(["ydotool", "click", code])


def scroll(dy: int):
    run(["ydotool", "mousemove", "--wheel", "--", "0", str(dy)])


def type_text(text: str):
    if text:
        run(["ydotool", "type", "--", text])


def press_key(name: str):
    codes = SPECIAL_KEYS.get(name)
    if codes:
        run(["ydotool", "key"] + codes.split())


async def handle_client(websocket):
    if REMOTE_TOKEN:
        try:
            first = await asyncio.wait_for(websocket.recv(), timeout=5)
            msg = json.loads(first)
            if msg.get("token") != REMOTE_TOKEN:
                await websocket.close(reason="bad token")
                return
        except Exception:
            await websocket.close(reason="auth failed")
            return

    print(f"Phone connected: {websocket.remote_address}")
    try:
        async for raw in websocket:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            action = msg.get("action")

            if action == "move":
                move_mouse(int(msg.get("dx", 0)), int(msg.get("dy", 0)))
            elif action == "click":
                click_mouse(msg.get("button", "left"))
            elif action == "scroll":
                scroll(int(msg.get("dy", 0)))
            elif action == "type":
                type_text(msg.get("text", ""))
            elif action == "key":
                press_key(msg.get("name", ""))
            elif action == "ping":
                await websocket.send(json.dumps({"pong": True}))
    except websockets.exceptions.ConnectionClosed:
        pass
    finally:
        print(f"Phone disconnected: {websocket.remote_address}")


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


async def main():
    ip = local_ip()
    print("=" * 50)
    print("Remote Control Server running")
    print(f"  Laptop IP : {ip}")
    print(f"  Port      : {PORT}")
    print(f"  Connect phone to: ws://{ip}:{PORT}")
    if REMOTE_TOKEN:
        print("  Token auth: ENABLED")
    else:
        print("  Token auth: disabled (set REMOTE_TOKEN env var to enable)")
    print("=" * 50)

    async with websockets.serve(handle_client, "0.0.0.0", PORT):
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    asyncio.run(main())
