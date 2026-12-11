from flask import Flask, jsonify
from flask_cors import CORS
import json
import psutil
import socket
import time
import requests
import threading
from datetime import datetime, timezone
import subprocess
import sys
import os
import logging
from logging.handlers import RotatingFileHandler

app = Flask(__name__)
CORS(app)

# =====================
# LOGGING SETUP
# =====================
# 5MB x 5 backups = 25MB cap per PC. Running as a Windows service (R1's NSSM watchdog) has no
# visible console, so a log file isn't optional there - without one, a crash hours into a run
# would leave nothing to diagnose it from. RotatingFileHandler caps total disk use so a service
# running for weeks doesn't grow this file forever, the way an unbounded handler would.
LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent.log")


def setup_logging():
    log_format  = "%(asctime)s [%(levelname)s] %(message)s"
    date_format = "%Y-%m-%d %H:%M:%S"
    formatter = logging.Formatter(log_format, date_format)
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    file_handler = RotatingFileHandler(LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    import builtins
    def logged_print(*args, **kwargs):
        msg = " ".join(str(a) for a in args)
        logging.info(msg)
    builtins.print = logged_print

setup_logging()

if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr.encoding != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# =====================
# CONFIG
# =====================
# Backend address: written in backend_url.txt next to this file (one line, e.g. https://crms-backend.onrender.com)
_URL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend_url.txt")
BACKEND_BASE_URL   = (open(_URL_FILE, encoding="utf-8").read().strip() if os.path.exists(_URL_FILE) else "http://localhost:8000").rstrip("/")
REGISTER_URL       = f"{BACKEND_BASE_URL}/register_node"
HEARTBEAT_URL      = f"{BACKEND_BASE_URL}/agent/heartbeat"
HEARTBEAT_INTERVAL = 30  # seconds

# ---------- RESOURCE POOL ----------
# Joining the pool, device key, sandboxed jobs/workspaces and pooled storage live in
# pool_runtime.py. Requesters get a slice of this PC's resources, never its desktop.
import pool_runtime as pool
_HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND_BASE_URL, NODE_NAME = pool.setup()
BACKEND_BASE_URL = BACKEND_BASE_URL or "http://localhost:8000"
pool.BACKEND = BACKEND_BASE_URL
REGISTER_URL = f"{BACKEND_BASE_URL}/register_node"
HEARTBEAT_URL = f"{BACKEND_BASE_URL}/agent/heartbeat"
API = pool.API          # requests session that carries this device's key
# The previous group's Hyper-V VM flow is only used if you create an empty file
# "use_hyperv_vms.txt" next to agent.py (it needs Hyper-V, a prepared VM and admin rights).
USE_HYPERV_VMS = os.path.exists(os.path.join(_HERE, "use_hyperv_vms.txt"))


# ---------- VM CONFIG ----------
# Defines all VMs this machine manages.
# Each VM has its own HTTP port so both can run simultaneously.
VM_CONFIGS = {
    "windows_10": {
        "name":               "windows_10",
        "username":           "student",
        "rdp_port":           3389,
        "agent_server_path":  r"C:\VM_Project\agent_server.py",
        "http_port":          8000,
        "host_dir":           r"C:\VM_Project_Host",
    },
    "windows_10.2": {
        "name":               "windows_10.2",
        "username":           "student",
        "rdp_port":           3389,
        "agent_server_path":  r"C:\VM_Project\agent_server.py",
        "http_port":          8001,
        "host_dir":           r"C:\VM_Project_Host",
    },
}

# ---------- TASK TO VM MAPPING ----------
# Agent reads task_name from backend payload and picks the correct VM.
# Add or change task names here as needed.
TASK_VM_MAP = {
    # VM windows_10 tasks
    "dev_cpp":          "windows_10",
    "ubuntu":           "windows_10",
    "anylogic":         "windows_10",
    "vs_code":          "windows_10",
    "visual_studio":    "windows_10",
    "android_studio":   "windows_10",

    # VM windows_10.2 tasks
    "oracle":           "windows_10.2",
    "sumo":             "windows_10.2",
}

# Default VM if task_name not found in TASK_VM_MAP
DEFAULT_VM = "windows_10"

# VM passwords are never written in this file. Each PC keeps its own in vm_credentials.json
# (not committed, not part of the download) - see vm_credentials.example.json.
VM_CREDENTIALS_FILE = os.path.join(_HERE, "vm_credentials.json")


def load_vm_password(vm_name):
    """This PC's password for one VM, or None if it has not been set."""
    try:
        with open(VM_CREDENTIALS_FILE, encoding="utf-8-sig") as f:   # -sig: Notepad may add a BOM
            password = json.load(f).get(vm_name)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, AttributeError) as e:
        print(f"[agent.py] Could not read vm_credentials.json: {type(e).__name__}")
        return None
    return password if isinstance(password, str) and password else None

