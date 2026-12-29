"""Create a portable Windows ZIP from a fresh PyInstaller onedir build."""

from pathlib import Path
import hashlib
import zipfile

from app_config import APP_VERSION


def main():
    root = Path(__file__).resolve().parent
    dist = root / "dist"
    app = dist / "AutoBJCE"
    for relative_path in ("AutoBJCE.exe", "python38.dll", "playwright/driver/node.exe"):
        if not (app / relative_path).is_file():
            raise SystemExit("Incomplete build: " + relative_path)

    # Only distribute a fresh build. Running it may create private account data.
    for name in ("config.json", ".env", "userdata"):
        if (app / name).exists():
            raise SystemExit("Rebuild before packaging: found " + name)

    archive = dist / f"AutoBJCE-{APP_VERSION}-Windows-x64-Portable.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for file in sorted(app.rglob("*")):
            if file.is_file() and file != app / "LICENSE":
                bundle.write(file, file.relative_to(dist))
        bundle.write(root / "LICENSE", "AutoBJCE/LICENSE")
        bundle.write(root / "licenses/waynegeng-MIT.txt", "AutoBJCE/licenses/waynegeng-MIT.txt")

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (dist / "SHA256SUMS.txt").write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    print(archive)


if __name__ == "__main__":
    main()
