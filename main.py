import os
import json
import readchar
import sys
import re
import secrets
import string
import threading
import socket
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

# ─── Farben ───────────────────────────────────────────────────────────────────
GREEN  = "\033[32m"
WHITE  = "\033[37m"
YELLOW = "\033[33m"
RED    = "\033[31m"
CYAN   = "\033[36m"
BOLD   = "\033[1m"
RESET  = "\033[0m"

CONFIG_FILE = "config.json"
NOTES_DIR   = "notes"
API_FILE    = "api_keys.json"

SCHEMES = [
    {"name": "Standard", "color_name": "White",   "color_code": "\u001b[37m", "highlight_code": "\u001b[1m"},
    {"name": "Alice",    "color_name": "Magenta",  "color_code": "\u001b[35m", "highlight_code": "\u001b[1m"},
    {"name": "Charlie",  "color_name": "Green",    "color_code": "\u001b[32m", "highlight_code": "\u001b[1m"},
    {"name": "Daisy",    "color_name": "Yellow",   "color_code": "\u001b[33m", "highlight_code": "\u001b[1m"},
    {"name": "Eddie",    "color_name": "Blue",     "color_code": "\u001b[34m", "highlight_code": "\u001b[1m"},
    {"name": "Fiona",    "color_name": "Red",      "color_code": "\u001b[31m", "highlight_code": "\u001b[1m"},
]

# ─── Globaler API-Status ──────────────────────────────────────────────────────
_api_server  = None
_api_thread  = None
_api_running = False

# ─── Hilfsfunktion: sichtbare Länge (ohne ANSI) ──────────────────────────────
def visible_len(s):
    return len(re.sub(r'\x1b\[[0-9;]*m', '', s))

def pad_to(s, width):
    """Gibt s + Leerzeichen zurück, sodass visible_len == width."""
    return s + " " * max(0, width - visible_len(s))

# ─── Config ───────────────────────────────────────────────────────────────────

def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            pass
    return {"name": "User", "design": SCHEMES[0], "api_port": 8080}

def save_config(config):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=4)