# =====================
# RUNTIME STATE
# Tracks all active VM sessions simultaneously
# =====================
_state_lock = threading.Lock()
_active_vms = {}  # { "windows_10": {"ip": "x.x.x.x", "proc": <http_proc>, "task_id": 7} }
_vm_locks = {}    # one per VM: starting and tearing down never overlap


def vm_lock(vm_name):
    with _state_lock:
        return _vm_locks.setdefault(vm_name, threading.Lock())


def task_is_live(task_id):
    """False once the website has stopped, failed or deleted the task. A network problem
    counts as live, so a short outage never wipes a student's session."""
    try:
        r = API.get(f"{BACKEND_BASE_URL}/agent/tasks/{task_id}/status",
                    params={"pc_name": NODE_NAME}, timeout=15)
        if r.status_code == 404:
            return False
        return r.status_code != 200 or r.json().get("status") in ("allocated", "starting", "running")
    except Exception:
        return True


def report_vm_error(task_id, reason):
    print(f"[agent.py] ERROR: {reason}")
    try:
        API.post(f"{BACKEND_BASE_URL}/agent/tasks/{task_id}/error",
                 json={"reason": reason, "pc_name": NODE_NAME}, timeout=10)
    except Exception as e:
        print(f"[agent.py] WARNING: Could not report the error: {e}")


def end_vm_session(vm_name, task_id):
    """Close one session's VM. Does nothing if the VM no longer belongs to that task."""
    with vm_lock(vm_name):
        _close_vm(vm_name, task_id)


def _close_vm(vm_name, task_id):
    with _state_lock:
        info = _active_vms.get(vm_name)
        if not info or info["task_id"] != task_id:
            return False
        _active_vms.pop(vm_name)

    print(f"[agent.py] Session ended for task {task_id}. Cleaning up...")
    stop_http_server(info["proc"], vm_name)

    # Restore VM to clean snapshot (removes student files, keeps tools)
    print(f"[agent.py] Restoring VM '{vm_name}' to CleanState snapshot...")
    subprocess.run([
        "powershell", "-Command",
        f"Restore-VMSnapshot -VMName '{vm_name}' -Name 'CleanState' -Confirm:$false"
    ])
    print(f"[agent.py] VM '{vm_name}' restored to clean state.")

    subprocess.run([
        "powershell", "-Command",
        f"Stop-VM -Name '{vm_name}' -Force"
    ])
    print(f"[agent.py] VM '{vm_name}' stopped.")
    return True


def watch_vm_session(vm_name, task_id, ends_at):
    """Closes the VM when the session's time is up or the website ends it early."""
    while True:
        time.sleep(5)
        with _state_lock:
            info = _active_vms.get(vm_name)
        if not info or info["task_id"] != task_id:
            return
        if ends_at and time.time() >= ends_at:
            end_vm_session(vm_name, task_id)
            notify_backend_stop(task_id)
            return
        if not task_is_live(task_id):
            end_vm_session(vm_name, task_id)
            return


# =====================
# UTILS
# =====================
def get_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return socket.gethostbyname(socket.gethostname())


# =====================
# METRICS
# =====================
def get_host_metrics():
    cpu_used = psutil.cpu_percent(interval=1)
    memory   = psutil.virtual_memory()
    disk     = pool.disk_usage()
    return {
        "hostname": NODE_NAME,
        "ip":       get_ip(),
        "cpu":      {"used_percent": cpu_used},
        "memory":   {
            "total": memory.total,
            "used":  memory.used,
            "free":  memory.available,
        },
        "storage":  {
            "total": disk.total,
            "used":  disk.used,
            "free":  disk.free,
        },
    }


