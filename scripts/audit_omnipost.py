import sys; sys.path.insert(0, "/app")
﻿import os, re, ast, glob, sys
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "portalconfig.settings")
import django
django.setup()

from django.test import Client
from django.core.management import call_command
from io import StringIO

errors = []
warnings = []

print("=== 1. KONTROLA SKLADNI PYTHONA I ZNAKOW BOM ===")
for py_file in sorted(glob.glob("**/*.py", recursive=True)):
    if "migrations" in py_file or "venv" in py_file or "__pycache__" in py_file:
        continue
    raw = open(py_file, "rb").read()
    if raw.startswith(b"\xef\xbb\xbf"):
        errors.append(f"[BOM] Plik {py_file} zawiera naglowek UTF-8 BOM!")
    try:
        src = raw.decode("utf-8")
        tree = ast.parse(src, filename=py_file)
        classes = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
        funcs = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
        for c in set(classes):
            if classes.count(c) > 1:
                errors.append(f"[DUPLIKAT KLASY] {py_file}: klasa '{c}' zdefiniowana {classes.count(c)} razy!")
        for fn in set(funcs):
            if funcs.count(fn) > 1:
                errors.append(f"[DUPLIKAT FUNKCJI] {py_file}: funkcja '{fn}' zdefiniowana {funcs.count(fn)} razy!")
    except Exception as e:
        errors.append(f"[SYNTAX] {py_file}: {e}")

print("=== 2. KONTROLA MIGRACJI BAZY DANYCH ===")
out = StringIO()
try:
    call_command("makemigrations", "--check", "--dry-run", stdout=out, stderr=out)
    print("OK: Wszystkie modele sa zsynchronizowane z migracjami.")
except SystemExit:
    errors.append(f"[MIGRACJE] Wykryto nieutworzone migracje:\n{out.getvalue()}")

print("=== 3. KONTROLA DUPLIKATOW ID I SKRYPTOW W SZABLONACH HTML ===")
for html_file in sorted(glob.glob("office/templates/**/*.html", recursive=True)):
    content = open(html_file, "r", encoding="utf-8", errors="ignore").read()
    ids = re.findall(r'\bid=["\']([^"\']+)["\']', content)
    for item_id in set(ids):
        if ids.count(item_id) > 1:
            warnings.append(f"[DUPLIKAT HTML ID] {html_file}: id='{item_id}' wystepuje {ids.count(item_id)} razy.")

print("=== 4. TEST END-TO-END WSZYSTKICH PODSTRON I API (HTTP 200) ===")
client = Client(HTTP_HOST="localhost")
urls_to_check = [
    "/",
    "/omnipost-portal/",
    "/omnipost-portal/office/",
    "/omnipost-portal/office/cockpit/",
    "/omnipost-portal/office/staff-desk/",
    "/omnipost-portal/office/comm-settings/",
    "/omnipost-portal/office/tech-check/",
    "/omnipost-portal/office/zones/",
    "/omnipost-portal/office/operations/",
    "/omnipost-portal/office/api/staff/state/",
    "/omnipost-portal/office/api/tech-check/",
    "/omnipost-portal/office/download/staff-client/",
]

for url in urls_to_check:
    try:
        resp = client.get(url)
        if resp.status_code in (200, 302):
            print(f"  [OK {resp.status_code}] {url}")
        else:
            errors.append(f"[HTTP {resp.status_code}] {url}")
    except Exception as e:
        errors.append(f"[WYJATEK] {url} -> {e}")

print("\n================ RAPORT KONCOWY ================")
print(f"Bledy krytyczne: {len(errors)} | Ostrzezenia: {len(warnings)}")
for w in warnings:
    print("  OSTRZEZENIE:", w)
for err in errors:
    print("  BLAD:", err)
sys.exit(1 if errors else 0)