def load_api_keys():
    if os.path.exists(API_FILE):
        try:
            with open(API_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            pass
    return {}

def save_api_keys(keys):
    with open(API_FILE, "w", encoding="utf-8") as f:
        json.dump(keys, f, indent=4)

# ─── Notes I/O ────────────────────────────────────────────────────────────────

def ensure_notes_dir():
    if not os.path.exists(NOTES_DIR):
        os.makedirs(NOTES_DIR)

def get_all_notes():
    ensure_notes_dir()
    return sorted(f[:-4] for f in os.listdir(NOTES_DIR) if f.endswith(".txt"))

def get_note_path(name):
    return os.path.join(NOTES_DIR, name + ".txt")

def read_note(name):
    try:
        with open(get_note_path(name), "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
        if not lines:
            return ("", "")
        title = lines[0].lstrip("# ").strip()
        body  = "\n".join(lines[2:]) if len(lines) > 2 else ""
        return (title, body)
    except:
        return ("", "")

def write_note(name, title, body):
    ensure_notes_dir()
    with open(get_note_path(name), "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\n{body}")

def delete_note(name):
    p = get_note_path(name)
    if os.path.exists(p):
        os.remove(p)

def make_safe_filename(title):
    s = "".join(c if c.isalnum() or c in " _-" else "_" for c in title).strip().replace(" ", "_")
    return s or "notiz"

# ─── UI Helpers ───────────────────────────────────────────────────────────────

BOX_W = 60  # Innere Breite der Infoboxen (Zeichen sichtbar)

def clr():
    print("\033[H\033[J", end="")

def box_top(fc, title=""):
    if title:
        t     = f" {title} "
        dashes = BOX_W - len(t)
        l, r  = dashes // 2, dashes - dashes // 2
        print(f"  {fc}╭{'─'*l}{t}{'─'*r}╮{RESET}")
    else:
        print(f"  {fc}╭{'─'*BOX_W}╮{RESET}")

def box_sep(fc):
    print(f"  {fc}├{'─'*BOX_W}┤{RESET}")

def box_bot(fc):
    print(f"  {fc}╰{'─'*BOX_W}╯{RESET}")

def box_row(fc, content=""):
    """Druckt eine Zeile mit korrekt aufgefülltem Inhalt."""
    # content darf ANSI enthalten; pad_to sorgt für korrekte Breite
    inner_w = BOX_W - 2  # 1 Leerzeichen links + 1 rechts
    padded  = pad_to(content, inner_w)
    print(f"  {fc}│{RESET} {padded} {fc}│{RESET}")

def box_empty(fc):
    box_row(fc, "")

def draw_main_header(fc):
    print(f"{fc}       ╭────────────────────────────────────────────────────────────╮")
    print(r"       │   \  |                           \ |          |               │")
    print(r"       │  |\/ |   _` |   _|   _| _ \     .  |   _ \   _|   -_) (_-<  │")
    print(r"       │ _|  _| \__,_| \__| _| \___/    _|\_| \___/ \__| \___| ___/ │")
    print(f"       ├──────────────┬─────────────────────────────────────────┬───┤{RESET}")

def draw_simple_header(fc, title):
    print(f"{fc}       ╭────────────────────────────────────────────────────────────╮")
    print(f"       │ {title:^58} │")
    print(f"       ├──────────────┬─────────────────────────────────────────┬───┤{RESET}")

def draw_menu_structure(options, selected, config, is_main=False, title="MENU"):
    fc   = config["design"]["color_code"]
    bold = config["design"]["highlight_code"]
    clr()
    if is_main:
        draw_main_header(fc)
    else:
        draw_simple_header(fc, title)

    for i, opt in enumerate(options):
        if i == selected:
            mark = f"{GREEN}●{RESET}"
            disp = f"{GREEN}{bold}{opt:<12}{RESET}"
        else:
            mark = f"{WHITE}○{RESET}"
            disp = f"{WHITE}{opt:<12}{RESET}"
        print(f"       {fc}│{RESET} {disp} {fc}│{RESET} {' '*39} {fc}│{RESET} {mark} {fc}│{RESET}")
        if i < len(options) - 1:
            print(f"       {fc}├──────────────┼─────────────────────────────────────────┼───┤{RESET}")

    print(f"{fc}       ╰──────────────┴─────────────────────────────────────────┴───╯{RESET}")

def run_menu_logic(options, config, is_main=False, title="MENU"):
    sel = 0
    while True:
        draw_menu_structure(options, sel, config, is_main, title)
        key = readchar.readkey()
        if key == readchar.key.UP:
            sel = (sel - 1) % len(options)
        elif key == readchar.key.DOWN:
            sel = (sel + 1) % len(options)
        elif key == readchar.key.ENTER:
            return sel

def pause(msg="  Enter drücken..."):
    input(f"\n{WHITE}{msg}{RESET}")

# ─── View Notes (FIXED) ───────────────────────────────────────────────────────

def view_notes(config):
    while True:
        notes = get_all_notes()
        if not notes:
            clr()
            print(f"\n{WHITE}  Keine Notizen vorhanden.{RESET}")
            pause(); return

        opts   = notes + ["← Zurück"]
        choice = run_menu_logic(opts, config, title="NOTIZ ANZEIGEN")
        if choice == len(opts) - 1:
            break

        title_txt, body = read_note(notes[choice])
        fc = config["design"]["color_code"]
        clr()

        inner = BOX_W - 2
        # Titel zentriert
        box_top(fc, f"# {title_txt}")
        box_sep(fc)
        box_empty(fc)

        if body:
            for raw in body.splitlines():
                if raw == "":
                    box_empty(fc)
                    continue
                # Lange Zeilen umbrechen (nur sichtbare Zeichen zählen)
                while len(raw) > inner:
                    box_row(fc, raw[:inner])
                    raw = "  " + raw[inner:]
                box_row(fc, raw)
        else:
            box_row(fc, f"{YELLOW}(Kein Inhalt){RESET}")

        box_empty(fc)
        box_bot(fc)
        pause()

# ─── New Note ─────────────────────────────────────────────────────────────────

def new_note(config):
    clr()
    fc = config["design"]["color_code"]
    print(f"\n{fc}  ── NEUE NOTIZ ERSTELLEN ──{RESET}\n")

    title = input("  Überschrift: ").strip()
    if not title:
        print(f"\n  {YELLOW}Keine Überschrift. Abbruch.{RESET}")
        pause(); return

    print(f"\n  Inhalt (zwei leere Zeilen = fertig):\n")
    lines, empty = [], 0
    while True:
        line = input("  ")
        if line == "":
            empty += 1
            if empty >= 2:
                break
        else:
            empty = 0
        lines.append(line)
    while lines and lines[-1] == "":
        lines.pop()

    body      = "\n".join(lines)
    safe      = make_safe_filename(title)
    base, c   = safe, 1
    while os.path.exists(get_note_path(safe)):
        safe = f"{base}_{c}"; c += 1

    write_note(safe, title, body)
    print(f"\n  {GREEN}✓ Gespeichert als '{safe}.txt'{RESET}")
    pause()

# ─── Edit Notes ───────────────────────────────────────────────────────────────

def edit_notes(config):
    while True:
        notes = get_all_notes()
        if not notes:
            clr()
            print(f"\n{WHITE}  Keine Notizen vorhanden.{RESET}")
            pause(); return

        opts   = notes + ["← Zurück"]
        choice = run_menu_logic(opts, config, title="NOTIZ BEARBEITEN")
        if choice == len(opts) - 1:
            break

        name          = notes[choice]
        title_txt, body = read_note(name)
        fc            = config["design"]["color_code"]
        clr()

        print(f"\n{fc}  ── BEARBEITEN: {title_txt} ──{RESET}\n")
        new_title = input(f"  Überschrift [{title_txt}]: ").strip() or title_txt

        print(f"\n  Aktueller Inhalt:")
        for l in (body.splitlines() if body else ["(leer)"]):
            print(f"    {l}")

        print(f"\n  Neuer Inhalt (zwei leere Zeilen = fertig, sofort Enter = unverändert):\n")
        lines, empty = [], 0
        while True:
            line = input("  ")
            if line == "":
                empty += 1
                if empty >= 2:
                    break
            else:
                empty = 0
            lines.append(line)
        while lines and lines[-1] == "":
            lines.pop()

        new_body = "\n".join(lines) if lines else body
        write_note(name, new_title, new_body)
        print(f"\n  {GREEN}✓ Gespeichert!{RESET}")
        pause()

# ─── Remove Notes ─────────────────────────────────────────────────────────────

def remove_notes(config):
    while True:
        notes = get_all_notes()
        if not notes:
            clr()
            print(f"\n{WHITE}  Keine Notizen vorhanden.{RESET}")
            pause(); return

        opts   = notes + ["← Zurück"]
        choice = run_menu_logic(opts, config, title="NOTIZ LÖSCHEN")
        if choice == len(opts) - 1:
            break

        name         = notes[choice]
        title_txt, _ = read_note(name)
        fc           = config["design"]["color_code"]
        clr()

        print(f"\n{fc}  ── NOTIZ LÖSCHEN ──{RESET}\n")
        print(f"  Notiz : {WHITE}{title_txt}{RESET}")
        print(f"  Datei : {WHITE}{name}.txt{RESET}\n")
        if input(f"  {RED}Wirklich löschen? (j/N): {RESET}").strip().lower() == "j":
            delete_note(name)
            print(f"\n  {GREEN}✓ Gelöscht.{RESET}")
        else:
            print(f"\n  {YELLOW}Abgebrochen.{RESET}")
        pause()

# ─── About ────────────────────────────────────────────────────────────────────

def show_about(config):
    clr()
    fc = config["design"]["color_code"]

    rows = [
        ("h", "MacroNotes – Über diese App"),
        ("s",),
        ("t", "MacroNotes ist eine lokale Notizverwaltung im"),
        ("t", "Terminal. Notizen werden als .txt-Dateien im"),
        ("t", "Ordner 'notes/' gespeichert."),
        ("e",),
        ("h2", "FUNKTIONEN"),
        ("s",),
        ("t", f"  View Notes    – Notizen lesen"),
        ("t", f"  New Note      – Neue Notiz erstellen"),
        ("t", f"  Edit Notes    – Notiz bearbeiten"),
        ("t", f"  Remove Notes  – Notiz löschen"),
        ("e",),
        ("h2", "EINSTELLUNGEN"),
        ("s",),
        ("t", f"  Name ändern   – Anzeigename anpassen"),
        ("t", f"  Farbe ändern  – Farbschema wählen"),
        ("t", f"  Developer     – API-Server & Schlüssel"),
        ("e",),
        ("h2", "API-SERVER"),
        ("s",),
        ("t", "  Die REST-API gibt Zugriff auf Notizen per HTTP."),
        ("t", "  API-Keys regeln Berechtigungen: read, write,"),
        ("t", "  delete und create – pro Key einstellbar."),
        ("e",),
        ("h2", "DATEIFORMAT"),
        ("s",),
        ("t", "  Zeile 1:  # Überschrift"),
        ("t", "  Zeile 2:  (leer)"),
        ("t", "  Zeile 3+: Inhalt der Notiz"),
        ("e",),
        ("t", f"{YELLOW}Version 1.0  –  Python / MIT Lizenz{RESET}"),
    ]

    box_top(fc, "")
    for r in rows:
        k = r[0]
        if k == "h":
            box_row(fc, f"{BOLD}{WHITE}" + r[1].center(BOX_W - 2) + RESET)
        elif k == "h2":
            box_row(fc, f"{fc}{BOLD}" + r[1] + RESET)
        elif k == "s":
            box_sep(fc)
        elif k == "e":
            box_empty(fc)
        elif k == "t":
            box_row(fc, r[1])
    box_bot(fc)
    pause()

# ─── API Key Management ───────────────────────────────────────────────────────

PERMISSIONS = ["read", "write", "delete", "create"]

def generate_key():
    alpha = string.ascii_letters + string.digits
    return "mnk_" + "".join(secrets.choice(alpha) for _ in range(32))

def show_api_keys(config):
    keys = load_api_keys()
    clr()
    fc = config["design"]["color_code"]

    box_top(fc, "API-KEYS")
    box_empty(fc)
    if not keys:
        box_row(fc, f"{YELLOW}Keine API-Keys vorhanden.{RESET}")
    else:
        for k, meta in keys.items():
            name  = meta.get("name", "?")
            perms = ", ".join(meta.get("permissions", []))
            box_row(fc, f"{BOLD}{name}{RESET}   Rechte: {perms}")
            box_row(fc, f"{CYAN}{k[:20]}...{RESET}")
            box_sep(fc)
    box_empty(fc)
    box_bot(fc)
    pause()

def create_api_key(config):
    clr()
    fc = config["design"]["color_code"]
    print(f"\n{fc}  ── NEUEN API-KEY ERSTELLEN ──{RESET}\n")

    name = input("  Bezeichnung für diesen Key: ").strip()
    if not name:
        print(f"  {YELLOW}Kein Name. Abbruch.{RESET}"); pause(); return

    perm_desc = {
        "read":   "Notizen lesen    (GET)",
        "write":  "Notizen editieren (PUT)",
        "delete": "Notizen löschen  (DELETE)",
        "create": "Notizen erstellen (POST)",
    }
    print(f"\n  Berechtigungen (j/N):")
    selected = []
    for p in PERMISSIONS:
        if input(f"    {p:<8} {perm_desc[p]:<30} [j/N]: ").strip().lower() == "j":
            selected.append(p)

    if not selected:
        print(f"\n  {YELLOW}Keine Rechte gewählt. Abbruch.{RESET}"); pause(); return

    key  = generate_key()
    keys = load_api_keys()
    keys[key] = {"name": name, "permissions": selected}
    save_api_keys(keys)

    clr()
    print(f"\n{fc}  ── KEY ERSTELLT ──{RESET}\n")
    print(f"  Name   : {WHITE}{name}{RESET}")
    print(f"  Rechte : {WHITE}{', '.join(selected)}{RESET}")
    print(f"\n  {BOLD}{GREEN}Dein API-Key (jetzt notieren!):{RESET}")
    print(f"\n  {CYAN}{BOLD}  {key}{RESET}\n")
    print(f"  {YELLOW}Wird nicht erneut vollständig angezeigt!{RESET}")
    pause()

def delete_api_key(config):
    keys = load_api_keys()
    if not keys:
        clr(); print(f"\n{WHITE}  Keine Keys vorhanden.{RESET}"); pause(); return

    key_list = list(keys.items())
    opts     = [f"{v['name']} ({k[:10]}...)" for k, v in key_list] + ["← Zurück"]
    choice   = run_menu_logic(opts, config, title="KEY LÖSCHEN")
    if choice == len(opts) - 1:
        return

    k, meta = key_list[choice]
    clr()
    fc = config["design"]["color_code"]
    print(f"\n{fc}  ── KEY LÖSCHEN ──{RESET}\n")
    print(f"  Name: {meta['name']}\n  Key:  {k[:16]}...")
    if input(f"\n  {RED}Wirklich löschen? (j/N): {RESET}").strip().lower() == "j":
        del keys[k]; save_api_keys(keys)
        print(f"\n  {GREEN}✓ Key gelöscht.{RESET}")
    else:
        print(f"\n  {YELLOW}Abgebrochen.{RESET}")
    pause()

def api_key_menu(config):
    while True:
        choice = run_menu_logic(
            ["Keys anzeigen", "Key erstellen", "Key löschen", "← Zurück"],
            config, title="API-KEYS"
        )
        if choice == 0: show_api_keys(config)
        elif choice == 1: create_api_key(config)
        elif choice == 2: delete_api_key(config)
        else: break

# ─── API Server ───────────────────────────────────────────────────────────────

class NotesAPIHandler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self, perm):
        key  = self.headers.get("X-API-Key", "")
        keys = load_api_keys()
        if key not in keys:
            self._json(401, {"error": "Ungültiger API-Key"}); return False
        if perm not in keys[key].get("permissions", []):
            self._json(403, {"error": f"Berechtigung '{perm}' fehlt"}); return False
        return True

    def _note_id(self):
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        return parts[1] if len(parts) == 2 and parts[0] == "notes" else None

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/notes", "/notes/"):
            if not self._auth("read"): return
            result = [{"id": n, "title": read_note(n)[0], "preview": read_note(n)[1][:80]}
                      for n in get_all_notes()]
            self._json(200, {"notes": result}); return
        nid = self._note_id()
        if nid:
            if not self._auth("read"): return
            if not os.path.exists(get_note_path(nid)):
                self._json(404, {"error": "Nicht gefunden"}); return
            t, b = read_note(nid)
            self._json(200, {"id": nid, "title": t, "body": b}); return
        self._json(404, {"error": "Unbekannter Endpunkt"})

    def do_POST(self):
        if urlparse(self.path).path not in ("/notes", "/notes/"):
            self._json(404, {"error": "Unbekannter Endpunkt"}); return
        if not self._auth("create"): return
        try:
            d     = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            title = d.get("title", "").strip()
            if not title: self._json(400, {"error": "'title' fehlt"}); return
            safe  = make_safe_filename(title); base, c = safe, 1
            while os.path.exists(get_note_path(safe)):
                safe = f"{base}_{c}"; c += 1
            write_note(safe, title, d.get("body", ""))
            self._json(201, {"id": safe, "title": title})
        except Exception as e:
            self._json(400, {"error": str(e)})

    def do_PUT(self):
        nid = self._note_id()
        if not nid: self._json(404, {"error": "Unbekannter Endpunkt"}); return
        if not self._auth("write"): return
        if not os.path.exists(get_note_path(nid)):
            self._json(404, {"error": "Nicht gefunden"}); return
        try:
            d      = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            t, b   = read_note(nid)
            title  = d.get("title", t).strip() or t
            body   = d.get("body", b)
            write_note(nid, title, body)
            self._json(200, {"id": nid, "title": title, "message": "Aktualisiert"})
        except Exception as e:
            self._json(400, {"error": str(e)})

    def do_DELETE(self):
        nid = self._note_id()
        if not nid: self._json(404, {"error": "Unbekannter Endpunkt"}); return
        if not self._auth("delete"): return
        if not os.path.exists(get_note_path(nid)):
            self._json(404, {"error": "Nicht gefunden"}); return
        delete_note(nid)
        self._json(200, {"message": f"'{nid}' gelöscht"})


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80)); ip = s.getsockname()[0]; s.close()
        return ip
    except:
        return "127.0.0.1"