def build_payload():
    return {
        "timestamp": str(datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
        "host":      get_host_metrics(),
        "hardware":  pool.hardware_info(),
    }


# =====================
# REGISTER NODE
# =====================
def register_node():
    """Returns (ok, retryable). retryable=False means trying again won't help (e.g. a bad
    device key) - the caller should stop looping instead of burning through its retries."""
    try:
        payload = {
            "name":         NODE_NAME,
            "total_cores":  psutil.cpu_count(),
            "total_ram_mb": psutil.virtual_memory().total / (1024 * 1024),
            "hardware":     pool.hardware_info(),
        }
        # Render's free backend sleeps; the first request can take about a minute to wake it.
        r = API.post(REGISTER_URL, json=payload, timeout=90)
        if r.status_code == 200 and "registered" in r.text:
            pool.apply_settings(r.json().get("settings"))
            print(f"[SUCCESS] Node {payload['name']} registered with {BACKEND_BASE_URL}")
            return True, False
        print(f"[FAILED] Register failed: HTTP {r.status_code} from {REGISTER_URL}: {r.text[:200]}")
        if r.status_code == 401:
            print("         This PC needs a device key: delete device_key.txt and join again from the website.")
            return False, False
        print("         Is backend_url.txt exactly your crms-backend address from Render?")
    except Exception as e:
        # The common case on a free Render backend that's been asleep for 15+ minutes: the
        # first few requests get a connection error or timeout while it wakes up, not a slow
        # success - this is expected, not a misconfiguration, so it's worth retrying patiently.
        print(f"[FAILED] Register failed: {e} (normal if the backend has been asleep - it wakes on its own)")
    return False, True


# =====================
# HEARTBEAT LOOP
# =====================
def heartbeat_loop():
    while True:
        try:
            r = API.post(HEARTBEAT_URL, json=build_payload(), timeout=60)
            if r.status_code == 200:
                pool.apply_settings(r.json().get("settings"))
                state = "PAUSED by owner" if pool.SETTINGS.get("paused") else f"sandbox: {pool.SANDBOX}"
                print(f"Heartbeat sent ({datetime.now().strftime('%H:%M:%S')}) - {state}")
            elif r.status_code == 404 and "not registered" in r.text:
                print("Heartbeat refused: node not registered - registering again")
                register_node()
            else:
                print(f"Heartbeat FAILED: HTTP {r.status_code} from {HEARTBEAT_URL} - check backend_url.txt")
        except Exception as e:
            print(f"Heartbeat failed: {e}")
        time.sleep(HEARTBEAT_INTERVAL)


# =====================
# FLASK ENDPOINTS
# =====================

@app.route("/agent_health", methods=["GET"])
def agent_health():
    return jsonify({
        "status":   "running",
        "hostname": NODE_NAME,
        "ip":       get_ip(),
    })


@app.route("/status", methods=["GET"])
def status():
    with _state_lock:
        vms = dict(_active_vms)

    host_ip  = get_ip()
    sessions = {}
    for vm_name, info in vms.items():
        cfg  = VM_CONFIGS.get(vm_name, {})
        port = cfg.get("http_port", 8000)
        sessions[vm_name] = {
            "vm_ip":       info["ip"],
            "link":        f"http://{host_ip}:{port}/index.html",
            "http_server": "running" if info["proc"] and info["proc"].poll() is None else "stopped",
        }

    return jsonify({
        "agent":       "running",
        "hostname":    NODE_NAME,
        "host_ip":     host_ip,
        "sessions":    sessions if sessions else "no active sessions",
        "managed_vms": list(VM_CONFIGS.keys()),
        "task_map":    TASK_VM_MAP,
    })


@app.route("/vm_ip", methods=["GET"])
def vm_ip_endpoint():
    from flask import request as freq
    vm_name = freq.args.get("vm", DEFAULT_VM)
    with _state_lock:
        info = _active_vms.get(vm_name)
    if info:
        return jsonify({"ip": info["ip"]})
    # Fall back to first active VM
    with _state_lock:
        if _active_vms:
            first = list(_active_vms.values())[0]
            return jsonify({"ip": first["ip"]})
    return jsonify({"error": "No active VM session"}), 404


# =====================
# VM HELPERS
# =====================
def resolve_vm_name(task_name):
    """
    Looks up task_name in TASK_VM_MAP to find which VM to start.
    Falls back to DEFAULT_VM if task_name not found.
    """
    if task_name and task_name in TASK_VM_MAP:
        vm_name = TASK_VM_MAP[task_name]
        print(f"[agent.py] Task '{task_name}' mapped to VM '{vm_name}'")
        return vm_name
    print(f"[agent.py] Task '{task_name}' not in TASK_VM_MAP. Using default VM '{DEFAULT_VM}'")
    return DEFAULT_VM


def get_vm_ip(vm_name):
    """
    Waits for VM to get a LAN IP.
    Prefers LAN IP (192.168.x.x) over internal Hyper-V IP (172.x.x.x).
    """
    max_wait = 60
    waited   = 0
    while waited < max_wait:
        output = subprocess.check_output([
            "powershell", "-Command",
            f"(Get-VMNetworkAdapter -VMName '{vm_name}').IPAddresses"
        ]).decode().strip()

        ips = [ip for ip in output.split() if "." in ip and not ip.startswith("169.")]

        for ip in ips:
            if not ip.startswith("172."):
                return ip

        if ips:
            return ips[0]

        time.sleep(3)
        waited += 3

    raise Exception(f"IP not found for VM '{vm_name}' after 60 seconds")


def start_agent_server_on_vm(vm_ip, cfg):
    """Uses WinRM to start agent_server.py on the VM."""
    username   = cfg["username"]
    password   = cfg["password"]
    agent_path = cfg["agent_server_path"]

    print(f"[agent.py] Starting agent_server.py on VM ({vm_ip})...")

    quoted = password.replace("'", "''")
    ps = (
        f"$pw  = ConvertTo-SecureString '{quoted}' -AsPlainText -Force; "
        f"$cred = New-Object PSCredential('{username}', $pw); "
        f"Invoke-Command -ComputerName {vm_ip} -Credential $cred "
        f"-ScriptBlock {{ Start-Process python "
        f"-ArgumentList '{agent_path}' -WindowStyle Hidden }}"
    )

    result = subprocess.run(
        ["powershell", "-Command", ps],
        capture_output=True, text=True
    )

    if result.returncode != 0:
        print(f"[agent.py] WARNING: Could not auto-start agent_server.py on VM.")
        print(f"           Stderr: {result.stderr.strip()}")
    else:
        print("[agent.py] agent_server.py started on VM successfully.")

    time.sleep(4)


def start_http_server(vm_name, cfg):
    """Starts HTTP server for a specific VM on its configured port."""
    port     = cfg["http_port"]
    host_dir = cfg["host_dir"]

    print(f"[agent.py] Starting HTTP server for {vm_name} on port {port}...")

    proc = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port)],
        cwd=host_dir,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    time.sleep(1)
    print(f"[agent.py] HTTP server running on port {port}")
    return proc


