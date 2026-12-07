"""Cria /Applications/Jarvis.app (app do Automator) que abre o Jarvis 2 com um clique.

Rodar de novo recria o app (ex.: depois de mudar a pasta do projeto ou o ícone).
O Jarvis abre em segundo plano e o log fica em data/jarvis.log.
"""
import plistlib
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUB = Path("/System/Library/CoreServices/Automator Application Stub.app")
DEST = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/Applications/Jarvis.app")
PY = sys.executable

COMMAND = f'''DIR="{ROOT}"
# já está aberto? não abre outro
for p in $(pgrep -f "main.py"); do
  if lsof -a -p $p -d cwd -Fn 2>/dev/null | grep -qx "n$DIR"; then exit 0; fi
done
cd "$DIR"
PYTHONUNBUFFERED=1 nohup "{PY}" "$DIR/main.py" > "$DIR/data/jarvis.log" 2>&1 &
'''

action = {
    "AMAccepts": {"Container": "List", "Optional": True, "Types": ["com.apple.cocoa.string"]},
    "AMActionVersion": "2.0.3",
    "AMApplication": ["Automator"],
    "AMParameterProperties": {k: {} for k in ("COMMAND_STRING", "CheckedForUserDefaultShell", "inputMethod", "shell", "source")},
    "AMProvides": {"Container": "List", "Types": ["com.apple.cocoa.string"]},
    "ActionBundlePath": "/System/Library/Automator/Run Shell Script.action",
    "ActionName": "Run Shell Script",
    "ActionParameters": {"COMMAND_STRING": COMMAND, "CheckedForUserDefaultShell": True,
                         "inputMethod": 0, "shell": "/bin/zsh", "source": ""},
    "BundleIdentifier": "com.apple.RunShellScript",
    "CFBundleVersion": "2.0.3",
    "CanShowSelectedItemsWhenRun": False,
    "CanShowWhenRun": True,
    "Category": ["AMCategoryUtilities"],
    "Class Name": "RunShellScriptAction",
    "InputUUID": str(uuid.uuid4()).upper(),
    "Keywords": ["Shell", "Script", "Command", "Run", "Unix"],
    "OutputUUID": str(uuid.uuid4()).upper(),
    "UUID": str(uuid.uuid4()).upper(),
    "UnlocalizedApplications": ["Automator"],
    "arguments": {},
    "isViewVisible": 1,
    "location": "309.000000:253.000000",
    "nibPath": "/System/Library/Automator/Run Shell Script.action/Contents/Resources/Base.lproj/main.nib",
}
wflow = {
    "AMApplicationBuild": "523", "AMApplicationVersion": "2.10", "AMDocumentVersion": "2",
    "actions": [{"action": action, "isViewVisible": 1}],
    "connectors": {},
    "workflowMetaData": {"workflowTypeIdentifier": "com.apple.Automator.application"},
}

if DEST.exists():
    shutil.rmtree(DEST)
subprocess.run(["cp", "-R", str(STUB), str(DEST)], check=True)
subprocess.run(["chmod", "-R", "u+w", str(DEST)], check=True)
c = DEST / "Contents"
with open(c / "document.wflow", "wb") as f:
    plistlib.dump(wflow, f)
info_p = c / "Info.plist"
info = plistlib.loads(info_p.read_bytes())
info.update({
    "CFBundleName": "Jarvis", "CFBundleDisplayName": "Jarvis",
    "CFBundleIdentifier": "com.leo.jarvis2.launcher",
    "CFBundleIconFile": "Jarvis",
    "NSMicrophoneUsageDescription": "O Jarvis precisa do microfone para ouvir você.",
    "NSCameraUsageDescription": "O Jarvis usa a câmera quando você pede para ele ver pela webcam.",
    "NSAppleEventsUsageDescription": "O Jarvis controla apps (Spotify, navegador, WhatsApp) quando você pede.",
})
info.pop("CFBundleIconName", None)
info_p.write_bytes(plistlib.dumps(info))
res = c / "Resources"
shutil.copy2(ROOT / "assets" / "Jarvis.icns", res / "Jarvis.icns")
(res / "Assets.car").unlink(missing_ok=True)  # senão o macOS usa o ícone padrão do Automator
subprocess.run(["codesign", "--force", "--deep", "-s", "-", str(DEST)], check=True, capture_output=True)
subprocess.run(["touch", str(DEST)])
print(f"criado: {DEST}")