def start_api_server(port):
    global _api_server, _api_thread, _api_running
    if _api_running: return False
    try:
        _api_server  = HTTPServer(("0.0.0.0", port), NotesAPIHandler)
        _api_thread  = threading.Thread(target=_api_server.serve_forever, daemon=True)
        _api_thread.start()
        _api_running = True; return True
    except OSError:
        return False

def stop_api_server():
    global _api_server, _api_running
    if _api_server and _api_running:
        _api_server.shutdown(); _api_running = False

# ─── API Doku ─────────────────────────────────────────────────────────────────

def show_api_docs(config):
    clr()
    fc   = config["design"]["color_code"]
    port = config.get("api_port", 8080)
    ip   = get_local_ip()
    base = f"http://{ip}:{port}"

    rows = [
        ("h", "API DOKUMENTATION"),
        ("s",),
        ("t", f"Lokal     : http://127.0.0.1:{port}"),
        ("t", f"Heimnetz  : {base}"),
        ("e",),
        ("t", f"{BOLD}Authentifizierung:{RESET}"),
        ("t", "  HTTP-Header:  X-API-Key: <dein-key>"),
        ("e",),
        ("h2", "ENDPUNKTE"),
        ("s",),
        ("t", f"{GREEN}GET{RESET}    /notes          Alle Notizen"),
        ("t", f"{GREEN}GET{RESET}    /notes/<id>     Einzelne Notiz"),
        ("t", f"{YELLOW}POST{RESET}   /notes          Neue Notiz anlegen"),
        ("t", f"{CYAN}PUT{RESET}    /notes/<id>     Notiz bearbeiten"),
        ("t", f"{RED}DELETE{RESET} /notes/<id>     Notiz löschen"),
        ("e",),
        ("h2", "BEISPIELE (curl)"),
        ("s",),
        ("t", f"Lesen:"),
        ("t", f'  curl -H "X-API-Key: mnk_..." {base}/notes'),
        ("e",),
        ("t", f"Erstellen:"),
        ("t", f"  curl -X POST {base}/notes \\"),
        ("t",  '    -H "X-API-Key: mnk_..." \\'),
        ("t",  '    -H "Content-Type: application/json" \\'),
        ("t",  "    -d '{\"title\":\"Test\",\"body\":\"Inhalt\"}'"),
        ("e",),
        ("h2", "BERECHTIGUNGEN"),
        ("s",),
        ("t", "  read   → GET    write  → PUT"),
        ("t", "  create → POST   delete → DELETE"),
        ("e",),
        ("t", f"{YELLOW}Keys: Settings → Developer → API-Keys{RESET}"),
    ]

    box_top(fc, "")
    for r in rows:
        k = r[0]
        if k == "h":
            box_row(fc, f"{BOLD}{WHITE}" + r[1].center(BOX_W - 2) + RESET)
        elif k == "h2":
            box_row(fc, f"{fc}{BOLD}" + r[1] + RESET)
        elif k == "s": box_sep(fc)
        elif k == "e": box_empty(fc)
        elif k == "t": box_row(fc, r[1])
    box_bot(fc)
    pause()