def stop_http_server(proc, vm_name=""):
    if proc:
        try:
            proc.terminate()
            print(f"[agent.py] HTTP server stopped for {vm_name}.")
        except Exception as e:
            print(f"[agent.py] HTTP server stop error: {e}")


def notify_backend_stop(task_id):
    """Notifies backend that task is complete so it frees the node."""
    try:
        stop_url = f"{BACKEND_BASE_URL}/agent/tasks/{task_id}/stop"
        API.post(stop_url, json={"task_id": task_id, "pc_name": NODE_NAME}, timeout=10)
        print(f"[agent.py] Backend notified: task {task_id} stopped.")
    except Exception as e:
        print(f"[agent.py] WARNING: Could not notify backend: {e}")


# =====================
# TASK HANDLER
# =====================
def _boot_vm(task_id, vm_name, cfg):
    """Boots the VM, gives it a fresh password and tells the server. True on success."""
    # 1. Boot the VM from its clean snapshot, so the stored password is the one in force
    #    even if an earlier session ended without restoring it
    subprocess.run([
        "powershell", "-Command",
        f"Restore-VMSnapshot -VMName '{vm_name}' -Name 'CleanState' -Confirm:$false"
    ])
    subprocess.run([
        "powershell", "-Command",
        f"Start-VM -Name '{vm_name}'"
    ], check=True)

    # 2. Get VM LAN IP
    vm_ip = get_vm_ip(vm_name)
    print(f"[agent.py] VM IP: {vm_ip}")

    # 3. Start HTTP server for this VM
    http_proc = start_http_server(vm_name, cfg)

    # 4. Store in active sessions
    with _state_lock:
        _active_vms[vm_name].update(ip=vm_ip, proc=http_proc)

    # 5. Start agent_server.py on VM via WinRM
    start_agent_server_on_vm(vm_ip, cfg)

    # Give this session its own password. Restoring the snapshot afterwards undoes it.
    session_password = pool.new_vm_password()
    if not pool.set_vm_password(vm_ip, cfg["username"], cfg["password"], session_password):
        report_vm_error(task_id, f"Could not set a new password on VM '{vm_name}', so the session was not started")
        return False

    # 6. Build browser link
    host_ip     = get_ip()
    browser_url = f"http://{host_ip}:{cfg['http_port']}/index.html"
    print(f"[agent.py] Browser URL: {browser_url}")

    # 7. Send payload to backend
    payload = {
        "mode":      "remote",
        "pc_name":   NODE_NAME,
        "hostname":  vm_name,
        "ip":        vm_ip,
        "username":  cfg["username"],
        "password":  session_password,
        "port":      cfg["rdp_port"],
        "link":      browser_url,
    }
    r = API.post(f"{BACKEND_BASE_URL}/agent/tasks/{task_id}/ready", json=payload, timeout=10)
    if r.status_code != 200:
        print(f"[agent.py] Server did not accept the session (HTTP {r.status_code}); closing it")
        return False
    print(f"[agent.py] VM info + link sent to backend: {browser_url}")
    return True


# =====================
# MAIN TASK HANDLER
# =====================
def start_vm_for_task(task_id, duration, mode, task_name=None, cores=1, ram_mb=2048, disk_mb=3072, vm_slot=None):

    ready_url = f"{BACKEND_BASE_URL}/agent/tasks/{task_id}/ready"

    # ======================================================
    # REMOTE MODE
    # Agent picks VM based on task_name from TASK_VM_MAP.
    # ======================================================
    # Remote = a sandboxed workspace that uses a slice of this PC (not its desktop)
    if mode == "remote" and not USE_HYPERV_VMS:
        pool.start_workspace(task_id, duration or 60, float(cores or 1), float(ram_mb or 2048), float(disk_mb or 3072))
        return

    if mode == "remote":

        # The server picks the VM slot; an older server sends none, so map the task name here.
        # Only names from VM_CONFIGS are ever used: they go into PowerShell commands.
        vm_name = vm_slot or resolve_vm_name(task_name)
        cfg     = VM_CONFIGS.get(vm_name)

        if not cfg:
            report_vm_error(task_id, f"VM '{vm_name}' is not set up on this PC")
            return

        password = load_vm_password(vm_name)
        if not password:
            report_vm_error(task_id, f"No password for VM '{vm_name}' in vm_credentials.json on this PC")
            return
        cfg = {**cfg, "password": password}

        with vm_lock(vm_name):
            with _state_lock:
                previous = _active_vms.get(vm_name)
            if previous:
                if task_is_live(previous["task_id"]):
                    report_vm_error(task_id, f"VM '{vm_name}' is still in use by another session")
                    return
                _close_vm(vm_name, previous["task_id"])

            print(f"[agent.py] Starting VM '{vm_name}' for task '{task_name}' (task_id: {task_id})")
            with _state_lock:
                _active_vms[vm_name] = {"ip": None, "proc": None, "task_id": task_id}
            try:
                ready = _boot_vm(task_id, vm_name, cfg)
            except Exception as e:
                report_vm_error(task_id, f"Could not start VM '{vm_name}': {type(e).__name__}")
                ready = False
            if not ready:
                _close_vm(vm_name, task_id)
                return

        ends_at = time.time() + duration * 60 if duration else None
        threading.Thread(target=watch_vm_session, args=(vm_name, task_id, ends_at), daemon=True).start()
        if duration:
            print(f"[agent.py] VM will stop after {duration} minute(s)")

    # ======================================================
    # PHYSICAL MODE
    # ======================================================
    elif mode == "physical":
        print(f"[agent.py] Physical PC reserved for task {task_id}")

        payload = {
            "mode":     "physical",
            "status":   "reserved",
            "pc_name":  NODE_NAME,
            "hostname": NODE_NAME,
            "ip":       get_ip(),
        }
        API.post(ready_url, json=payload, timeout=10)
        print("[agent.py] Host PC info sent to backend")

        def shutdown_physical():
            print(f"[agent.py] Physical session ended for task {task_id}.")
            notify_backend_stop(task_id)

        threading.Timer(duration * 60, shutdown_physical).start()
        print(f"[agent.py] Physical PC will be released after {duration} minute(s)")