# ─── Developer Menü ───────────────────────────────────────────────────────────

def change_port(config):
    clr()
    fc      = config["design"]["color_code"]
    current = config.get("api_port", 8080)
    print(f"\n{fc}  ── PORT ÄNDERN ──{RESET}\n")
    print(f"  Aktuell: {WHITE}{current}{RESET}")
    print(f"  {YELLOW}Server muss danach neu gestartet werden.{RESET}\n")
    raw = input("  Neuer Port (1024–65535): ").strip()
    try:
        p = int(raw)
        if not (1024 <= p <= 65535): raise ValueError()
        config["api_port"] = p; save_config(config)
        print(f"\n  {GREEN}✓ Port auf {p} gesetzt.{RESET}")
    except:
        print(f"\n  {RED}Ungültige Eingabe.{RESET}")
    pause()

def developer_menu(config):
    while True:
        port     = config.get("api_port", 8080)
        ip       = get_local_ip()
        srv_lbl  = f"Server stoppen  [:{port}]" if _api_running else f"go [:{port}]"

        opts = [srv_lbl, "API-Keys", "Port ändern",
                "API Info", "Debug Info", "← Zurück"]
        choice = run_menu_logic(opts, config, title="DEVELOPER MODE")

        if choice == 0:
            if _api_running:
                stop_api_server()
                clr(); print(f"\n  {YELLOW}API-Server gestoppt.{RESET}"); pause()
            else:
                ok = start_api_server(port)
                clr()
                if ok:
                    print(f"\n  {GREEN}✓ API-Server läuft auf Port {port}!{RESET}")
                    print(f"\n  Lokal    : http://127.0.0.1:{port}/notes")
                    print(f"  Heimnetz : http://{ip}:{port}/notes")
                    print(f"\n  {YELLOW}Zugriff benötigt X-API-Key Header.{RESET}")
                else:
                    print(f"\n  {RED}✗ Port {port} belegt. Anderen Port wählen.{RESET}")
                pause()
        elif choice == 1: api_key_menu(config)
        elif choice == 2: change_port(config)
        elif choice == 3: show_api_docs(config)
        elif choice == 4:
            clr()
            fc = config["design"]["color_code"]
            print(f"\n{fc}  ── DEBUG INFO ──{RESET}\n")
            print(f"  Python    : {sys.version.split()[0]}")
            print(f"  Notes-Dir : {os.path.abspath(NOTES_DIR)}")
            print(f"  Config    : {os.path.abspath(CONFIG_FILE)}")
            print(f"  API-Keys  : {os.path.abspath(API_FILE)}")
            print(f"  API-Port  : {port}")
            print(f"  API-Status: {'Aktiv' if _api_running else 'Gestoppt'}")
            print(f"  Notizen   : {len(get_all_notes())} Stück")
            print(f"  IP        : {ip}")
            pause()
        else:
            break