# =====================
# COMMAND POLLING LOOP
# Polls the backend for new tasks: every 5 seconds on a pool device (so split-job parts start
# quickly), every 15 seconds on a lab PC; straight away again after receiving work.
# Backend sends task_name so agent knows which VM to start.
# =====================
def command_polling_loop():
    idle_wait = 5 if pool.KEYED else 15
    while True:
        got_work = False
        try:
            poll_url = f"{BACKEND_BASE_URL}/agent/tasks/poll/{NODE_NAME}?lease=1"
            r    = API.get(poll_url, timeout=15)
            data = r.json()
            got_work = data.get("command") == "start"

            if data.get("command") == "start" and data.get("mode") == "job":
                threading.Thread(target=pool.run_job, args=(data,), daemon=True).start()
            elif data.get("command") == "start":
                threading.Thread(
                    target=start_vm_for_task,
                    kwargs={
                        "task_id":         data.get("task_id"),
                        "duration":         data.get("duration", 60),
                        "mode":             data.get("mode", "remote"),
                        "task_name":        data.get("task_type", None),
                        "cores":            data.get("cores", 1),
                        "ram_mb":           data.get("ram_mb", 2048),
                        "disk_mb":          data.get("disk_mb", 3072),
                        "vm_slot":          data.get("vm_slot"),
                    },
                    daemon=True
                ).start()

        except Exception as e:
            print(f"Polling error: {e}")

        time.sleep(1 if got_work else idle_wait)


# =====================
# MAIN
# =====================
if __name__ == "__main__":
    print("===== AGENT STARTING =====")
    print(f"Host IP      : {get_ip()}")
    print(f"Backend URL  : {BACKEND_BASE_URL}")
    print(f"Managed VMs  : {list(VM_CONFIGS.keys())}")
    print(f"Default VM   : {DEFAULT_VM}")
    print(f"Task Map     : {TASK_VM_MAP}")
    print(f"Heartbeat    : every {HEARTBEAT_INTERVAL} seconds")
    print(f"Node name    : {NODE_NAME}")
    print(f"Device key   : {'yes - verified pool device' if pool.KEYED else 'NO (lab PC mode) - join from the website to contribute'}")
    print(f"Sandbox      : {pool.detect_sandbox()}  (docker = container; isolated = Windows sandbox account + job limits; light = owner allowed, not isolated)")
    if pool.SANDBOX not in ("docker", "isolated") and pool.IS_WINDOWS:
        print(f"Win sandbox  : {pool.win_sandbox.LAST_ERROR}")
    print(f"Pool storage : {pool.STORAGE_DIR}")
    print("=" * 40)

    if USE_HYPERV_VMS:
        pool.VM_SLOTS = pool.usable_vm_slots(VM_CONFIGS, TASK_VM_MAP, DEFAULT_VM, load_vm_password)
        print(f"VM slots     : {', '.join(pool.VM_SLOTS) or 'none'}")

    # A free Render backend that's been idle for 15+ minutes takes "about a minute" to wake up
    # (see DEPLOY_GUIDE.md) - 3 tries x 15s (45s total) wasn't quite enough margin, so this
    # failed with the same 3 messages on nearly every cold start even though it would have
    # succeeded moments later via the heartbeat loop anyway. 8 tries x 15s = 120s of patience.
    MAX_REGISTER_ATTEMPTS = 8
    for attempt in range(1, MAX_REGISTER_ATTEMPTS + 1):
        ok, retryable = register_node()
        if ok or not retryable:
            break
        print(f"         retrying in 15 seconds ({attempt}/{MAX_REGISTER_ATTEMPTS}) "
              f"- the backend may just be waking up from sleep...")
        time.sleep(15)

    threading.Thread(target=heartbeat_loop,       daemon=True).start()
    threading.Thread(target=command_polling_loop, daemon=True).start()
    pool.start_background()

    print("Heartbeat loop started")
    print("Command polling loop started")
    print("Local status page on 127.0.0.1 only")
    print("=" * 40)

    # The local status page is for this PC only (127.0.0.1). Pool devices open no ports:
    # all pool traffic is outgoing HTTPS to the CRMS backend.
    port = int(os.environ.get("CRMS_AGENT_PORT", "5000"))
    try:
        app.run(host="127.0.0.1", port=port)
    except OSError as e:
        print(f"[FAILED] Port {port} is already in use ({e}).")
        print("         Another agent (for example the local one) is still running - close it and start again.")