# ─── Settings ─────────────────────────────────────────────────────────────────

def settings_workflow(config):
    while True:
        opts   = ["Name ändern", "Farbe ändern", "Developer", "About", "← Zurück"]
        choice = run_menu_logic(opts, config, title="EINSTELLUNGEN")
        if choice == 0:
            clr()
            new = input(f"\n  Aktuell: {config['name']}\n  Neu    : ").strip()
            if new: config["name"] = new; save_config(config)
        elif choice == 1:
            c = run_menu_logic([s["color_name"] for s in SCHEMES], config, title="FARBSCHEMA")
            config["design"] = SCHEMES[c]; save_config(config)
        elif choice == 2: developer_menu(config)
        elif choice == 3: show_about(config)
        else: break

# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    config = load_config()
    ensure_notes_dir()

    while True:
        opts   = ["View Notes", "New Note", "Edit Notes", "Remove Notes", "Settings", "Exit"]
        choice = run_menu_logic(opts, config, is_main=True)
        action = opts[choice]

        if action == "Exit":
            if _api_running: stop_api_server()
            clr()
            print(f"\n{GREEN}Auf Wiedersehen, {config['name']}!{RESET}\n")
            sys.exit()
        elif action == "Settings":   settings_workflow(config)
        elif action == "View Notes": view_notes(config)
        elif action == "New Note":   new_note(config)
        elif action == "Edit Notes": edit_notes(config)
        elif action == "Remove Notes": remove_notes(config)

if __name__ == "__main__":
    main()
    
